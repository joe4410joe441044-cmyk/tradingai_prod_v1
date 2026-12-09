"""Agent result collector (DC-09 Phase B).

Persists an execution-history record for every real (paid) agent run — task id,
workstream, mode, base/result commit, token usage, cost, exit code, acceptance,
and blocking reason. Kept distinct from the low-level task store so the *agent
execution history* is auditable independently of the task lifecycle.

History is also the dedup ledger: a task id already present with a completed
execution is refused, preventing double-execution across restarts.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_SCHEMA = """
CREATE TABLE IF NOT EXISTS agent_runs (
    run_id          TEXT PRIMARY KEY,
    task_id         TEXT NOT NULL,
    workstream_id   TEXT NOT NULL DEFAULT 'DC',
    execution_mode  TEXT,
    agent_provider  TEXT,
    model           TEXT,
    base_commit     TEXT,
    result_commit   TEXT,
    exit_code       INTEGER,
    token_usage     TEXT,
    cost_estimate   REAL,
    acceptance_status TEXT,
    blocker_status  TEXT,
    status          TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_agent_runs_task ON agent_runs(task_id);
CREATE INDEX IF NOT EXISTS idx_agent_runs_status ON agent_runs(status);
"""

STATUS_EXECUTED = "EXECUTED"
STATUS_BLOCKED = "BLOCKED"
STATUS_FAILED = "FAILED"


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_AGENT_RUN_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "agent_runs.sqlite3"


class AgentResultCollector:
    """Thread-safe execution-history persistence for agent runs."""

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

    def _row(self, row: sqlite3.Row) -> Dict[str, Any]:
        d = dict(row)
        if d.get("token_usage"):
            try:
                d["token_usage"] = json.loads(d["token_usage"])
            except Exception:
                d["token_usage"] = None
        return d

    def has_executed(self, task_id: str) -> bool:
        with self._lock:
            row = self.conn.execute(
                "SELECT 1 FROM agent_runs WHERE task_id = ? AND status = ? LIMIT 1",
                (task_id, STATUS_EXECUTED),
            ).fetchone()
        return row is not None

    def record(
        self,
        *,
        task_id: str,
        workstream_id: str = "DC",
        execution_mode: Optional[str] = None,
        agent_provider: Optional[str] = None,
        model: Optional[str] = None,
        base_commit: Optional[str] = None,
        result_commit: Optional[str] = None,
        exit_code: Optional[int] = None,
        token_usage: Optional[Dict[str, Any]] = None,
        cost_estimate: Optional[float] = None,
        acceptance_status: Optional[str] = None,
        blocker_status: Optional[str] = None,
        status: str = STATUS_EXECUTED,
        run_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        import uuid

        rid = run_id or uuid.uuid4().hex
        with self._lock:
            self.conn.execute(
                """INSERT INTO agent_runs
                   (run_id, task_id, workstream_id, execution_mode, agent_provider,
                    model, base_commit, result_commit, exit_code, token_usage,
                    cost_estimate, acceptance_status, blocker_status, status, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    rid,
                    task_id,
                    workstream_id,
                    execution_mode,
                    agent_provider,
                    model,
                    base_commit,
                    result_commit,
                    exit_code,
                    json.dumps(token_usage) if token_usage is not None else None,
                    cost_estimate,
                    acceptance_status,
                    blocker_status,
                    status,
                    utc_now(),
                ),
            )
            self.conn.commit()
        return self.get(rid) or {}

    def get(self, run_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM agent_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        return self._row(row) if row else None

    def list_runs(self, task_id: Optional[str] = None, limit: int = 200) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            if task_id:
                rows = self.conn.execute(
                    "SELECT * FROM agent_runs WHERE task_id = ? ORDER BY created_at DESC LIMIT ?",
                    (task_id, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM agent_runs ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row(r) for r in rows]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


_collector: Optional[AgentResultCollector] = None
_collector_lock = threading.Lock()


def get_agent_result_collector() -> AgentResultCollector:
    global _collector
    with _collector_lock:
        if _collector is None:
            _collector = AgentResultCollector()
        return _collector
