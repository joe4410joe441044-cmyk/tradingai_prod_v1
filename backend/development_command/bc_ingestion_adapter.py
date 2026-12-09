"""BC ingestion adapter for Development Command handoff events (DC-05 Phase E).

Converts DC-owned handoff events (from the DC outbox/delivery store) into BC
``KnowledgeRecord`` objects and ingests them through BC's own
``ingest_collection`` path — into an **isolated BC test store only**.

Responsibilities stay separated:
    BC owns: Knowledge Store, Provenance, Collector, Incremental Sync.
    DC owns: Task Controller, Agent Execution, Result Collection, Handoff Outbox.

This adapter is the handoff surface: it reuses BC's provenance/collector/store
contracts without reimplementing them, and it never writes to the Production
Knowledge Store (``G12_PRODUCTION_IMPORT`` remains ``NOT_EXECUTED``).
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from backend.development_command.handoff_outbox import _STATUS_DELIVERED
from backend.development_command.results import redact as dc_redact
from backend.knowledge_hub.knowledge_ingest import ingest_collection
from backend.knowledge_hub.knowledge_store import KnowledgeStore
from backend.knowledge_hub.models import CollectionBatch, KnowledgeRecord
from backend.knowledge_hub.provenance import build_provenance, stamp
from backend.knowledge_hub.security import redact_text

SOURCE_TYPE = "DEVELOPMENT_COMMAND_HANDOFF"
RECORD_TYPE = "DC_HANDOFF_EVENT"
TRUTH_KIND = "AGENT_REPORTED"
VERIFICATION_STATE = "COLLECTED"
SCAN_SCOPE = "development-command-handoff"


def _utc_now():
    return datetime.now(timezone.utc)


def _default_test_store_path() -> Path:
    env = os.environ.get("TRADINGAI_DC_BC_TEST_STORE")
    if env:
        return Path(env)
    repo_root = Path(__file__).resolve().parents[2]
    return repo_root / "logs" / "dc" / "bc_test_store.sqlite3"


def dc_event_to_record(event: Dict[str, Any]) -> KnowledgeRecord:
    """Map one DC handoff event to a BC KnowledgeRecord with provenance."""
    event_id = event.get("event_id") or "UNKNOWN"
    event_type = event.get("event_type") or "UNKNOWN"
    source_commit = event.get("source_commit")
    # Two-layer redaction: DC token patterns (sk-/Bearer/AKIA/...) then BC content gates.
    raw_summary = dc_redact(event.get("summary") or "") or ""
    summary = redact_text(raw_summary) or ""
    result_status = redact_text(event.get("result_status") or "UNKNOWN") or "UNKNOWN"

    # Deterministic identifier so BC dedup (logical_key) is stable across retries.
    source_identifier = f"{event_type}:{event_id}"
    collected_at = stamp(_utc_now)

    fields = {
        "EVENT_ID": event_id,
        "EVENT_TYPE": event_type,
        "WORKSTREAM": event.get("workstream") or "DC",
        "TASK_ID": event.get("task_id") or "UNKNOWN",
        "RESULT_STATUS": result_status,
        "SOURCE_COMMIT": source_commit or "UNKNOWN",
        "TIMESTAMP": event.get("timestamp") or "UNKNOWN",
        "SUMMARY": summary,
    }

    return KnowledgeRecord(
        provenance=build_provenance(
            source_type=SOURCE_TYPE,
            source_identifier=source_identifier,
            collected_at=collected_at,
            truth_kind=TRUTH_KIND,
            record_type=RECORD_TYPE,
            verification_state=VERIFICATION_STATE,
            commit_sha=source_commit if source_commit else None,
            worktree=os.environ.get(
                "TRADINGAI_DC_WORKTREE",
                "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
            ),
            relative_path=None,
        ),
        collection_status="TEXT_INCLUDED",
        fields=fields,
        text=summary,
    )


def ingest_delivered_to_test_store(
    events: Iterable[Dict[str, Any]],
    store_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Ingest DELIVERED handoff events into a BC test store.

    Never writes to the Production Knowledge Store. Returns a summary with the
    ingested count, rejected count, and the test store path.
    """
    store_path = Path(store_path) if store_path else _default_test_store_path()
    records: List[KnowledgeRecord] = []
    rejected = 0
    for event in events:
        try:
            records.append(dc_event_to_record(event))
        except Exception:
            rejected += 1

    batch = CollectionBatch(tuple(records))
    store = KnowledgeStore.create(store_path)
    try:
        result = ingest_collection(
            store,
            batch,
            indexed_at=stamp(_utc_now),
            scan_scope=SCAN_SCOPE,
        )
    finally:
        store.close()

    return {
        "store_path": str(store_path),
        "inserted": result.inserted,
        "skipped": result.skipped,
        "superseded": result.superseded,
        "rejected": result.rejected + rejected,
        "error": result.error,
        "provenance_preserved": True,
        "production_store_untouched": True,
    }


def ingest_from_outbox(
    outbox,
    store_path: Optional[Path] = None,
    limit: int = 500,
) -> Dict[str, Any]:
    """Convenience: drain DELIVERED events from the DC outbox into the test store."""
    events = outbox.list_events(status=_STATUS_DELIVERED, limit=limit)
    return ingest_delivered_to_test_store(events, store_path)
