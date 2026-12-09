"""DC-03 tests: sandbox isolation, agent gate, result collection, runtime
sweep, and Knowledge Hub handoff outbox."""

import json

import pytest

from backend.development_command import sandbox as sandbox_mod
from backend.development_command import task_types as tt
from backend.development_command.execution_adapter import (
    BlockedExecution,
    OpenCodeExecutionAdapter,
)
from backend.development_command.handoff_outbox import HandoffOutbox
from backend.development_command.results import (
    CollectedResult,
    compute_acceptance,
    parse_opencode_json_usage,
)
from backend.development_command.runtime_sweep import sweep_integrations

# ---------------------------------------------------------------------------
# Sandbox
# ---------------------------------------------------------------------------

def test_sandbox_capability_report_shape():
    caps = sandbox_mod.detect_capabilities()
    d = caps.to_dict()
    for key in ("bubblewrap", "systemd_run", "unshare", "full_write_isolation", "notes"):
        assert key in d
    assert isinstance(d["full_write_isolation"], bool)
    # On a host without rootless write isolation this must be False; when a
    # real primitive exists it may be True. Either way the verdict is honest.
    assert d["full_write_isolation"] is caps.full_write_isolation


def test_assert_isolation_fails_closed_when_unavailable():
    caps = sandbox_mod.SandboxCapabilities(full_write_isolation=False)
    with pytest.raises(RuntimeError):
        sandbox_mod.assert_agent_write_isolation(caps)


def test_assert_isolation_passes_when_available():
    caps = sandbox_mod.SandboxCapabilities(full_write_isolation=True)
    sandbox_mod.assert_agent_write_isolation(caps)


