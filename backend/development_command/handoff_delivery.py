"""Knowledge Hub handoff delivery (DC-04 Phase E).

Drains PENDING events from the DC outbox into a DC-owned delivery store
(``logs/dc/handoff_delivery.sqlite3``) and marks them DELIVERED. This is the
safe handoff surface toward BC; it never writes to the Production Knowledge
Store. BC's own ingestion of these records remains a separate, operator
authorized step.

Delivery is idempotent (dedup by ``event_id``) and retry-aware: a failed
delivery leaves the event PENDING and increments a counter; after
``MAX_DELIVERY_ATTEMPTS`` the event is marked BLOCKED for operator attention.
"""

from __future__ import annotations

import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.development_command.handoff_outbox import (
    HandoffOutbox,
    _STATUS_BLOCKED,
    _STATUS_DELIVERED,
    _STATUS_PENDING,
    utc_now,
)

MAX_DELIVERY_ATTEMPTS = int(os.environ.get("DC_HANDOFF_MAX_DELIVERY_ATTEMPTS", "3"))

_SCHEMA = """
CREATE TABLE IF NOT EXISTS delivered_events (
    event_id       TEXT PRIMARY KEY,
    task_id        TEXT,
    workstream     TEXT,
    event_type     TEXT,
    source_commit  TEXT,
    result_status  TEXT,
    evidence_path  TEXT,
    timestamp      TEXT,
    summary        TEXT,
    delivered_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_delivered_type ON delivered_events(event_type);
"""


def default_delivery_db_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_HANDOFF_DELIVERY_DB")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "handoff_delivery.sqlite3"


class HandoffDeliveryStore:
    """DC-owned staging store for delivered handoff events."""

    def __init__(self, db_path: Optional[Path] = None):
        self._path = Path(db_path) if db_path else default_delivery_db_path()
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

    def record(self, event: Dict[str, Any]) -> bool:
        """Idempotently record a delivered event. Returns True if newly stored."""
        with self._lock:
            cur = self.conn.execute(
                """INSERT OR IGNORE INTO delivered_events
                   (event_id, task_id, workstream, event_type, source_commit,
                    result_status, evidence_path, timestamp, summary, delivered_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    event.get("event_id"),
                    event.get("task_id"),
                    event.get("workstream", "DC"),
                    event.get("event_type"),
                    event.get("source_commit"),
                    event.get("result_status"),
                    event.get("evidence_path"),
                    event.get("timestamp"),
                    event.get("summary"),
                    utc_now(),
                ),
            )
            self.conn.commit()
            return cur.rowcount == 1

    def list_delivered(self, limit: int = 500) -> List[Dict[str, Any]]:
        limit = max(1, min(limit, 1000))
        with self._lock:
            rows = self.conn.execute(
                "SELECT * FROM delivered_events ORDER BY delivered_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def count(self) -> int:
        with self._lock:
            return self.conn.execute("SELECT COUNT(*) FROM delivered_events").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None


def _record_attempt(outbox: HandoffOutbox, event_id: str, error: str) -> None:
    outbox.record_delivery_failure(event_id, error)


def deliver_pending(
    outbox: HandoffOutbox,
    delivery: Optional[HandoffDeliveryStore] = None,
    limit: int = 100,
) -> Dict[str, Any]:
    """Deliver PENDING events to the DC-owned store.

    Returns a summary with delivered/failed/blocked counts. A failure does not
    drop the event; it stays PENDING (or becomes BLOCKED after the attempt cap).
    """
    delivery = delivery or HandoffDeliveryStore()
    pending = outbox.list_events(status=_STATUS_PENDING, limit=limit)
    delivered = 0
    failed = 0
    blocked = 0

    for event in pending:
        try:
            delivery.record(event)
            outbox.mark_status(event["event_id"], _STATUS_DELIVERED)
            delivered += 1
        except Exception as exc:  # noqa: BLE001 - record failure and keep retrying
            attempts = outbox.record_delivery_failure(event["event_id"], str(exc))
            if attempts >= MAX_DELIVERY_ATTEMPTS:
                outbox.mark_status(event["event_id"], _STATUS_BLOCKED)
                blocked += 1
            else:
                failed += 1

    return {
        "delivered": delivered,
        "failed": failed,
        "blocked": blocked,
        "delivery_store": str(getattr(delivery, "_path", "<unknown>")),
    }
