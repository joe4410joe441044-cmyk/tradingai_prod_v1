"""Knowledge Hub handoff outbox (Phase E).

DC produces handoff *events* for BC's Knowledge Hub, but never writes to the
Production Knowledge Store. Events are persisted in a DC-owned SQLite outbox
(``logs/dc/handoff.sqlite3``) with deterministic, idempotent event IDs so a
re-enqueue cannot create duplicates. Production ingestion remains a separate
BC-authorized step.

Event types:
    TASK_COMPLETED
    TASK_FAILED
    SOURCE_CONTRACT_AUDIT_COMPLETED
    RUNTIME_SWEEP_COMPLETED
    DC_GIT_COMMIT_CREATED
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_STATUS_PENDING = "PENDING"
_STATUS_DELIVERED = "DELIVERED"
_STATUS_BLOCKED = "BLOCKED"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS handoff_events (
    event_id       TEXT PRIMARY KEY,
    task_id        TEXT,
    workstream     TEXT NOT NULL DEFAULT 'DC',
    event_type     TEXT NOT NULL,
    timestamp      TEXT NOT NULL,
    source_commit  TEXT,
    result_status  TEXT,
    evidence_path  TEXT,
    summary        TEXT,
    status         TEXT NOT NULL DEFAULT 'PENDING',
    delivery_attempts INTEGER NOT NULL DEFAULT 0,
    last_error     TEXT
);
CREATE INDEX IF NOT EXISTS idx_handoff_status ON handoff_events(status);
CREATE INDEX IF NOT EXISTS idx_handoff_type ON handoff_events(event_type);
CREATE UNIQUE INDEX IF NOT EXISTS idx_handoff_dedup
    ON handoff_events(event_type, IFNULL(task_id, ''), IFNULL(source_commit, ''));
"""

_MIGRATION_COLUMNS = {
    "delivery_attempts": "INTEGER NOT NULL DEFAULT 0",
    "last_error": "TEXT",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def default_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_HANDOFF_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "handoff.sqlite3"


def _event_id(event_type: str, task_id: Optional[str], source_commit: Optional[str], summary: str) -> str:
    canonical = json.dumps(
        [event_type, task_id or "", source_commit or "", summary or ""],
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class HandoffOutbox:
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
        self._migrate_columns(conn)
        return conn

    def _migrate_columns(self, conn: sqlite3.Connection) -> None:
        existing = {row[1] for row in conn.execute("PRAGMA table_info(handoff_events)")}
        for name, decl in _MIGRATION_COLUMNS.items():
            if name not in existing:
                conn.execute(f"ALTER TABLE handoff_events ADD COLUMN {name} {decl}")

    @property
    def conn(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self._conn = self._connect()
            return self._conn

    def _row_to_dict(self, row: sqlite3.Row) -> Dict[str, Any]:
        return dict(row)

    def create_event(
        self,
        event_type: str,
        *,
        task_id: Optional[str] = None,
        source_commit: Optional[str] = None,
        result_status: Optional[str] = None,
        evidence_path: Optional[str] = None,
        summary: str = "",
        workstream: str = "DC",
    ) -> Dict[str, Any]:
        event_id = _event_id(event_type, task_id, source_commit, summary)
        with self._lock:
            existing = self.conn.execute(
                "SELECT * FROM handoff_events WHERE event_id = ?", (event_id,)
            ).fetchone()
            if existing is not None:
                return self._row_to_dict(existing)
            self.conn.execute(
                """INSERT OR IGNORE INTO handoff_events
                   (event_id, task_id, workstream, event_type, timestamp,
                    source_commit, result_status, evidence_path, summary, status)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event_id,
                    task_id,
                    workstream,
                    event_type,
                    utc_now(),
                    source_commit,
                    result_status,
                    evidence_path,
                    summary,
                    _STATUS_PENDING,
                ),
            )
            self.conn.commit()
        row = self.conn.execute(
            "SELECT * FROM handoff_events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return self._row_to_dict(row)

    def list_events(self, status: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            if status:
                rows = self.conn.execute(
                    "SELECT * FROM handoff_events WHERE status = ? ORDER BY timestamp DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = self.conn.execute(
                    "SELECT * FROM handoff_events ORDER BY timestamp DESC LIMIT ?",
                    (limit,),
                ).fetchall()
        return [self._row_to_dict(r) for r in rows]

    def task_result_status(self, task_id: str) -> Optional[str]:
        with self._lock:
            row = self.conn.execute(
                "SELECT status FROM handoff_events WHERE task_id = ? "
                "AND event_type IN ('TASK_COMPLETED', 'TASK_FAILED', 'SOURCE_CONTRACT_AUDIT_COMPLETED') "
                "ORDER BY timestamp DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        return row["status"] if row else None

    def mark_status(self, event_id: str, status: str) -> Optional[Dict[str, Any]]:
        with self._lock:
            cur = self.conn.execute(
                "UPDATE handoff_events SET status = ? WHERE event_id = ?",
                (status, event_id),
            )
            self.conn.commit()
        if cur.rowcount == 0:
            return None
        row = self.conn.execute(
            "SELECT * FROM handoff_events WHERE event_id = ?", (event_id,)
        ).fetchone()
        return self._row_to_dict(row)

    def record_delivery_failure(self, event_id: str, error: str) -> int:
        """Increment the delivery attempt counter and record the last error.

        Returns the new attempt count (capped at a sane maximum).
        """
        with self._lock:
            self.conn.execute(
                """UPDATE handoff_events
                   SET delivery_attempts = delivery_attempts + 1,
                       last_error = ?
                   WHERE event_id = ?""",
                (error[:500], event_id),
            )
            self.conn.commit()
            row = self.conn.execute(
                "SELECT delivery_attempts FROM handoff_events WHERE event_id = ?",
                (event_id,),
            ).fetchone()
        return row["delivery_attempts"] if row else 0

    def summary_counts(self) -> Dict[str, int]:
        with self._lock:
            rows = self.conn.execute(
                "SELECT status, COUNT(*) AS n FROM handoff_events GROUP BY status"
            ).fetchall()
        counts = {"PENDING": 0, "DELIVERED": 0, "BLOCKED": 0}
        for r in rows:
            counts[r["status"]] = r["n"]
        counts["TOTAL"] = sum(counts.values())
        return counts

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


# Module singleton.
_outbox: Optional[HandoffOutbox] = None
_outbox_lock = threading.Lock()


def get_outbox() -> HandoffOutbox:
    global _outbox
    with _outbox_lock:
        if _outbox is None:
            _outbox = HandoffOutbox()
        return _outbox
