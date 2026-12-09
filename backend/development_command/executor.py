"""Task controller: queue, execution, retry, recovery, resource guard.

Single consumer (MAX_CONCURRENT_TASKS=1) enforced both here and in the store's
``claim_next_queued``. Retry policy stops on INSUFFICIENT_BALANCE and
AUTHENTICATION_ERROR. A background worker thread drains the queue; tasks
survive restart via the SQLite store.
"""

from __future__ import annotations

import os
import json
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from backend.development_command import task_types as tt
from backend.development_command.execution_adapter import (
    BlockedExecution,
    OpenCodeExecutionAdapter,
    audit_opencode,
    kill_process_group,
)
from backend.development_command.task_store import TaskStore, utc_now


def _json_or_none(value) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value)
    except Exception:
        return None

RETRYABLE_ERRORS = frozenset({
    tt.ERROR_TIMEOUT,
    tt.ERROR_RESOURCE_LIMIT,
    tt.ERROR_AGENT,
    tt.ERROR_PROCESS_CRASH,
    tt.ERROR_RATE_LIMIT,
    tt.ERROR_UNKNOWN,
})
STOP_ERRORS = frozenset({
    tt.ERROR_INSUFFICIENT_BALANCE,
    tt.ERROR_AUTHENTICATION,
})


@dataclass
class TaskControllerConfig:
    max_concurrent_tasks: int = 1
    auto_retry_limit: int = 1
    task_timeout_seconds: int = 600
    rate_limit_backoff_seconds: float = 2.0
    memory_min_available_bytes: int = 200 * 1024 * 1024
    worker_poll_interval_seconds: float = 0.5
    # DC-03 agent budget guard.
    max_concurrent_agent_tasks: int = 1
    max_agent_runs_per_approval: int = 1
    agent_timeout_seconds: int = 600
    auto_retry_paid_agent: bool = False

    @classmethod
    def from_env(cls) -> "TaskControllerConfig":
        return cls(
            max_concurrent_tasks=int(os.environ.get("DC_MAX_CONCURRENT_TASKS", "1")),
            auto_retry_limit=int(os.environ.get("DC_AUTO_RETRY_LIMIT", "1")),
            task_timeout_seconds=int(os.environ.get("DC_TASK_TIMEOUT_SECONDS", "600")),
            rate_limit_backoff_seconds=float(
                os.environ.get("DC_RATE_LIMIT_BACKOFF_SECONDS", "2.0")
            ),
            memory_min_available_bytes=int(
                os.environ.get(
                    "DC_MEMORY_MIN_AVAILABLE_BYTES",
                    str(200 * 1024 * 1024),
                )
            ),
            max_concurrent_agent_tasks=int(os.environ.get("DC_MAX_CONCURRENT_AGENT_TASKS", "1")),
            max_agent_runs_per_approval=int(
                os.environ.get("DC_MAX_AGENT_RUNS_PER_APPROVAL", "1")
            ),
            agent_timeout_seconds=int(os.environ.get("DC_AGENT_TIMEOUT_SECONDS", "600")),
            auto_retry_paid_agent=os.environ.get("DC_AUTO_RETRY_PAID_AGENT") == "true",
        )


def _memory_available_bytes() -> Optional[int]:
    try:
        with open("/proc/meminfo", "r", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) * 1024
    except Exception:
        return None
    return None


