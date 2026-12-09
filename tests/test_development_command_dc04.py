"""DC-04 tests: sandbox backend/policy, runtime evidence, and handoff delivery."""

import json

import pytest

from backend.development_command import runtime_evidence as re
from backend.development_command import sandbox as caps_mod
from backend.development_command import sandbox_backend as sb
from backend.development_command import sandbox_policy as sp
from backend.development_command.handoff_delivery import (
    HandoffDeliveryStore,
    deliver_pending,
)
from backend.development_command.handoff_outbox import HandoffOutbox

# ---------------------------------------------------------------------------
# Sandbox backend + policy
# ---------------------------------------------------------------------------

def test_backend_registry_ordered():
    names = [b.name for b in sb.BACKENDS]
    assert names == ["bwrap", "podman", "readonly_snapshot", "none"]
    assert sb.backend_by_name("readonly_snapshot").name == "readonly_snapshot"
    with pytest.raises(ValueError):
        sb.backend_by_name("nope")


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


def test_policy_fails_closed_auto():
    v = sp.evaluate(_no_isolation_caps(), backend="auto", required=True)
    assert v.backend_name == "none"
    assert v.full_write_isolation is False
    assert v.agent_execution_allowed is False
    assert "FULL_WRITE_ISOLATION_UNAVAILABLE" in v.blocking_conditions


def test_policy_respects_required_false():
    v = sp.evaluate(_no_isolation_caps(), backend="readonly_snapshot", required=False)
    assert v.backend_name == "readonly_snapshot"
    assert v.full_write_isolation is False
    assert v.agent_execution_allowed is False  # still not full isolation


def test_policy_assert_raises_when_blocked():
    with pytest.raises(RuntimeError):
        sp.assert_agent_execution_allowed(sp.evaluate(_no_isolation_caps(), backend="auto"))


def test_policy_accepts_full_isolation_backend(monkeypatch):
    caps = caps_mod.SandboxCapabilities(
        bubblewrap=True,
        user_namespaces_root_mappable=True,
        full_write_isolation=True,
    )
    monkeypatch.setattr(sb.BubblewrapBackend, "available", lambda self, caps=None: True)
    v = sp.evaluate(caps, backend="bwrap", required=True)
    assert v.backend_name == "bwrap"
    assert v.full_write_isolation is True
    assert v.agent_execution_allowed is True


