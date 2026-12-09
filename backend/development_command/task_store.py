"""SQLite-backed Task Registry.

Persists tasks across backend restarts. Uses the DC-owned database only (never
the Knowledge Hub store). All transitions are compare-and-set so a task cannot
be double-run or illegally transitioned.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.development_command import task_types as tt

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id         TEXT PRIMARY KEY,
    workstream_id   TEXT NOT NULL DEFAULT 'DC',
    task_type       TEXT NOT NULL,
    target_worktree TEXT,
    agent           TEXT,
    model           TEXT,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    started_at      TEXT,
    finished_at     TEXT,
    exit_code       INTEGER,
    result          TEXT,
    error_class     TEXT,
    evidence        TEXT,
    commit_hash     TEXT,
    attempt         INTEGER NOT NULL DEFAULT 0,
    duration_ms     INTEGER,
    stdout_summary  TEXT,
    stderr_summary  TEXT,
    result_status   TEXT,
    error_detail    TEXT,
    execution_mode  TEXT,
    acceptance_status TEXT,
    token_usage     TEXT,
    cost_estimate   REAL
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
CREATE INDEX IF NOT EXISTS idx_tasks_created ON tasks(created_at);
CREATE TABLE IF NOT EXISTS task_operator_instructions (
    task_id TEXT PRIMARY KEY REFERENCES tasks(task_id),
    instruction TEXT NOT NULL
);
"""

