"""Operator approval contract for real (paid) agent execution (DC-11 Phase B).

The single authority that turns ``OPERATOR_AUTHORIZATION`` from
``APPROVAL_REQUIRED`` into ``PASS`` for a *specific* task. Key guarantees:

* Approval is **task-scoped** — an approval for one ``task_id`` can never be
  reused for another. The store enforces a UNIQUE ``task_id``.
* Approval is **one-time** — ``APPROVAL_GRANTED`` → ``APPROVAL_CONSUMED`` on
  first use; a consumed approval never re-opens the gate.
* Approval is **bounded** — every grant carries an ``expires_at`` (default and
  maximum 24h). Unlimited extension is rejected.
* Approval carries the **approved budget policy** (provider/model/cap/tier).
  The *budget* is still evaluated independently by ``budget_policy``: a granted
  approval with an unenforced budget (no verified hard limit + no positive cap)
  does NOT satisfy ``BUDGET_ENFORCEMENT_ACCEPTANCE``. Approval alone never
  bypasses budget enforcement.
* No credential material is stored. Budget policy fields are not secrets.

Lifecycle (operator-authenticated only, enforced at the API layer):

    APPROVAL_REQUESTED → APPROVAL_GRANTED → APPROVAL_CONSUMED
                      ↘ APPROVAL_REJECTED
    APPROVAL_GRANTED   → APPROVAL_EXPIRED (on expiry, read-time)

This module is a pure persistence/validation layer; it never launches an agent
or performs a paid API call.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

# Approval statuses.
APPROVAL_REQUESTED = "APPROVAL_REQUESTED"
APPROVAL_GRANTED = "APPROVAL_GRANTED"
APPROVAL_REJECTED = "APPROVAL_REJECTED"
APPROVAL_EXPIRED = "APPROVAL_EXPIRED"
APPROVAL_CONSUMED = "APPROVAL_CONSUMED"

APPROVAL_STATUSES = (
    APPROVAL_REQUESTED,
    APPROVAL_GRANTED,
    APPROVAL_REJECTED,
    APPROVAL_EXPIRED,
    APPROVAL_CONSUMED,
)

APPROVAL_TYPE = "REAL_AGENT_PAID_EXECUTION"

# Default and maximum approval lifetime (no unlimited extension).
DEFAULT_EXPIRY_HOURS = 24
MAX_EXPIRY_HOURS = 24

_SCHEMA = """
CREATE TABLE IF NOT EXISTS operator_approvals (
    approval_id       TEXT PRIMARY KEY,
    task_id           TEXT NOT NULL UNIQUE,
    workstream_id     TEXT NOT NULL DEFAULT 'DC',
    approval_type     TEXT NOT NULL DEFAULT 'REAL_AGENT_PAID_EXECUTION',
    task_type         TEXT NOT NULL,
    approved_provider TEXT,
    approved_model    TEXT,
    execution_scope   TEXT,
    budget_policy     TEXT,
    status            TEXT NOT NULL,
    requested_at      TEXT NOT NULL,
    requested_by      TEXT,
    approved_at       TEXT,
    approved_by       TEXT,
    rejected_at       TEXT,
    rejection_reason  TEXT,
    expires_at        TEXT,
    consumed_at       TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_approval_status ON operator_approvals(status);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse(iso: Optional[str]) -> Optional[datetime]:
    if not iso:
        return None
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def default_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_OPERATOR_APPROVAL_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "operator_approvals.sqlite3"


class OperatorApprovalStore:
    """Thread-safe, SQLite-backed persistence for operator approvals."""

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

    def _row(self, row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
        if row is None:
            return None
        d = dict(row)
        for key in ("execution_scope", "budget_policy"):
            if d.get(key):
                try:
                    d[key] = json.loads(d[key])
                except Exception:
                    d[key] = None
        return d

    def _get(self, task_id: str) -> Optional[Dict[str, Any]]:
        row = self.conn.execute(
            "SELECT * FROM operator_approvals WHERE task_id = ?", (task_id,)
        ).fetchone()
        return self._row(row)

    # -- lifecycle ----------------------------------------------------------

    def request(
        self,
        task_id: str,
        *,
        workstream_id: str = "DC",
        task_type: str,
        requested_by: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create (or return) an APPROVAL_REQUESTED record for a task."""
        existing = self._get(task_id)
        if existing is not None:
            return existing
        import uuid

        now = utc_now()
        approval_id = uuid.uuid4().hex
        with self._lock:
            self.conn.execute(
                """INSERT OR IGNORE INTO operator_approvals
                   (approval_id, task_id, workstream_id, approval_type, task_type,
                    status, requested_at, requested_by, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    approval_id,
                    task_id,
                    workstream_id,
                    APPROVAL_TYPE,
                    task_type,
                    APPROVAL_REQUESTED,
                    now,
                    requested_by,
                    now,
                    now,
                ),
            )
            self.conn.commit()
        return self._get(task_id) or {}

    def grant(
        self,
        task_id: str,
        *,
        approved_by: str,
        approved_provider: str,
        approved_model: str,
        task_type: str,
        execution_scope: Optional[List[str]] = None,
        budget_policy: Optional[Dict[str, Any]] = None,
        expires_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Grant approval for a task (REQUESTED → GRANTED), recording policy.

        ``expires_at`` must be an ISO-8601 timestamp within the allowed window
        (default/max 24h). Unlimited or over-long expiry is rejected.
        """
        existing = self._get(task_id)
        if existing is None:
            raise ValueError("APPROVAL_NOT_REQUESTED")
        if existing["status"] == APPROVAL_CONSUMED:
            raise ValueError("APPROVAL_ALREADY_CONSUMED")
        if existing["status"] == APPROVAL_REJECTED:
            raise ValueError("APPROVAL_REJECTED_CANNOT_GRANT")

        # Bounded expiry (no unlimited extension).
        if expires_at is None:
            exp = datetime.now(timezone.utc) + timedelta(hours=DEFAULT_EXPIRY_HOURS)
        else:
            exp = _parse(expires_at)
            if exp is None:
                raise ValueError("APPROVAL_EXPIRY_INVALID")
            max_exp = datetime.now(timezone.utc) + timedelta(hours=MAX_EXPIRY_HOURS)
            if exp > max_exp:
                raise ValueError("APPROVAL_EXPIRY_TOO_FAR")
            if exp <= datetime.now(timezone.utc):
                raise ValueError("APPROVAL_EXPIRY_IN_PAST")

        now = utc_now()
        with self._lock:
            self.conn.execute(
                """UPDATE operator_approvals
                   SET status = ?, approved_provider = ?, approved_model = ?,
                       task_type = ?, execution_scope = ?, budget_policy = ?,
                       approved_at = ?, approved_by = ?, expires_at = ?,
                       updated_at = ?
                   WHERE task_id = ?""",
                (
                    APPROVAL_GRANTED,
                    approved_provider,
                    approved_model,
                    task_type,
                    json.dumps(execution_scope or []),
                    json.dumps(budget_policy or {}),
                    now,
                    approved_by,
                    exp.isoformat(),
                    now,
                    task_id,
                ),
            )
            self.conn.commit()
        return self._get(task_id) or {}

    def reject(
        self,
        task_id: str,
        *,
        rejected_by: str,
        reason: str = "",
    ) -> Dict[str, Any]:
        existing = self._get(task_id)
        if existing is None:
            raise ValueError("APPROVAL_NOT_REQUESTED")
        now = utc_now()
        with self._lock:
            self.conn.execute(
                """UPDATE operator_approvals
                   SET status = ?, rejected_at = ?, rejection_reason = ?,
                       updated_at = ?
                   WHERE task_id = ?""",
                (APPROVAL_REJECTED, now, reason[:500], now, task_id),
            )
            self.conn.commit()
        return self._get(task_id) or {}

    def consume(self, task_id: str) -> Optional[Dict[str, Any]]:
        """One-time consume: GRANTED (unexpired) → CONSUMED.

        Returns the updated record, or None if not currently grantable.
        """
        record = self._get(task_id)
        if record is None or effective_status(record) != APPROVAL_GRANTED:
            return None
        now = utc_now()
        with self._lock:
            self.conn.execute(
                """UPDATE operator_approvals
                   SET status = ?, consumed_at = ?, updated_at = ?
                   WHERE task_id = ? AND status = ?""",
                (APPROVAL_CONSUMED, now, now, task_id, APPROVAL_GRANTED),
            )
            self.conn.commit()
        return self._get(task_id)

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._get(task_id)

    def list_approvals(self, limit: int = 200) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM operator_approvals ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row(r) for r in rows if r is not None]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


# Module singleton.
_store: Optional[OperatorApprovalStore] = None
_store_lock = threading.Lock()


def get_operator_approval_store() -> OperatorApprovalStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = OperatorApprovalStore()
        return _store


# -- pure helpers -----------------------------------------------------------

def effective_status(record: Optional[Dict[str, Any]]) -> str:
    """Return the record's status, mapping an expired grant to APPROVAL_EXPIRED."""
    if not record:
        return "NONE"
    status = record.get("status")
    if status == APPROVAL_GRANTED:
        exp = _parse(record.get("expires_at"))
        if exp is not None and exp <= datetime.now(timezone.utc):
            return APPROVAL_EXPIRED
    return status or "NONE"


def is_granted(record: Optional[Dict[str, Any]]) -> bool:
    """True only when the approval is GRANTED and unexpired (and not consumed)."""
    return effective_status(record) == APPROVAL_GRANTED


def budget_policy_from_approval(record: Optional[Dict[str, Any]]):
    """Build a :class:`~backend.development_command.budget_policy.BudgetPolicy`
    from an approval's stored budget policy (never fabricates a cap)."""
    from backend.development_command import budget_policy as bpol

    bp = (record or {}).get("budget_policy") or {}
    if not isinstance(bp, dict):
        bp = {}
    return bpol.BudgetPolicy(
        provider=bp.get("provider") or (record or {}).get("approved_provider") or "deepseek",
        model=bp.get("model") or (record or {}).get("approved_model") or "deepseek/deepseek-flash",
        max_cost_usd=bp.get("max_cost_usd"),
        max_input_tokens=bp.get("max_input_tokens"),
        max_output_tokens=bp.get("max_output_tokens"),
        max_requests=int(bp.get("max_requests", 1)),
        max_runtime_seconds=int(bp.get("max_runtime_seconds", 600)),
        max_concurrent=int(bp.get("max_concurrent", 1)),
        enforcement_tier=bp.get("enforcement_tier"),
        gateway_url=bp.get("gateway_url"),
        provider_side_hard_limit_verified=bool(bp.get("provider_side_hard_limit_verified", False)),
        price_known=bool(bp.get("price_known", False)),
    )


def approval_status_dict(record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Observability view of an approval (no secrets — budget policy is not)."""
    if not record:
        return {"OPERATOR_APPROVAL_STATUS": "NONE"}
    status = effective_status(record)
    return {
        "OPERATOR_APPROVAL_STATUS": status,
        "TASK_ID": record.get("task_id"),
        "WORKSTREAM_ID": record.get("workstream_id"),
        "APPROVAL_TYPE": record.get("approval_type"),
        "APPROVED_TASK_TYPE": record.get("task_type"),
        "APPROVED_PROVIDER": record.get("approved_provider"),
        "APPROVED_MODEL": record.get("approved_model"),
        "APPROVED_EXECUTION_SCOPE": record.get("execution_scope"),
        "APPROVED_BUDGET_POLICY": record.get("budget_policy"),
        "REQUESTED_AT": record.get("requested_at"),
        "APPROVED_AT": record.get("approved_at"),
        "EXPIRES_AT": record.get("expires_at"),
        "CONSUMED_AT": record.get("consumed_at"),
        "REJECTED_AT": record.get("rejected_at"),
        "APPROVED_BY": record.get("approved_by"),
        "REJECTION_REASON": record.get("rejection_reason"),
    }


def approval_for_task(task_id: str, store: Optional[OperatorApprovalStore] = None) -> Optional[Dict[str, Any]]:
    return (store or get_operator_approval_store()).get(task_id)


DC11_TASK_ID = "TRADINGAI-DC-11-REAL-AGENT-OPERATOR-APPROVAL-V1"


def operator_approval_status(task_id: Optional[str] = None) -> Dict[str, Any]:
    """Aggregate DC-11 status for the Supervisor UI (read-only, no paid call).

    Compose the task-scoped gate, operator approval, budget enforcement,
    credential scope, and the latest collected run into one observability view.
    No credential material is included.
    """
    tid = task_id or DC11_TASK_ID

    from backend.development_command.agent_gate import evaluate_real_agent_gate_for_task
    from backend.development_command.agent_result_collector import (
        get_agent_result_collector,
    )

    record = approval_for_task(tid)
    approval = approval_status_dict(record)

    gate = evaluate_real_agent_gate_for_task(task_id=tid, task_type="READ_ONLY_SOURCE_AUDIT")
    conditions = gate.get("conditions", {})

    budget = gate.get("BUDGET", {})
    budget_status = conditions.get("BUDGET_ENFORCEMENT_ACCEPTANCE", "BLOCKED")
    cred_status = conditions.get("CREDENTIAL_SCOPE_ACCEPTANCE", "BLOCKED")

    # Latest collected run (audit result / token usage / cost).
    runs = get_agent_result_collector().list_runs(task_id=tid, limit=1)
    latest = runs[0] if runs else {}

    return {
        "TASK_ID": tid,
        "REAL_AGENT_STATUS": "ENABLED" if gate["REAL_AGENT_GATE"] == "ENABLED" else "APPROVAL_REQUIRED",
        "REAL_AGENT_GATE": gate["REAL_AGENT_GATE"],
        "OPERATOR_APPROVAL_STATUS": approval.get("OPERATOR_APPROVAL_STATUS", "NONE"),
        "BUDGET_ENFORCEMENT_STATUS": budget_status,
        "CREDENTIAL_SCOPE_STATUS": cred_status,
        "AGENT_PROVIDER": approval.get("APPROVED_PROVIDER") or "deepseek",
        "AGENT_MODEL": approval.get("APPROVED_MODEL") or "deepseek/deepseek-flash",
        "EXECUTION_STATUS": latest.get("status"),
        "AUDIT_RESULT": latest.get("acceptance_status"),
        "TOKEN_USAGE": latest.get("token_usage"),
        "COST_STATUS": (
            "ACTUAL" if latest.get("cost_estimate") is not None else "ESTIMATE_UNAVAILABLE"
        ),
        "BLOCKING_REASON": "; ".join(gate.get("BLOCKING_CONDITIONS", [])) or None,
        "BLOCKING_CONDITIONS": gate.get("BLOCKING_CONDITIONS", []),
        "APPROVAL": approval,
    }