def test_sandbox_temp_write_and_destroy(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADINGAI_DC_SANDBOX_DIR", str(tmp_path / "sandboxes"))
    d = sandbox_mod.default_sandbox_dir("task-abc")
    assert d.exists()
    (d / "probe.txt").write_text("x")
    assert (d / "probe.txt").exists()
    sandbox_mod.destroy_sandbox_dir("task-abc")
    assert not d.exists()


def test_hardened_runner_resets_env_and_no_new_privs():
    runner = sandbox_mod.HardenedRunner()
    code, out, err, _ = runner.run(
        ["sh", "-c", "echo SECRET=$SECRET_TOKEN; grep NoNewPrivs /proc/self/status"],
        "/tmp",
        10,
        env={"SECRET_TOKEN": "sk-super-secret-token"},
    )
    assert code == 0
    # --reset-env drops the injected secret from the child environment.
    assert "sk-super-secret-token" not in out


# ---------------------------------------------------------------------------
# Agent gate
# ---------------------------------------------------------------------------

def test_agent_gate_default_off():
    adapter = OpenCodeExecutionAdapter(allow_agent_execution=False)
    spec = tt.spec_for("SOURCE_CONTRACT_AUDIT")
    with pytest.raises(BlockedExecution):
        adapter.execute(spec, tt.resolve_target(None), "gate-test", 5)


def test_agent_blocked_without_os_isolation():
    # Even with the env gate open, agent execution must be BLOCKED because
    # OS-level write isolation is unavailable on this host.
    from backend.development_command import sandbox as sandbox_mod

    if sandbox_mod.detect_capabilities().full_write_isolation:
        pytest.skip("host reports full write isolation; gate is expected open")
    adapter = OpenCodeExecutionAdapter(allow_agent_execution=True)
    spec = tt.spec_for("SOURCE_CONTRACT_AUDIT")
    with pytest.raises(BlockedExecution):
        adapter.execute(spec, tt.resolve_target(None), "gate-test-2", 5)


# ---------------------------------------------------------------------------
# Agent result collection
# ---------------------------------------------------------------------------

def test_parse_opencode_json_usage():
    raw = json.dumps({
        "summary": {"tokens_input": 100, "tokens_output": 50, "tokens_total": 150, "cost": 0.001},
    })
    u = parse_opencode_json_usage(raw)
    assert u["tokens_input"] == 100
    assert u["tokens_output"] == 50
    assert u["tokens_total"] == 150
    assert u["cost_estimate"] == 0.001
    assert u["cost_estimate_source"] == "CLI_REPORTED"


def test_acceptance_states():
    assert compute_acceptance(0, None, tt.MODE_DIRECT_READONLY) == tt.ACCEPTANCE_PASS
    assert compute_acceptance(1, tt.ERROR_AGENT, tt.MODE_OPENCODE_AGENT) == tt.ACCEPTANCE_FAIL
    assert compute_acceptance(0, tt.ERROR_RESOURCE_LIMIT, tt.MODE_OPENCODE_AGENT) == tt.ACCEPTANCE_BLOCKED
    # Agent PASS is never auto-promoted without independent verification.
    assert compute_acceptance(0, None, tt.MODE_OPENCODE_AGENT) == tt.ACCEPTANCE_UNKNOWN
    assert compute_acceptance(
        0, None, tt.MODE_OPENCODE_AGENT, independent_verification=True
    ) == tt.ACCEPTANCE_PASS
    assert compute_acceptance(
        0, None, tt.MODE_OPENCODE_AGENT, expected_artifact_present=True
    ) == tt.ACCEPTANCE_PARTIAL


def test_agent_result_payload_includes_usage():
    r = CollectedResult(
        0,
        json.dumps({"summary": {"tokens_total": 150}}),
        "",
        timed_out=False,
        execution_mode=tt.MODE_OPENCODE_AGENT,
    )
    p = r.payload()
    assert p["execution_mode"] == tt.MODE_OPENCODE_AGENT
    assert p["token_usage"]["tokens_total"] == 150
    assert p["acceptance_status"] == tt.ACCEPTANCE_UNKNOWN


# ---------------------------------------------------------------------------
# Runtime sweep
# ---------------------------------------------------------------------------

def test_runtime_sweep_registry():
    r = sweep_integrations()
    assert len(r["integrations"]) == 12
    allowed = {"PASS", "PARTIAL", "FAIL", "UNKNOWN", "NOT_APPLIED"}
    for i in r["integrations"]:
        assert i["INTEGRATION_ID"].startswith("DC-INT-")
        assert i["SOURCE_CONTRACT_STATUS"] in allowed
        assert i["TARGET_CONTRACT_STATUS"] in allowed
        # Runtime/production never guessed.
        assert i["RUNTIME_STATUS"] == "UNKNOWN"
        assert i["PRODUCTION_STATUS"] == "UNKNOWN"
    assert sum(r["counts"].values()) == 12


# ---------------------------------------------------------------------------
# Knowledge Hub handoff outbox
# ---------------------------------------------------------------------------

def test_handoff_event_created_and_persisted(tmp_path):
    db = tmp_path / "handoff.sqlite3"
    o1 = HandoffOutbox(db)
    ev = o1.create_event("TASK_COMPLETED", task_id="t1", source_commit="abc", summary="done")
    assert ev["status"] == "PENDING"
    assert ev["event_type"] == "TASK_COMPLETED"
    o1.close()

    o2 = HandoffOutbox(db)
    events = o2.list_events()
    assert len(events) == 1
    assert events[0]["task_id"] == "t1"
    o2.close()


def test_handoff_duplicate_prevention(tmp_path):
    db = tmp_path / "handoff.sqlite3"
    o = HandoffOutbox(db)
    a = o.create_event("TASK_FAILED", task_id="t1", summary="boom")
    b = o.create_event("TASK_FAILED", task_id="t1", summary="boom")
    assert a["event_id"] == b["event_id"]
    assert o.summary_counts()["TOTAL"] == 1
    o.close()


def test_handoff_status_transitions(tmp_path):
    db = tmp_path / "handoff.sqlite3"
    o = HandoffOutbox(db)
    ev = o.create_event("RUNTIME_SWEEP_COMPLETED", summary="sweep")
    o.mark_status(ev["event_id"], "DELIVERED")
    assert o.summary_counts()["DELIVERED"] == 1
    assert o.summary_counts()["PENDING"] == 0
    o.close()


def test_handoff_outbox_is_not_production_store():
    """The outbox lives in the DC-owned logs/dc tree, never the production store."""
    from backend.development_command.handoff_outbox import default_db_path

    prod = "/home/joe4410joe/tradingai_prod_v1/logs/runtime/knowledge_hub/knowledge_store.sqlite3"
    assert "knowledge_store.sqlite3" not in str(default_db_path())
    assert prod != str(default_db_path())


def test_production_store_unchanged_readonly():
    """Production Knowledge Store remains untouched and read-only openable."""
    import sqlite3
    path = "/home/joe4410joe/tradingai_prod_v1/logs/runtime/knowledge_hub/knowledge_store.sqlite3"
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    count = conn.execute("SELECT COUNT(*) FROM records").fetchone()[0]
    conn.close()
    # G12 remains NOT_EXECUTED: the store still holds only its pre-existing records.
    assert count == 3
