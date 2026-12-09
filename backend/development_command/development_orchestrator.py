"""Development Task Orchestrator (DC-06 Phase B/D/E).

A higher-level controller that manages the *lifecycle* of a bounded development
goal: create → validate → plan → ready → run (agent + diff + test + repair) →
commit-ready → commit → complete. It layers above the low-level task controller
(``executor.py``) and reuses the sandbox gate, diff validation, test runner, and
commit controller.

For DC-06 the automatic path is validated with a MOCK agent against a
disposable temp git repository. Real ``OPENCODE_AGENT`` execution is blocked
unless the OS sandbox gate is open AND operator approval is granted — the
instruction text is never treated as a security boundary.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from backend.development_command import development_state as ds
from backend.development_command.development_commit import (
    CommitController,
    evaluate_commit_gate,
)
from backend.development_command.development_diff import collect_diff, validate_diff
from backend.development_command.development_plan import (
    AgentInstructionGenerator,
    DevelopmentTask,
)
from backend.development_command.development_test_runner import TestRunner
from backend.development_command.results import CollectedResult

# ---------------------------------------------------------------------------
# Limits (DC-06 D1)
# ---------------------------------------------------------------------------
MAX_CONCURRENT_DEVELOPMENT_TASKS = 1
MAX_REPAIR_ATTEMPTS = 2
MAX_EXECUTION_SECONDS = 600
PAID_AUTO_RETRY = False

_SCHEMA = """
CREATE TABLE IF NOT EXISTS development_tasks (
    task_id                 TEXT PRIMARY KEY,
    workstream_id           TEXT NOT NULL DEFAULT 'DC',
    target_worktree         TEXT,
    base_commit             TEXT,
    goal                    TEXT,
    scope_json              TEXT,
    acceptance_criteria_json TEXT,
    denied_paths_json       TEXT,
    execution_mode          TEXT NOT NULL,
    approval_status         TEXT NOT NULL,
    current_phase           TEXT NOT NULL,
    result_status           TEXT,
    repair_attempts         INTEGER NOT NULL DEFAULT 0,
    test_results_json       TEXT,
    diff_summary_json       TEXT,
    commit_hash             TEXT,
    error_detail            TEXT,
    created_at              TEXT NOT NULL,
    updated_at              TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_dev_tasks_phase ON development_tasks(current_phase);
"""


def utc_now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def default_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_DEV_TASK_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "development_tasks.sqlite3"


@dataclass
class OrchestratorConfig:
    max_concurrent_tasks: int = MAX_CONCURRENT_DEVELOPMENT_TASKS
    max_repair_attempts: int = MAX_REPAIR_ATTEMPTS
    max_execution_seconds: int = MAX_EXECUTION_SECONDS
    paid_auto_retry: bool = PAID_AUTO_RETRY

    @classmethod
    def from_env(cls) -> "OrchestratorConfig":
        return cls(
            max_concurrent_tasks=int(os.environ.get("DC_DEV_MAX_CONCURRENT", "1")),
            max_repair_attempts=int(os.environ.get("DC_DEV_MAX_REPAIR_ATTEMPTS", "2")),
            max_execution_seconds=int(os.environ.get("DC_DEV_MAX_EXECUTION_SECONDS", "600")),
            paid_auto_retry=os.environ.get("DC_DEV_PAID_AUTO_RETRY") == "true",
        )


@dataclass
class AgentRun:
    exit_code: int
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False

    @property
    def succeeded(self) -> bool:
        return self.exit_code == 0 and not self.timed_out


class MockDevelopmentAgent:
    """A deterministic in-process agent for DC-06 validation.

    Each call writes one file (``task.scope[0]``) into the target repo, using
    content from ``behaviors`` keyed by attempt index. Returns an ``AgentRun``.
    It never invokes OpenCode or any paid API.
    """

    def __init__(self, behaviors: Optional[Dict[int, str]] = None, default_content: str = "PASS\n"):
        self.behaviors = behaviors or {}
        self.default_content = default_content
        self.calls: List[Dict[str, Any]] = []

    def execute(self, task: DevelopmentTask, attempt: int, repo: str) -> AgentRun:
        self.calls.append({"task_id": task.task_id, "attempt": attempt, "repo": repo})
        if not task.scope:
            return AgentRun(-1, "", "mock agent has no scope", False)
        rel = task.scope[0]
        content = self.behaviors.get(attempt, self.default_content)
        target = Path(repo) / rel
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
            return AgentRun(0, f"wrote {rel} (attempt {attempt})", "", False)
        except Exception as exc:  # pragma: no cover - defensive
            return AgentRun(-1, "", str(exc), False)


class DevelopmentTaskStore:
    """SQLite persistence for development tasks with guarded phase transitions."""

    def __init__(self, db_path: Optional[Path] = None):
        self._path = Path(db_path) if db_path else default_db_path()
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None

    def _connect(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self._path), timeout=5.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        return conn

    @property
    def conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self._conn = self._connect()
            return self._conn

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        for field in ("scope_json", "acceptance_criteria_json", "denied_paths_json", "test_results_json", "diff_summary_json"):
            raw = d.get(field)
            if raw:
                try:
                    d[field] = json.loads(raw)
                except Exception:
                    d[field] = None
            else:
                d[field] = [] if field != "test_results_json" else None
        return d

    def create(self, task: DevelopmentTask) -> Dict[str, Any]:
        now = utc_now()
        with self._lock:
            self.conn.execute(
                """INSERT INTO development_tasks
                   (task_id, workstream_id, target_worktree, base_commit, goal,
                    scope_json, acceptance_criteria_json, denied_paths_json,
                    execution_mode, approval_status, current_phase, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.task_id,
                    task.workstream_id,
                    task.target_worktree,
                    task.base_commit,
                    task.goal,
                    json.dumps(task.scope),
                    json.dumps(task.acceptance_criteria),
                    json.dumps(task.denied_paths),
                    task.execution_mode,
                    task.approval_status,
                    ds.STATE_CREATED,
                    now,
                    now,
                ),
            )
            self.conn.commit()
        return self.get(task.task_id) or {}

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM development_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def list_tasks(self, phase: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            if phase:
                rows = self.conn.execute(
                    "SELECT * FROM development_tasks WHERE current_phase = ? "
                    "ORDER BY created_at DESC LIMIT ?",
                    (phase, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM development_tasks ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def transition(
        self,
        task_id: str,
        from_phase: str,
        to_phase: str,
        fields: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Compare-and-set phase transition. Returns None on conflict."""
        ds.assert_transition(from_phase, to_phase)
        fields = fields or {}
        with self._lock:
            cur = self.conn.execute(
                "SELECT current_phase FROM development_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if cur is None or cur["current_phase"] != from_phase:
                return None
            sets = ["current_phase = ?", "updated_at = ?"]
            params: List[Any] = [to_phase, utc_now()]
            for key, value in fields.items():
                if key in ("scope_json", "acceptance_criteria_json", "denied_paths_json", "test_results_json", "diff_summary_json") and value is not None:
                    value = json.dumps(value)
                sets.append(f"{key} = ?")
                params.append(value)
            params.append(task_id)
            self.conn.execute(
                f"UPDATE development_tasks SET {', '.join(sets)} WHERE task_id = ?",
                params,
            )
            self.conn.commit()
        return self.get(task_id)

    def update_fields(self, task_id: str, fields: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Update fields without changing the phase (compare-and-set on task_id)."""
        with self._lock:
            cur = self.conn.execute(
                "SELECT 1 FROM development_tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if cur is None:
                return None
            sets = ["updated_at = ?"]
            params: List[Any] = [utc_now()]
            for key, value in fields.items():
                if key in ("scope_json", "acceptance_criteria_json", "denied_paths_json", "test_results_json", "diff_summary_json") and value is not None:
                    value = json.dumps(value)
                sets.append(f"{key} = ?")
                params.append(value)
            params.append(task_id)
            self.conn.execute(
                f"UPDATE development_tasks SET {', '.join(sets)} WHERE task_id = ?",
                params,
            )
            self.conn.commit()
        return self.get(task_id)

    def has_running(self) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM development_tasks WHERE current_phase IN (?, ?, ?) LIMIT 1",
                (ds.STATE_RUNNING, ds.STATE_TESTING, ds.STATE_REPAIRING),
            ).fetchone()
        return row is not None

    def recover_stale_running(self) -> int:
        """Move RUNNING/TESTING/REPAIRING tasks left over from a crash to FAILED."""
        count = 0
        with self._lock:
            rows = self.conn.execute(
                "SELECT task_id FROM development_tasks WHERE current_phase IN (?, ?, ?)",
                (ds.STATE_RUNNING, ds.STATE_TESTING, ds.STATE_REPAIRING),
            ).fetchall()
            now = utc_now()
            for r in rows:
                self.conn.execute(
                    "UPDATE development_tasks SET current_phase = ?, error_detail = ?, updated_at = ? "
                    "WHERE task_id = ?",
                    (ds.STATE_FAILED, "recovered_stale_at_" + now, now, r["task_id"]),
                )
                count += 1
            self.conn.commit()
        return count

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


class DevelopmentOrchestrator:
    def __init__(
        self,
        store: Optional[DevelopmentTaskStore] = None,
        agent=None,
        test_runner=None,
        instruction_generator: Optional[AgentInstructionGenerator] = None,
        config: Optional[OrchestratorConfig] = None,
        outbox=None,
        commit_controller: Optional[CommitController] = None,
    ):
        self.store = store or DevelopmentTaskStore()
        self.agent = agent if agent is not None else MockDevelopmentAgent()
        self.test_runner = test_runner if test_runner is not None else TestRunner()
        self.instructions = instruction_generator or AgentInstructionGenerator()
        self.config = config or OrchestratorConfig.from_env()
        self._outbox = outbox
        self.commits = commit_controller or CommitController()
        self._lock = threading.Lock()

    # -- handoff -----------------------------------------------------------
    def _outbox_impl(self):
        if self._outbox is not None:
            return self._outbox
        from backend.development_command.handoff_outbox import get_outbox

        return get_outbox()

    def _emit(self, event_type: str, task: Dict[str, Any], summary: str = "") -> None:
        try:
            self._outbox_impl().create_event(
                event_type,
                task_id=task.get("task_id"),
                source_commit=task.get("commit_hash") or task.get("base_commit"),
                result_status=task.get("result_status"),
                summary=summary or task.get("goal", "")[:500],
            )
        except Exception:
            pass

    def _emit_agent_event(self, event_type: str, task: Dict[str, Any], summary: str = "") -> None:
        """DC-09: emit agent-lifecycle handoff events (never secret material)."""
        self._emit(event_type, task, summary)

    # -- lifecycle ---------------------------------------------------------
    def create(
        self,
        *,
        goal: str,
        scope: List[str],
        acceptance_criteria: List[str],
        target_worktree: str,
        base_commit: Optional[str] = None,
        execution_mode: str = ds.DEV_MODE_MOCK_AGENT,
        workstream_id: str = "DC",
        denied_paths: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        if execution_mode not in ds.DEV_MODES:
            raise ValueError(f"Unsupported development execution mode: {execution_mode!r}")
        task = DevelopmentTask(
            task_id=uuid.uuid4().hex,
            workstream_id=workstream_id,
            target_worktree=target_worktree,
            base_commit=base_commit,
            goal=goal,
            scope=list(scope),
            acceptance_criteria=list(acceptance_criteria),
            execution_mode=execution_mode,
            denied_paths=list(denied_paths or []),
        )
        record = self.store.create(task)
        self._emit("DEVELOPMENT_TASK_CREATED", record)
        self._emit("AGENT_TASK_CREATED", record, summary=f"workstream={record.get('workstream_id')} mode={record.get('execution_mode')}")
        return record

    def validate(self, task_id: str) -> Dict[str, Any]:
        task = self.store.get(task_id)
        if not task:
            return {"ok": False, "reason": "TASK_NOT_FOUND"}
        from backend.development_command.development_plan import validate_worktree_scope

        scope_check = validate_worktree_scope(
            task["target_worktree"],
            task["scope_json"] or [],
            task["denied_paths_json"] or [],
        )
        if not scope_check["ok"]:
            self.store.transition(
                task_id, ds.STATE_CREATED, ds.STATE_BLOCKED,
                {"error_detail": scope_check["detail"]},
            )
            return scope_check

        updated = self.store.transition(task_id, ds.STATE_CREATED, ds.STATE_VALIDATED)
        if updated is None:
            return {"ok": False, "reason": "STATE_CONFLICT"}
        return {"ok": True, "task": updated}

    def plan(self, task_id: str) -> Dict[str, Any]:
        task = self.store.get(task_id)
        if not task:
            return {"ok": False, "reason": "TASK_NOT_FOUND"}
        dev_task = self._to_dev_task(task)
        instruction = self.instructions.generate(dev_task)
        updated = self.store.transition(
            task_id,
            ds.STATE_VALIDATED,
            ds.STATE_PLANNED,
        )
        if updated is None:
            return {"ok": False, "reason": "STATE_CONFLICT"}
        return {"ok": True, "task": updated, "instruction": instruction.to_dict()}

    def mark_ready(self, task_id: str) -> Dict[str, Any]:
        task = self.store.get(task_id)
        if not task:
            return {"ok": False, "reason": "TASK_NOT_FOUND"}
        if task["execution_mode"] == ds.DEV_MODE_OPENCODE_AGENT:
            # Real agent execution requires the sandbox gate + approval. The
            # task moves to APPROVAL_REQUIRED rather than READY.
            updated = self.store.transition(
                task_id, ds.STATE_PLANNED, ds.STATE_APPROVAL_REQUIRED,
                {"result_status": ds.RESULT_BLOCKED},
            )
            self._emit("DEVELOPMENT_APPROVAL_REQUIRED", updated or task)
            return {"ok": True, "task": updated, "approval_required": True}

        updated = self.store.transition(task_id, ds.STATE_PLANNED, ds.STATE_READY)
        if updated is None:
            return {"ok": False, "reason": "STATE_CONFLICT"}
        return {"ok": True, "task": updated, "approval_required": False}

    def run(self, task_id: str) -> Dict[str, Any]:
        """Execute the repair loop: agent → diff → test → (repair|commit-ready)."""
        with self._lock:
            if self.store.has_running():
                return {"ok": False, "reason": "MAX_CONCURRENT_DEVELOPMENT_TASKS"}
            task = self.store.transition(task_id, ds.STATE_READY, ds.STATE_RUNNING)
            if task is None:
                return {"ok": False, "reason": "STATE_CONFLICT_OR_NOT_READY"}

        self._emit("AGENT_TASK_STARTED", task, summary=f"workstream={task.get('workstream_id')} mode={task.get('execution_mode')}")

        # Real agent execution is denied without the sandbox gate.
        if task["execution_mode"] == ds.DEV_MODE_OPENCODE_AGENT:
            if not self._agent_execution_allowed():
                self.store.transition(
                    task_id, ds.STATE_RUNNING, ds.STATE_BLOCKED,
                    {"result_status": ds.RESULT_BLOCKED,
                     "error_detail": "REAL_AGENT_EXECUTION_DENIED (sandbox gate closed)"},
                )
                self._emit("AGENT_EXECUTION_BLOCKED", self.store.get(task_id) or task,
                           summary="REAL_AGENT_EXECUTION_DENIED (sandbox gate closed)")
                self._emit("DEVELOPMENT_TASK_FAILED", self.store.get(task_id) or task)
                return {"ok": False, "reason": "UNAUTHORIZED_AGENT_EXECUTION_DENIED"}

        return self._run_repair_loop(task_id)

    def _agent_execution_allowed(self) -> bool:
        return os.environ.get("DC_ALLOW_OPENCODE_EXECUTION", "false") == "true"

    def _run_repair_loop(self, task_id: str) -> Dict[str, Any]:
        task = self.store.get(task_id)
        repo = task["target_worktree"]
        allowed = task["scope_json"] or []
        denied = (task["denied_paths_json"] or []) + ["backend/main.py", ".git"]
        base = task["base_commit"]
        max_repair = max(0, self.config.max_repair_attempts)

        dev_task = self._to_dev_task(task)
        attempt = 0
        test_results: List[Dict[str, Any]] = []
        start = time.monotonic()

        while True:
            if time.monotonic() - start > self.config.max_execution_seconds:
                self.store.transition(
                    task_id, ds.STATE_RUNNING, ds.STATE_FAILED,
                    {"result_status": ds.RESULT_FAIL, "error_detail": "MAX_EXECUTION_SECONDS"},
                )
                self._emit("DEVELOPMENT_TASK_FAILED", self.store.get(task_id) or task)
                return {"ok": False, "reason": "MAX_EXECUTION_SECONDS"}

            # 1) Agent execution (mock in DC-06; real only via open gate).
            result = self.agent.execute(dev_task, attempt, repo)
            if not result.succeeded:
                self._fail(task_id, result, attempt)
                return {"ok": False, "reason": "AGENT_ERROR", "attempt": attempt}

            # 2) Diff collection + scope validation.
            diff = collect_diff(repo, base)
            validation = validate_diff(diff, allowed, denied)
            if not validation["ok"]:
                self.store.transition(
                    task_id, ds.STATE_RUNNING, ds.STATE_FAILED,
                    {"result_status": ds.RESULT_FAIL,
                     "error_detail": validation["reason"] + ":" + ",".join(validation.get("violations", [])),
                     "diff_summary_json": validation},
                )
                self._emit("DEVELOPMENT_TASK_FAILED", self.store.get(task_id) or task)
                return {"ok": False, "reason": "DIFF_SCOPE_VIOLATION", "validation": validation}

            # 3) Testing.
            self.store.transition(
                task_id,
                ds.STATE_RUNNING,
                ds.STATE_TESTING,
                {"diff_summary_json": validation},
            )
            test_name = self._test_command_for(task)
            test = self.test_runner.run(test_name, repo)
            test_results.append(test.to_dict())
            self.store.update_fields(
                task_id,
                {"test_results_json": test_results, "repair_attempts": attempt},
            )

            if test.passed:
                self.store.transition(
                    task_id, ds.STATE_TESTING, ds.STATE_COMMIT_READY,
                    {"result_status": ds.RESULT_PASS, "test_results_json": test_results, "repair_attempts": attempt},
                )
                return {"ok": True, "phase": ds.STATE_COMMIT_READY, "repair_attempts": attempt,
                        "test_results": test_results}

            # 4) Repair or fail.
            attempt += 1
            if attempt > max_repair:
                self.store.transition(
                    task_id, ds.STATE_TESTING, ds.STATE_FAILED,
                    {"result_status": ds.RESULT_FAIL,
                     "error_detail": f"REPAIR_LIMIT_EXCEEDED ({max_repair})",
                     "repair_attempts": max_repair, "test_results_json": test_results},
                )
                self._emit("DEVELOPMENT_TASK_FAILED", self.store.get(task_id) or task)
                return {"ok": False, "reason": "REPAIR_LIMIT_EXCEEDED", "repair_attempts": max_repair}

            self.store.transition(
                task_id, ds.STATE_TESTING, ds.STATE_REPAIRING,
                {"repair_attempts": attempt},
            )
            self.store.transition(task_id, ds.STATE_REPAIRING, ds.STATE_RUNNING)

    def _fail(self, task_id: str, result: AgentRun, attempt: int) -> None:
        task = self.store.get(task_id)
        self.store.transition(
            task_id, ds.STATE_RUNNING, ds.STATE_FAILED,
            {"result_status": ds.RESULT_FAIL,
             "error_detail": (result.stderr or result.stdout or "agent_failed")[:500]},
        )
        failed = self.store.get(task_id) or task or {}
        self._emit("DEVELOPMENT_TASK_FAILED", failed)
        self._emit("AGENT_TASK_FAILED", failed, summary=f"attempt={attempt}")

    def _test_command_for(self, task: Dict[str, Any]) -> str:
        return "pytest-dc" if task["workstream_id"] == "DC" else "pytest-all"

    def _to_dev_task(self, record: Dict[str, Any]) -> DevelopmentTask:
        return DevelopmentTask(
            task_id=record["task_id"],
            workstream_id=record["workstream_id"],
            target_worktree=record["target_worktree"],
            base_commit=record["base_commit"],
            goal=record["goal"] or "",
            scope=record["scope_json"] or [],
            acceptance_criteria=record["acceptance_criteria_json"] or [],
            execution_mode=record["execution_mode"],
            approval_status=record["approval_status"],
            denied_paths=record["denied_paths_json"] or [],
        )

    def commit(self, task_id: str, *, operator_authorized: bool, message: Optional[str] = None) -> Dict[str, Any]:
        task = self.store.get(task_id)
        if not task:
            return {"ok": False, "reason": "TASK_NOT_FOUND"}
        test_results = task.get("test_results_json") or []
        last_test = test_results[-1] if test_results else {"VERDICT": "FAIL"}
        diff_summary = task.get("diff_summary_json") or {"ok": False, "reason": "NO_DIFF"}

        result = self.commits.commit(
            repo=task["target_worktree"],
            base_commit=task["base_commit"],
            diff_validation=diff_summary,
            test_result=last_test,
            operator_authorized=operator_authorized,
            message=message or f"dc06: {task['goal'][:60]}",
        )
        if not result.get("ok"):
            self.store.transition(
                task_id, ds.STATE_COMMIT_READY, ds.STATE_FAILED,
                {"result_status": ds.RESULT_FAIL, "error_detail": result.get("error") or "COMMIT_GATE_FAIL"},
            )
            return {"ok": False, "reason": "COMMIT_GATE_FAIL", "gate": result.get("gate")}

        self.store.transition(
            task_id, ds.STATE_COMMIT_READY, ds.STATE_COMMITTED,
            {"commit_hash": result.get("commit_hash")},
        )
        self._emit("DEVELOPMENT_COMMIT_CREATED", self.store.get(task_id) or task,
                    summary=f"commit {result.get('commit_hash')}")
        self.store.transition(task_id, ds.STATE_COMMITTED, ds.STATE_COMPLETED,
                              {"result_status": ds.RESULT_PASS})
        final = self.store.get(task_id) or task
        self._emit("DEVELOPMENT_TASK_COMPLETED", final)
        self._emit("AGENT_TASK_COMPLETED", final, summary=f"workstream={final.get('workstream_id')}")
        self._emit("AGENT_ACCEPTANCE_COMPLETED", final, summary="acceptance=PASS")
        return {"ok": True, "commit_hash": result.get("commit_hash")}

    def cancel(self, task_id: str) -> Optional[Dict[str, Any]]:
        task = self.store.get(task_id)
        if not task:
            return None
        if ds.is_terminal(task["current_phase"]):
            return None
        return self.store.transition(task_id, task["current_phase"], ds.STATE_CANCELLED)

    def close(self) -> None:
        self.store.close()


_orchestrator: Optional[DevelopmentOrchestrator] = None
_orchestrator_lock = threading.Lock()


def get_development_orchestrator() -> DevelopmentOrchestrator:
    global _orchestrator
    with _orchestrator_lock:
        if _orchestrator is None:
            _orchestrator = DevelopmentOrchestrator()
            _orchestrator.store.recover_stale_running()
        return _orchestrator