# Columns added in DC-03 (kept here so pre-existing databases migrate in place).
_MIGRATION_COLUMNS = {
    "execution_mode": "TEXT",
    "acceptance_status": "TEXT",
    "token_usage": "TEXT",
    "cost_estimate": "REAL",
    "updated_at": "TEXT",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_TASK_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "tasks.sqlite3"


class TaskStore:
    """Thread-safe task registry with guarded state transitions."""

    def __init__(self, db_path: Optional[Path] = None):
        self._path = Path(db_path) if db_path else default_db_path()
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None

    def _connect(self) -> sqlite3.Connection:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(
            str(self._path),
            timeout=5.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.executescript(_SCHEMA)
        self._migrate_columns(conn)
        return conn

    def _migrate_columns(self, conn: sqlite3.Connection) -> None:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(tasks)")}
        for name, decl in _MIGRATION_COLUMNS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE tasks ADD COLUMN {name} {decl}")

    @property
    def conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self._conn = self._connect()
            return self._conn

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        for json_field in ("evidence", "token_usage"):
            if d.get(json_field):
                try:
                    d[json_field] = json.loads(d[json_field])
                except Exception:
                    d[json_field] = None
        return d

    def create_task(
        self,
        task_type: str,
        *,
        workstream_id: str = "DC",
        target_worktree: Optional[str] = None,
        agent: Optional[str] = None,
        model: Optional[str] = None,
        instruction: Optional[str] = None,
        submission_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not tt.is_allowed_task_type(task_type):
            raise ValueError(f"Unsupported task type: {task_type!r}")
        task_id = submission_id or uuid.uuid4().hex
        status = tt.STATUS_QUEUED if submission_id else tt.STATUS_CREATED
        execution_mode = tt.spec_for(task_type).mode if submission_id else None
        now = utc_now()
        with self._lock, self.conn:
            inserted = self.conn.execute(
                """INSERT INTO tasks
                   (task_id, workstream_id, task_type, target_worktree, agent,
                    model, status, created_at, execution_mode, updated_at, attempt)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                   ON CONFLICT(task_id) DO NOTHING""",
                (
                    task_id,
                    workstream_id,
                    task_type,
                    target_worktree,
                    agent,
                    model,
                    status,
                    now,
                    execution_mode,
                    now,
                ),
            )
            if inserted.rowcount and instruction is not None:
                self.conn.execute(
                    "INSERT INTO task_operator_instructions(task_id, instruction) VALUES (?, ?)",
                    (task_id, instruction),
                )
            task = self.get_task(task_id) or {}
            if submission_id and (
                task.get("instruction") != instruction or task.get("task_type") != task_type
                or task.get("workstream_id") != workstream_id
            ):
                raise ValueError("SUBMISSION_ID_CONFLICT")
            return task

    def get_task(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute(
                "SELECT tasks.*, note.instruction FROM tasks "
                "LEFT JOIN task_operator_instructions AS note USING(task_id) WHERE task_id = ?",
                (task_id,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def count_by_status(self) -> Dict[str, int]:
        with self._lock:
            rows = self.conn.execute("SELECT status, COUNT(*) FROM tasks GROUP BY status").fetchall()
        return {status: count for status, count in rows}

    def list_tasks(
        self,
        status: Optional[str] = None,
        limit: int = 200,
        offset: int = 0,
        *,
        workstream_id: Optional[str] = None,
        created_from: Optional[str] = None,
        created_before: Optional[str] = None,
    ) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        offset = max(0, offset)
        clauses = []
        params = []
        for clause, value in (
            ("status = ?", status),
            ("workstream_id = ?", workstream_id),
            ("created_at >= ?", created_from),
            ("created_at < ?", created_before),
        ):
            if value is not None:
                clauses.append(clause)
                params.append(value)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        with self._lock:
            rows = self.conn.execute(
                "SELECT tasks.*, note.instruction FROM tasks "
                "LEFT JOIN task_operator_instructions AS note USING(task_id)"
                + where + " ORDER BY created_at DESC, task_id DESC LIMIT ? OFFSET ?",
                (*params, limit, offset),
            ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def _transition(
        self,
        task_id: str,
        from_statuses: List[str],
        to_status: str,
        fields: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        fields = fields or {}
        with self._lock:
            cur = self.conn.execute(
                "SELECT status FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            if cur is None:
                return None
            if cur["status"] not in from_statuses:
                return None
            sets = ["status = ?", "updated_at = ?"]
            params: List[Any] = [to_status, utc_now()]
            for key, value in fields.items():
                if key in ("evidence", "token_usage") and value is not None:
                    value = json.dumps(value)
                sets.append(f"{key} = ?")
                params.append(value)
            params.append(task_id)
            self.conn.execute(
                f"UPDATE tasks SET {', '.join(sets)} WHERE task_id = ?",
                params,
            )
            self.conn.commit()
        return self.get_task(task_id)

    def enqueue(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._transition(
            task_id,
            [tt.STATUS_CREATED, tt.STATUS_APPROVAL_REQUIRED],
            tt.STATUS_QUEUED,
        )

    def mark_running(self, task_id: str, started_at: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return self._transition(
            task_id,
            [tt.STATUS_QUEUED],
            tt.STATUS_RUNNING,
            {"started_at": started_at or utc_now()},
        )

    def claim_next_queued(self) -> Optional[Dict[str, Any]]:
        """Atomically claim the oldest QUEUED task as RUNNING.

        Returns None when there is no queued task OR a task is already RUNNING
        (enforces MAX_CONCURRENT_TASKS=1 at the store level).
        """
        with self._lock:
            running = self.conn.execute(
                "SELECT 1 FROM tasks WHERE status = ? LIMIT 1",
                (tt.STATUS_RUNNING,),
            ).fetchone()
            if running is not None:
                return None
            row = self.conn.execute(
                "SELECT task_id FROM tasks WHERE status = ? "
                "ORDER BY created_at ASC LIMIT 1",
                (tt.STATUS_QUEUED,),
            ).fetchone()
            if row is None:
                return None
            task_id = row["task_id"]
            self.conn.execute(
                "UPDATE tasks SET status = ?, started_at = ?, updated_at = ? WHERE task_id = ?",
                (tt.STATUS_RUNNING, utc_now(), utc_now(), task_id),
            )
            self.conn.commit()
        return self.get_task(task_id)

    def finish(
        self,
        task_id: str,
        *,
        to_status: str,
        exit_code: Optional[int] = None,
        result: Optional[str] = None,
        error_class: Optional[str] = None,
        evidence: Optional[Dict[str, Any]] = None,
        commit_hash: Optional[str] = None,
        duration_ms: Optional[int] = None,
        stdout_summary: Optional[str] = None,
        stderr_summary: Optional[str] = None,
        result_status: Optional[str] = None,
        error_detail: Optional[str] = None,
        attempt: Optional[int] = None,
        execution_mode: Optional[str] = None,
        acceptance_status: Optional[str] = None,
        token_usage: Optional[Dict[str, Any]] = None,
        cost_estimate: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        fields: Dict[str, Any] = {
            "finished_at": utc_now(),
            "exit_code": exit_code,
            "result": result,
            "error_class": error_class,
            "evidence": evidence,
            "commit_hash": commit_hash,
            "duration_ms": duration_ms,
            "stdout_summary": stdout_summary,
            "stderr_summary": stderr_summary,
            "result_status": result_status,
            "error_detail": error_detail,
            "execution_mode": execution_mode,
            "acceptance_status": acceptance_status,
            "token_usage": token_usage,
            "cost_estimate": cost_estimate,
        }
        if attempt is not None:
            fields["attempt"] = attempt
        return self._transition(
            task_id,
            [tt.STATUS_RUNNING],
            to_status,
            fields,
        )

    def request_cancel(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._transition(
            task_id,
            [tt.STATUS_QUEUED, tt.STATUS_RUNNING, tt.STATUS_CREATED],
            tt.STATUS_CANCELLED,
        )

    def mark_blocked(self, task_id: str, error_detail: str) -> Optional[Dict[str, Any]]:
        return self._transition(
            task_id,
            [tt.STATUS_CREATED, tt.STATUS_QUEUED, tt.STATUS_RUNNING],
            tt.STATUS_BLOCKED,
            {"error_detail": error_detail, "error_class": tt.ERROR_RESOURCE_LIMIT},
        )

    def recover_stale_running(self) -> int:
        with self._lock:
            rows = self.conn.execute(
                "SELECT task_id FROM tasks WHERE status = ?",
                (tt.STATUS_RUNNING,),
            ).fetchall()
            now = utc_now()
            count = 0
            for r in rows:
                self.conn.execute(
                    "UPDATE tasks SET status = ?, error_detail = ?, updated_at = ? WHERE task_id = ?",
                    (tt.STATUS_RECOVERY_PENDING, "recovered_stale_running_at_" + now, now, r["task_id"]),
                )
                count += 1
            self.conn.commit()
        return count

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
