"""DC-07 tests: sandbox activation regression + knowledge handoff acceptance.

Two concerns:

1. Sandbox *policy* must derive backend availability from an injected
   capability snapshot (so unit tests and gate evaluation are independent of
   the live host state). This is the regression fix applied in DC-07 after
   bubblewrap was installed on the host.

2. The knowledge handoff path (DC outbox -> delivery staging -> BC test store)
   must deliver, dedup, preserve provenance, redact secrets, and honour the
   retry policy — without ever touching the Production Knowledge Store.
"""

from pathlib import Path

import pytest

from backend.development_command import sandbox as caps_mod
from backend.development_command import sandbox_backend as sb
from backend.development_command import sandbox_policy as sp
from backend.development_command.handoff_delivery import (
    HandoffDeliveryStore,
    deliver_pending,
)
from backend.development_command.handoff_outbox import HandoffOutbox


# ---------------------------------------------------------------------------
# Sandbox policy: injected capability snapshots drive availability
# ---------------------------------------------------------------------------

def _no_isolation_caps():
    return caps_mod.SandboxCapabilities(
        bubblewrap=False,
        podman=False,
        docker=False,
        systemd_run=True,
        unshare=True,
        user_namespaces_root_mappable=False,
        systemd_run_sandbox_enforced=False,
        setpriv=True,
        full_write_isolation=False,
    )


def _full_isolation_caps():
    return caps_mod.SandboxCapabilities(
        bubblewrap=True,
        podman=False,
        docker=False,
        systemd_run=True,
        unshare=True,
        user_namespaces_root_mappable=True,
        systemd_run_sandbox_enforced=False,
        setpriv=True,
        full_write_isolation=True,
    )


def test_dc07_backend_available_honors_injected_caps():
    b = sb.BubblewrapBackend()
    assert b.available(_no_isolation_caps()) is False
    assert b.available(_full_isolation_caps()) is True
    p = sb.RootlessPodmanBackend()
    assert p.available(_no_isolation_caps()) is False
    assert p.available(_full_isolation_caps()) is False  # podman never enabled


def test_dc07_policy_fails_closed_with_injected_no_isolation():
    v = sp.evaluate(_no_isolation_caps(), backend="auto", required=True)
    assert v.backend_name == "none"
    assert v.full_write_isolation is False
    assert v.agent_execution_allowed is False
    assert "FULL_WRITE_ISOLATION_UNAVAILABLE" in v.blocking_conditions


def test_dc07_policy_opens_with_injected_full_isolation():
    v = sp.evaluate(_full_isolation_caps(), backend="auto", required=True)
    assert v.backend_name == "bwrap"
    assert v.full_write_isolation is True
    assert v.agent_execution_allowed is True


# ---------------------------------------------------------------------------
# Knowledge handoff acceptance (DC-07 Phase G)
# ---------------------------------------------------------------------------

def test_dc07_knowledge_handoff_full_path(tmp_path):
    from backend.development_command.bc_ingestion_adapter import (
        dc_event_to_record,
        ingest_delivered_to_test_store,
    )

    outbox = HandoffOutbox(tmp_path / "outbox.sqlite3")
    delivery = HandoffDeliveryStore(tmp_path / "delivery.sqlite3")
    test_store = tmp_path / "bc_test_store.sqlite3"

    secret = "sk-ABCD1234supersecret"

    # 1. Emit one handoff event whose summary carries a secret.
    ev = outbox.create_event(
        "SOURCE_CONTRACT_AUDIT_COMPLETED",
        task_id="DC-07-AUDIT",
        source_commit="dd6f2910",
        result_status="PASS",
        summary=f"audit passed; leaked token {secret}",
    )
    assert ev["status"] == "PENDING"

    # 2. Deliver PENDING -> delivery staging.
    summary = deliver_pending(outbox, delivery)
    assert summary["delivered"] == 1
    assert delivery.count() == 1
    assert outbox.summary_counts()["DELIVERED"] == 1

    # 3. Dedup: re-creating the same event is idempotent (same event_id).
    dup = outbox.create_event(
        "SOURCE_CONTRACT_AUDIT_COMPLETED",
        task_id="DC-07-AUDIT",
        source_commit="dd6f2910",
        result_status="PASS",
        summary=f"audit passed; leaked token {secret}",
    )
    assert dup["event_id"] == ev["event_id"]
    assert outbox.summary_counts()["TOTAL"] == 1

    # 4. Ingest DELIVERED -> BC test store (redaction + provenance preserved).
    res = ingest_delivered_to_test_store(outbox.list_events(), test_store)
    assert res["inserted"] == 1
    assert res["production_store_untouched"] is True
    assert res["provenance_preserved"] is True

    rec = dc_event_to_record(ev)
    assert secret not in (rec.text or "")
    assert secret not in (rec.fields.get("SUMMARY") or "")
    assert rec.provenance is not None
    assert rec.provenance.source_type == "DEVELOPMENT_COMMAND_HANDOFF"

    # 5. Retry policy: a repeated failure increments attempts and eventually
    #    blocks; the event is never dropped silently.
    ev2 = outbox.create_event(
        "RUNTIME_SWEEP_COMPLETED",
        task_id="DC-07-SWEEP",
        summary="sweep done",
    )
    for _ in range(3):
        outbox.record_delivery_failure(ev2["event_id"], "simulated failure")
    assert outbox.conn.execute(
        "SELECT delivery_attempts FROM handoff_events WHERE event_id = ?",
        (ev2["event_id"],),
    ).fetchone()["delivery_attempts"] == 3