def test_readonly_snapshot_denies_naive_write(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADINGAI_DC_SANDBOX_DIR", str(tmp_path / "sandboxes"))
    backend = sb.ReadOnlySnapshotBackend()
    src = tmp_path / "src"
    src.mkdir()
    (src / "f.txt").write_text("original")
    ctx = backend.prepare("snapshot-test", str(src))
    try:
        target = pytest.importorskip("pathlib").Path(ctx.source_path) / "f.txt"
        with pytest.raises(OSError):
            target.write_text("modified")
    finally:
        backend.destroy(ctx)


def test_noop_backend_available_but_not_isolating():
    b = sb.NoopBackend()
    assert b.available() is True
    assert b.provides_full_isolation is False


# ---------------------------------------------------------------------------
# Runtime evidence (offline, via injected fetcher)
# ---------------------------------------------------------------------------

def _fake_fetcher(responses):
    def fetcher(url):
        for prefix, (code, body) in responses:
            if url.endswith(prefix):
                return code, body, None
        return 0, "", "unexpected url " + url

    return fetcher


def test_runtime_evidence_classifies_pass():
    resp = [
        ("/api/money-management/status", (200, json.dumps({"schemaVersion": "money-management-http/v1"}))),
        ("/api/bot/status", (200, json.dumps({"status": "STOPPED"}))),
    ]
    r = re.collect_runtime_evidence(base_url="http://x", fetch=_fake_fetcher(resp))
    by_id = {i["INTEGRATION_ID"]: i for i in r["integrations"]}
    assert by_id["DC-INT-001"]["RUNTIME_STATUS"] == "PASS"


def test_runtime_evidence_auth_required_unknown():
    resp = [
        ("/api/money-management/status", (401, "{}")),
        ("/api/bot/status", (401, "{}")),
    ]
    r = re.collect_runtime_evidence(base_url="http://x", fetch=_fake_fetcher(resp))
    by_id = {i["INTEGRATION_ID"]: i for i in r["integrations"]}
    assert by_id["DC-INT-001"]["RUNTIME_STATUS"] == "UNKNOWN"
    assert "auth" in by_id["DC-INT-001"]["RUNTIME_NOTE"]


def test_runtime_evidence_frontend_only_unknown():
    r = re.collect_runtime_evidence(base_url="http://x", fetch=_fake_fetcher([]))
    by_id = {i["INTEGRATION_ID"]: i for i in r["integrations"]}
    assert by_id["DC-INT-004"]["RUNTIME_STATUS"] == "UNKNOWN"
    assert by_id["DC-INT-010"]["RUNTIME_STATUS"] == "NOT_APPLIED"


def test_runtime_evidence_unreachable_unknown():
    r = re.collect_runtime_evidence(base_url="http://x", fetch=_fake_fetcher([]))
    by_id = {i["INTEGRATION_ID"]: i for i in r["integrations"]}
    assert by_id["DC-INT-006"]["RUNTIME_STATUS"] == "UNKNOWN"


def test_runtime_evidence_counts_sum_to_integration_count():
    r = re.collect_runtime_evidence(base_url="http://x", fetch=_fake_fetcher([]))
    assert sum(r["counts"].values()) == 12


# ---------------------------------------------------------------------------
# Knowledge Hub delivery
# ---------------------------------------------------------------------------

def test_deliver_pending_and_dedup(tmp_path):
    ob = HandoffOutbox(tmp_path / "outbox.sqlite3")
    dv = HandoffDeliveryStore(tmp_path / "delivery.sqlite3")
    ob.create_event("TASK_COMPLETED", task_id="t1", summary="done")
    ob.create_event("TASK_FAILED", task_id="t2", summary="boom")

    r = deliver_pending(ob, dv)
    assert r["delivered"] == 2
    assert ob.summary_counts()["DELIVERED"] == 2
    assert dv.count() == 2

    # Re-delivery is a no-op (dedup).
    r2 = deliver_pending(ob, dv)
    assert r2["delivered"] == 0
    assert dv.count() == 2


def test_delivery_failure_marks_blocked_after_attempts(tmp_path, monkeypatch):
    monkeypatch.setattr("backend.development_command.handoff_delivery.MAX_DELIVERY_ATTEMPTS", 2)
    ob = HandoffOutbox(tmp_path / "outbox.sqlite3")

    class BrokenStore:
        def record(self, event):
            raise RuntimeError("disk full")

    ob.create_event("TASK_FAILED", task_id="t1", summary="boom")
    r = deliver_pending(ob, BrokenStore())
    assert r["failed"] == 1
    assert ob.summary_counts()["PENDING"] == 1

    # Second failure exceeds the cap -> BLOCKED.
    r = deliver_pending(ob, BrokenStore())
    assert r["blocked"] == 1
    assert ob.summary_counts()["BLOCKED"] == 1


def test_delivery_store_is_dc_owned(tmp_path):
    dv = HandoffDeliveryStore(tmp_path / "delivery.sqlite3")
    assert "knowledge_store.sqlite3" not in str(dv._path)


def test_outbox_records_delivery_attempts(tmp_path):
    ob = HandoffOutbox(tmp_path / "outbox.sqlite3")
    ev = ob.create_event("TASK_FAILED", task_id="t1", summary="boom")
    n = ob.record_delivery_failure(ev["event_id"], "boom")
    assert n == 1
    n = ob.record_delivery_failure(ev["event_id"], "boom")
    assert n == 2
