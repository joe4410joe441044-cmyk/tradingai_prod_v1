"""DC-05 tests: BC ingestion adapter, runtime reconciliation, and fail-closed agent gate."""

import os
from pathlib import Path

import pytest

from backend.development_command import runtime_reconciliation as rr
from backend.development_command.bc_ingestion_adapter import (
    SOURCE_TYPE,
    dc_event_to_record,
    ingest_delivered_to_test_store,
)
from backend.development_command.execution_adapter import BlockedExecution
from backend.development_command.handoff_outbox import HandoffOutbox

# ---------------------------------------------------------------------------
# BC ingestion adapter (Phase E)
# ---------------------------------------------------------------------------


def test_dc_event_to_record_preserves_provenance():
    event = {
        "event_id": "evt-1",
        "event_type": "TASK_COMPLETED",
        "task_id": "t-9",
        "source_commit": "abc1234",
        "result_status": "PASS",
        "summary": "audit complete",
        "timestamp": "2026-12-08T00:00:00Z",
    }
    record = dc_event_to_record(event)
    assert record.collection_status == "TEXT_INCLUDED"
    prov = record.provenance
    assert prov.source_type == SOURCE_TYPE
    assert prov.record_type == "DC_HANDOFF_EVENT"
    assert prov.truth_kind == "AGENT_REPORTED"
    assert prov.verification_state == "COLLECTED"
    assert prov.commit_sha == "abc1234"
    assert prov.source_identifier == "TASK_COMPLETED:evt-1"


def test_dc_event_to_record_redacts_secrets():
    event = {
        "event_id": "evt-2",
        "event_type": "TASK_FAILED",
        "summary": "failed with sk-abcdefghijklmnop1234567890 and Bearer abcdefghijklmnopqrstuvwxyz",
    }
    record = dc_event_to_record(event)
    text = record.text or ""
    assert "sk-abcdefghijklmnop1234567890" not in text
    assert "abcdefghijklmnopqrstuvwxyz" not in text


def test_ingest_dedup_and_test_store_only(tmp_path):
    ob = HandoffOutbox(str(tmp_path / "outbox.sqlite3"))
    ob.create_event(
        "TASK_COMPLETED",
        task_id="t-1",
        source_commit="deadbeef",
        result_status="PASS",
        summary="first handoff",
    )
    ob.mark_status(ob.list_events()[0]["event_id"], "DELIVERED")

    store_path = tmp_path / "bc_test.sqlite3"
    first = ingest_delivered_to_test_store(ob.list_events(), store_path)
    assert first["inserted"] == 1
    assert first["rejected"] == 0
    assert first["error"] is None
    assert first["production_store_untouched"] is True

    # Dedup: second ingest skips, does not re-insert.
    second = ingest_delivered_to_test_store(ob.list_events(), store_path)
    assert second["inserted"] == 0
    assert second["skipped"] == 1


def test_default_test_store_is_dc_owned_not_production():
    from backend.development_command.bc_ingestion_adapter import _default_test_store_path

    path = _default_test_store_path()
    assert "logs/dc" in str(path)
    assert "knowledge_hub/knowledge_store.sqlite3" not in str(path)


# ---------------------------------------------------------------------------
# Runtime reconciliation (Phase D)
# ---------------------------------------------------------------------------


def test_reconcile_classifies_causes():
    result = rr.reconcile()
    by_id = {r["INTEGRATION_ID"]: r for r in result["reconciled"]}
    assert by_id["DC-INT-012"]["CAUSE"] == "AUTH_REQUIRED"
    assert by_id["DC-INT-010"]["CAUSE"] == "UNIMPLEMENTED"
    assert by_id["DC-INT-004"]["CAUSE"] == "FRONTEND_ONLY"


def test_reconcile_handoff_candidates_have_owner_and_fix():
    result = rr.reconcile()
    handoffs = {h["INTEGRATION_ID"]: h for h in result["handoffCandidates"]}
    assert "DC-INT-011" in handoffs
    candidate = handoffs["DC-INT-011"]
    assert candidate["OWNER_WORKSTREAM"] in ("BB", "UNKNOWN")
    assert candidate["RECOMMENDED_FIX"]
    assert candidate["PRIORITY"] in ("LOW", "MEDIUM", "HIGH")


def test_reconcile_counts_match_dc04_baseline():
    result = rr.reconcile()
    counts = result["counts"]
    assert counts["PASS"] == 6
    assert counts["PARTIAL"] == 2
    assert counts["UNKNOWN"] == 3
    assert counts["NOT_APPLIED"] == 1


# ---------------------------------------------------------------------------
# Fail-closed agent gate (Phase A/C)
# ---------------------------------------------------------------------------


def test_agent_gate_blocked_without_full_isolation():
    # On a host with no full write isolation, the agent execution path must
    # raise BlockedExecution (never silently run or hang).
    from backend.development_command import execution_adapter as ea
    from backend.development_command import sandbox as caps
    from backend.development_command import task_types as tt

    adapter = ea.OpenCodeExecutionAdapter(bin_path="opencode", allow_agent_execution=True)
    caps_mod = caps.detect_capabilities()
    if caps_mod.full_write_isolation:
        pytest.skip("host reports full write isolation; gate is expected open")
    with pytest.raises(BlockedExecution):
        adapter._agent(tt.spec_for("SOURCE_CONTRACT_AUDIT"), "DC", "t-gate", 600)
