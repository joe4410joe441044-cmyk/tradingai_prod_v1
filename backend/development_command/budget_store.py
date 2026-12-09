"""SQLite-backed API budget allocation store (DC-08 Phase D).

Persists budget reservations and actual usage per task so a budget survives a
process restart and every dollar/token is auditable. DC-owned store only; never
the Production Knowledge Store.

A budget *allocation* is created before a paid run (reservation), updated with
measured usage after the run, and marked COMPLETED/EXHAUSTED/RELEASED. The
store does not itself decide policy — it records state that
:mod:`budget_controller` interprets.

All cost/token figures are stored as REAL/INTEGER so arithmetic stays exact and
auditable; estimates are stored separately from any provider-confirmed actual.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Allocation statuses.
STATUS_RESERVED = "RESERVED"
STATUS_ACTIVE = "ACTIVE"
STATUS_COMPLETED = "COMPLETED"
STATUS_EXHAUSTED = "EXHAUSTED"
STATUS_RELEASED = "RELEASED"
STATUS_CANCELLED = "CANCELLED"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS budget_allocations (
    allocation_id    TEXT PRIMARY KEY,
    task_id          TEXT NOT NULL,
    provider         TEXT NOT NULL,
    model            TEXT NOT NULL,
    max_cost_usd     REAL,
    max_input_tokens INTEGER,
    max_output_tokens INTEGER,
    max_requests     INTEGER NOT NULL DEFAULT 1,
    max_runtime_seconds INTEGER NOT NULL DEFAULT 600,
    reserved_cost_usd REAL,
    actual_cost_usd  REAL,
    actual_input_tokens INTEGER,
    actual_output_tokens INTEGER,
    requests_used    INTEGER NOT NULL DEFAULT 0,
    status           TEXT NOT NULL,
    enforcement_tier TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_budget_task ON budget_allocations(task_id);
CREATE INDEX IF NOT EXISTS idx_budget_status ON budget_allocations(status);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_BUDGET_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "budget.sqlite3"


class BudgetStore:
    """Thread-safe persistence for budget allocations."""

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
        return dict(row)

    def create(
        self,
        *,
        task_id: str,
        provider: str,
        model: str,
        max_cost_usd: Optional[float],
        max_input_tokens: Optional[int],
        max_output_tokens: Optional[int],
        max_requests: int = 1,
        max_runtime_seconds: int = 600,
        reserved_cost_usd: Optional[float] = None,
        enforcement_tier: Optional[str] = None,
        allocation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        import uuid

        alloc_id = allocation_id or uuid.uuid4().hex
        now = utc_now()
        with self._lock:
            self.conn.execute(
                """INSERT INTO budget_allocations
                   (allocation_id, task_id, provider, model, max_cost_usd,
                    max_input_tokens, max_output_tokens, max_requests,
                    max_runtime_seconds, reserved_cost_usd, actual_cost_usd,
                    actual_input_tokens, actual_output_tokens, requests_used,
                    status, enforcement_tier, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?, ?, ?)""",
                (
                    alloc_id,
                    task_id,
                    provider,
                    model,
                    max_cost_usd,
                    max_input_tokens,
                    max_output_tokens,
                    max_requests,
                    max_runtime_seconds,
                    reserved_cost_usd,
                    STATUS_RESERVED,
                    enforcement_tier,
                    now,
                    now,
                ),
            )
            self.conn.commit()
        return self.get(alloc_id) or {}

    def get(self, allocation_id: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM budget_allocations WHERE allocation_id = ?",
                (allocation_id,),
            ).fetchone()
        return self._row(row) if row else None

    def get_for_task(self, task_id: str) -> List[Dict[str, Any]]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM budget_allocations WHERE task_id = ? ORDER BY created_at DESC",
                (task_id,),
            ).fetchall()
        return [self._row(r) for r in rows]

    def list_allocations(self, limit: int = 200, status: Optional[str] = None) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM budget_allocations WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM budget_allocations ORDER BY created_at DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row(r) for r in rows]

    def update_status(self, allocation_id: str, status: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "UPDATE budget_allocations SET status = ?, updated_at = ? WHERE allocation_id = ?",
                (status, utc_now(), allocation_id),
            )
            self.conn.commit()
        if cur.rowcount == 0:
            return None
        return self.get(allocation_id)

    def record_usage(
        self,
        allocation_id: str,
        *,
        actual_cost_usd: Optional[float] = None,
        actual_input_tokens: Optional[int] = None,
        actual_output_tokens: Optional[int] = None,
        requests_used: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Accumulate measured usage (audit trail). Returns updated allocation."""
        with self._lock:
            row = self.conn.execute(
                "SELECT * FROM budget_allocations WHERE allocation_id = ?",
                (allocation_id,),
            ).fetchone()
            if row is None:
                return None
            cost = row["actual_cost_usd"] or 0.0
            inp = row["actual_input_tokens"] or 0
            out = row["actual_output_tokens"] or 0
            req = row["requests_used"] or 0
            if actual_cost_usd is not None:
                cost += actual_cost_usd
            if actual_input_tokens is not None:
                inp += actual_input_tokens
            if actual_output_tokens is not None:
                out += actual_output_tokens
            if requests_used is not None:
                req += requests_used
            self.conn.execute(
                """UPDATE budget_allocations
                   SET actual_cost_usd = ?, actual_input_tokens = ?,
                       actual_output_tokens = ?, requests_used = ?, updated_at = ?
                   WHERE allocation_id = ?""",
                (cost, inp, out, req, utc_now(), allocation_id),
            )
            self.conn.commit()
        return self.get(allocation_id)

    def restore_active(self) -> int:
        """On restart, mark any ACTIVE allocation RELEASED (no orphan reservations)."""
        with self._lock:
            cur = self.conn.execute(
                "UPDATE budget_allocations SET status = ?, updated_at = ? WHERE status = ?",
                (STATUS_RELEASED, utc_now(), STATUS_ACTIVE),
            )
            self.conn.commit()
        return cur.rowcount

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


_store: Optional[BudgetStore] = None
_store_lock = threading.Lock()


def get_budget_store() -> BudgetStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = BudgetStore()
        return _store