class TaskController:
    def __init__(
        self,
        store: Optional[TaskStore] = None,
        adapter=None,
        config: Optional[TaskControllerConfig] = None,
        outbox=None,
    ):
        self.store = store or TaskStore()
        self.adapter = adapter if adapter is not None else OpenCodeExecutionAdapter()
        self.config = config or TaskControllerConfig.from_env()
        self._outbox = outbox
        self._active_procs: Dict[str, List[Any]] = {}
        self._stop_event = threading.Event()
        self._worker: Optional[threading.Thread] = None
        self._worker_lock = threading.Lock()

    # -- public API ---------------------------------------------------------
    def submit(
        self,
        task_type: str,
        target: Optional[str] = None,
        agent: Optional[str] = None,
        model: Optional[str] = None,
        workstream_id: str = "DC",
        instruction: Optional[str] = None,
        submission_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        resolved_target = tt.resolve_target(target)
        task = self.store.create_task(
            task_type,
            workstream_id=workstream_id,
            target_worktree=resolved_target,
            agent=agent,
            model=model,
            instruction=instruction,
            submission_id=submission_id,
        )
        if submission_id:
            return task
        self.store.enqueue(task["task_id"])
        return self.store.get_task(task["task_id"]) or task

    def list_tasks(self, status: Optional[str] = None, limit: int = 200, offset: int = 0):
        return self.store.list_tasks(status=status, limit=limit, offset=offset)

    def get_task(self, task_id: str):
        return self.store.get_task(task_id)

    def cancel(self, task_id: str) -> Optional[Dict[str, Any]]:
        task = self.store.get_task(task_id)
        if not task:
            return None
        procs = self._active_procs.pop(task_id, None)
        updated = self.store.request_cancel(task_id)
        if procs:
            for p in procs:
                kill_process_group(p)
        return updated

    def audit(self) -> Dict[str, object]:
        from backend.development_command import sandbox as sandbox_mod
        from backend.development_command import sandbox_policy as policy_mod
        from backend.development_command import sandbox_probe as probe_mod
        from backend.development_command.agent_gate import evaluate_real_agent_gate

        result = audit_opencode()
        caps = sandbox_mod.detect_capabilities()
        verdict = policy_mod.evaluate(caps)
        result["SANDBOX"] = caps.to_dict()
        result["SANDBOX_POLICY"] = verdict.to_dict()
        allow_flag = os.environ.get("DC_ALLOW_OPENCODE_EXECUTION", "false") == "true"
        result["AGENT_EXECUTION_GATE"] = {
            "DC_ALLOW_OPENCODE_EXECUTION": "true" if allow_flag else "false",
            "FULL_WRITE_ISOLATION": caps.full_write_isolation,
            "SANDBOX_BACKEND": verdict.backend_name,
            "OPERATOR_AUTHORIZATION": "APPROVAL_REQUIRED",
            "API_BUDGET_AUTHORIZATION": "APPROVAL_REQUIRED",
            "AGENT_EXECUTION_ALLOWED": bool(
                allow_flag
                and verdict.agent_execution_allowed
                and hasattr(self.adapter, "_allow_agent")
                and self.adapter._allow_agent
            ),
            "BLOCKING_CONDITIONS": self.agent_blocking_conditions(verdict),
            "PAID_EXECUTION": "APPROVAL_REQUIRED",
        }
        # DC-08: multi-condition real-agent gate (not env-flag alone).
        result["REAL_AGENT_GATE"] = evaluate_real_agent_gate(allow_flag=allow_flag)
        return result

    def agent_blocking_conditions(self, verdict=None) -> List[str]:
        from backend.development_command import sandbox_policy as policy_mod

        v = verdict if verdict is not None else policy_mod.evaluate()
        conditions: List[str] = list(v.blocking_conditions)
        if os.environ.get("DC_ALLOW_OPENCODE_EXECUTION", "false") != "true":
            conditions.append("OPERATOR_AUTHORIZATION_REQUIRED")
        conditions.append("API_BUDGET_AUTHORIZATION_REQUIRED")
        return conditions

    # -- execution ----------------------------------------------------------
    def run_one(self) -> Optional[Dict[str, Any]]:
        task = self.store.claim_next_queued()
        if task is None:
            return None
        task_id = task["task_id"]
        spec = tt.spec_for(task["task_type"])
        target = task.get("target_worktree") or tt.resolve_target(None)
        proc_holder: List[Any] = []
        self._active_procs[task_id] = proc_holder
        try:
            final = self._execute_with_retry(task, spec, target, proc_holder)
            self._emit_handoff(final, spec)
            return final
        finally:
            self._active_procs.pop(task_id, None)

    def _emit_handoff(self, task: Dict[str, Any], spec) -> None:
        """Emit a Knowledge Hub handoff event for a terminal task (DC outbox)."""
        try:
            outbox = self._outbox
            if outbox is None:
                from backend.development_command.handoff_outbox import get_outbox

                outbox = get_outbox()

            status = task.get("status")
            if status == tt.STATUS_COMPLETED:
                event_type = "TASK_COMPLETED"
                if spec.name == "SOURCE_CONTRACT_AUDIT":
                    event_type = "SOURCE_CONTRACT_AUDIT_COMPLETED"
            elif status == tt.STATUS_FAILED:
                event_type = "TASK_FAILED"
            elif status == tt.STATUS_BLOCKED:
                event_type = "TASK_FAILED"
            else:
                return
            operator_submission = task.get("instruction") is not None
            summary = (
                f"{spec.name}: {status}" if operator_submission
                else (task.get("result") or task.get("error_detail") or "")[:1000]
            )
            outbox.create_event(
                event_type,
                task_id=task.get("task_id"),
                source_commit=task.get("commit_hash"),
                result_status=task.get("acceptance_status") or task.get("result_status"),
                evidence_path=None if operator_submission else _json_or_none(task.get("evidence")),
                summary=summary,
            )
            self._emit_dc08_handoff(outbox, task, spec)
        except Exception:
            # Handoff must never break task execution.
            pass

    def _emit_dc08_handoff(self, outbox, task: Dict[str, Any], spec) -> None:
        """DC-08 events: real-agent audit outcome + runtime/budget status.

        Never records secret material; summaries are bounded and redaction
        happens in the BC ingestion adapter / results layer.
        """
        task_id = task.get("task_id")
        commit = task.get("commit_hash")
        status = task.get("status")

        # Real-agent audit outcome (SOURCE_CONTRACT_AUDIT only).
        if spec.name == "SOURCE_CONTRACT_AUDIT":
            if status == tt.STATUS_COMPLETED:
                outbox.create_event(
                    "REAL_AGENT_AUDIT_COMPLETED",
                    task_id=task_id,
                    source_commit=commit,
                    result_status=task.get("acceptance_status") or "UNKNOWN",
                    summary=(task.get("result") or "")[:1000],
                )
            elif status in (tt.STATUS_BLOCKED, tt.STATUS_FAILED):
                outbox.create_event(
                    "REAL_AGENT_AUDIT_BLOCKED",
                    task_id=task_id,
                    source_commit=commit,
                    result_status="BLOCKED",
                    summary=(task.get("error_detail") or "real agent audit blocked")[:1000],
                )

        # Runtime status snapshot (read-only, no paid call).
        from backend.development_command.agent_runtime_policy import evaluate_runtime

        rt = evaluate_runtime()
        outbox.create_event(
            "AGENT_RUNTIME_READY" if rt.runtime_available else "AGENT_RUNTIME_BLOCKED",
            task_id=task_id,
            source_commit=commit,
            result_status="PASS" if rt.runtime_available else "BLOCKED",
            summary="; ".join(rt.notes)[:1000],
        )


    def _execute_with_retry(self, task, spec, target, proc_holder) -> Dict[str, Any]:
        task_id = task["task_id"]
        start = time.monotonic()
        is_agent = spec.mode == tt.MODE_OPENCODE_AGENT
        # DC-03: paid agent execution never auto-retries (approval-scoped budget).
        if is_agent and not self.config.auto_retry_paid_agent:
            max_attempts = 1
        else:
            max_attempts = max(0, self.config.auto_retry_limit) + 1
        timeout = self.config.agent_timeout_seconds if is_agent else self.config.task_timeout_seconds

        for attempt in range(max_attempts):
            mem = _memory_available_bytes()
            if mem is not None and mem < self.config.memory_min_available_bytes:
                self.store.finish(
                    task_id,
                    to_status=tt.STATUS_BLOCKED,
                    error_class=tt.ERROR_RESOURCE_LIMIT,
                    error_detail=f"memory_available_below_threshold={mem}",
                    duration_ms=int((time.monotonic() - start) * 1000),
                    attempt=attempt,
                )
                return self.store.get_task(task_id) or {}

            try:
                result = self.adapter.execute(spec, target, task_id, timeout, proc_holder)
            except BlockedExecution as exc:
                self.store.finish(
                    task_id,
                    to_status=tt.STATUS_BLOCKED,
                    error_class=tt.ERROR_RESOURCE_LIMIT,
                    error_detail=str(exc),
                    duration_ms=int((time.monotonic() - start) * 1000),
                    attempt=attempt,
                    acceptance_status=tt.ACCEPTANCE_BLOCKED,
                    execution_mode=spec.mode,
                )
                return self.store.get_task(task_id) or {}

            payload = result.payload()
            if result.succeeded:
                self.store.finish(
                    task_id,
                    to_status=tt.STATUS_COMPLETED,
                    exit_code=result.exit_code,
                    result=payload.get("result"),
                    error_class=None,
                    evidence=self._evidence(spec, target, attempt, "COMPLETED"),
                    commit_hash=result.commit_hash,
                    duration_ms=int((time.monotonic() - start) * 1000),
                    stdout_summary=payload.get("stdout_summary"),
                    stderr_summary=payload.get("stderr_summary"),
                    result_status=payload.get("result_status"),
                    error_detail=None,
                    attempt=attempt,
                    execution_mode=payload.get("execution_mode"),
                    acceptance_status=payload.get("acceptance_status"),
                    token_usage=payload.get("token_usage"),
                    cost_estimate=payload.get("cost_estimate"),
                )
                return self.store.get_task(task_id) or {}

            error_class = result.error_class
            if error_class in STOP_ERRORS or attempt == max_attempts - 1 or is_agent:
                self.store.finish(
                    task_id,
                    to_status=tt.STATUS_FAILED,
                    exit_code=result.exit_code,
                    result=payload.get("result"),
                    error_class=error_class,
                    evidence=self._evidence(spec, target, attempt, "FAILED"),
                    commit_hash=result.commit_hash,
                    duration_ms=int((time.monotonic() - start) * 1000),
                    stdout_summary=payload.get("stdout_summary"),
                    stderr_summary=payload.get("stderr_summary"),
                    result_status=payload.get("result_status"),
                    error_detail=f"stopped_after_attempt={attempt}",
                    attempt=attempt,
                    execution_mode=payload.get("execution_mode"),
                    acceptance_status=payload.get("acceptance_status"),
                    token_usage=payload.get("token_usage"),
                    cost_estimate=payload.get("cost_estimate"),
                )
                return self.store.get_task(task_id) or {}

            if error_class == tt.ERROR_RATE_LIMIT:
                time.sleep(self.config.rate_limit_backoff_seconds)

        return self.store.get_task(task_id) or {}

    def _evidence(self, spec, target, attempt, outcome) -> Dict[str, Any]:
        return {
            "task_type": spec.name,
            "mode": spec.mode,
            "target_worktree": target,
            "attempt": attempt,
            "outcome": outcome,
            "model": getattr(self.adapter, "_agent_model", None),
            "recorded_at": utc_now(),
        }

    # -- background worker --------------------------------------------------
    def start(self) -> bool:
        with self._worker_lock:
            if self._worker is not None and self._worker.is_alive():
                return False
            self._stop_event.clear()
            self._worker = threading.Thread(
                target=self._worker_loop, daemon=True, name="dc-task-worker"
            )
            self._worker.start()
            return True

    def stop(self) -> None:
        self._stop_event.set()
        with self._worker_lock:
            worker = self._worker
        if worker is not None:
            worker.join(timeout=5)
        self._worker = None

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.run_one()
            except Exception:
                pass
            self._stop_event.wait(self.config.worker_poll_interval_seconds)

    def recover_stale(self) -> int:
        return self.store.recover_stale_running()

    def close(self) -> None:
        self.stop()
        self.store.close()


_controller: Optional[TaskController] = None
_controller_lock = threading.Lock()


def get_task_controller() -> TaskController:
    global _controller
    with _controller_lock:
        if _controller is None:
            _controller = TaskController()
            _controller.recover_stale()
        return _controller
