"""DC-08 tests: agent runtime, credential scope, budget enforcement, real-agent gate."""

import os

import pytest

from backend.development_command import budget_controller as bctl
from backend.development_command import budget_policy as bpol
from backend.development_command import budget_store as bstore
from backend.development_command.agent_gate import evaluate_real_agent_gate
from backend.development_command.agent_runtime import AgentRuntime, AgentRuntimeConfig
from backend.development_command.agent_runtime_policy import evaluate_runtime


# ---------------------------------------------------------------------------
# Budget policy + enforcement
# ---------------------------------------------------------------------------

def _enforcing_policy(tier=bpol.TIER_PROVIDER_SIDE, cap=0.50):
    p = bpol.BudgetPolicy(
        provider="deepseek",
        model="deepseek/deepseek-flash",
        max_cost_usd=cap,
        max_input_tokens=100_000,
        max_output_tokens=10_000,
        max_requests=1,
        max_runtime_seconds=600,
        max_concurrent=1,
        enforcement_tier=tier,
        price_known=True,
    )
    # Provide verifiable evidence for the claimed tier.
    if tier == bpol.TIER_PROVIDER_SIDE:
        p.provider_side_hard_limit_verified = True
    elif tier in (bpol.TIER_GATEWAY, bpol.TIER_REQUEST_LEVEL):
        p.gateway_url = "http://127.0.0.1:9/budget"
    return p


def test_budget_policy_estimation_only_is_not_enforcement():
    p = _enforcing_policy(tier=bpol.TIER_ESTIMATION)
    v = bpol.evaluate(p)
    assert v["enforced"] is False
    assert v["budget_enforcement_acceptance"] == "BLOCKED"
    assert "BUDGET_ENFORCEMENT_TIER_NOT_HARD" in v["blocking_conditions"]


def test_budget_policy_requires_cost_cap():
    p = _enforcing_policy()
    p.max_cost_usd = None
    v = bpol.evaluate(p)
    assert v["enforced"] is False
    assert "BUDGET_MAX_COST_UNSET" in v["blocking_conditions"]


def test_budget_policy_unknown_price_refused():
    p = _enforcing_policy()
    p.price_known = False
    v = bpol.evaluate(p)
    assert v["enforced"] is False
    assert "MODEL_PRICE_UNKNOWN" in v["blocking_conditions"]


def test_budget_self_declared_tier_without_evidence_is_downgraded():
    # A claimed GATEWAY tier with no reachable gateway must not count as
    # enforcement (verified_tier downgrades to ESTIMATION_ONLY).
    p = _enforcing_policy(tier=bpol.TIER_GATEWAY)
    p.gateway_url = None
    v = bpol.evaluate(p)
    assert v["enforced"] is False
    assert v["tier"] in (None, bpol.TIER_ESTIMATION)
    assert v["claimed_tier"] == bpol.TIER_GATEWAY


@pytest.mark.parametrize("tier", [bpol.TIER_PROVIDER_SIDE, bpol.TIER_GATEWAY, bpol.TIER_REQUEST_LEVEL])
def test_budget_policy_hard_tiers_enforce(tier, monkeypatch):
    monkeypatch.setattr(bpol, "gateway_reachable", lambda url, timeout=2.0: True)
    v = bpol.evaluate(_enforcing_policy(tier=tier))
    assert v["enforced"] is True
    assert v["budget_enforcement_acceptance"] == "PASS"
    assert v["cost_hard_enforced"] is True


def test_budget_unverified_gateway_downgraded(monkeypatch):
    monkeypatch.setattr(bpol, "gateway_reachable", lambda url, timeout=2.0: False)
    p = _enforcing_policy(tier=bpol.TIER_GATEWAY)
    v = bpol.evaluate(p)
    assert v["enforced"] is False
    assert v["tier"] == bpol.TIER_ESTIMATION


def test_budget_controller_precheck_blocks_unenforced():
    ctl = bctl.BudgetController()
    p = _enforcing_policy(tier=bpol.TIER_ESTIMATION)
    with pytest.raises(bctl.BudgetBlocked):
        ctl.enforce(p)


def test_budget_reserve_record_finalize(tmp_path):
    store = bstore.BudgetStore(tmp_path / "budget.sqlite3")
    ctl = bctl.BudgetController(store=store)
    p = _enforcing_policy(cap=0.50)

    alloc = ctl.reserve("task-1", p)
    assert alloc["status"] == "RESERVED"
    assert alloc["max_cost_usd"] == 0.50

    ctl.activate(alloc["allocation_id"])
    updated = ctl.record_usage(
        alloc["allocation_id"],
        actual_cost_usd=0.10,
        actual_input_tokens=1000,
        actual_output_tokens=200,
        requests_used=1,
    )
    assert updated["actual_cost_usd"] == pytest.approx(0.10)
    assert updated["actual_input_tokens"] == 1000

    final = ctl.finalize(
        alloc["allocation_id"],
        actual_cost_usd=0.05,
        actual_input_tokens=500,
        actual_output_tokens=100,
        requests_used=0,
    )
    assert final["status"] == "COMPLETED"
    assert final["actual_cost_usd"] == pytest.approx(0.15)


def test_budget_exhaustion_marks_exhausted(tmp_path):
    store = bstore.BudgetStore(tmp_path / "budget.sqlite3")
    ctl = bctl.BudgetController(store=store)
    p = _enforcing_policy(cap=0.20)

    alloc = ctl.reserve("task-ex", p)
    ctl.activate(alloc["allocation_id"])
    final = ctl.finalize(
        alloc["allocation_id"],
        actual_cost_usd=0.50,  # over cap
        actual_input_tokens=0,
        actual_output_tokens=0,
        requests_used=1,
    )
    assert final["status"] == "EXHAUSTED"
    assert ctl.is_exhausted(final) is True


def test_budget_exhaustion_via_requests(tmp_path):
    store = bstore.BudgetStore(tmp_path / "budget.sqlite3")
    ctl = bctl.BudgetController(store=store)
    p = _enforcing_policy(cap=0.50)
    p.max_requests = 1

    alloc = ctl.reserve("task-req", p)
    ctl.activate(alloc["allocation_id"])
    alloc = ctl.record_usage(alloc["allocation_id"], requests_used=2)
    assert ctl.is_exhausted(alloc) is True


def test_budget_persistence_survives_reopen(tmp_path):
    path = tmp_path / "budget.sqlite3"
    ctl = bctl.BudgetController(store=bstore.BudgetStore(path))
    p = _enforcing_policy()
    alloc = ctl.reserve("task-persist", p)

    # Reopen with a fresh store/controller.
    ctl2 = bctl.BudgetController(store=bstore.BudgetStore(path))
    assert ctl2.store.get(alloc["allocation_id"]) is not None
    assert ctl2.store.get_for_task("task-persist")[0]["status"] == "RESERVED"


def test_budget_restore_releases_active(tmp_path):
    store = bstore.BudgetStore(tmp_path / "budget.sqlite3")
    ctl = bctl.BudgetController(store=store)
    p = _enforcing_policy()
    alloc = ctl.reserve("task-restore", p)
    ctl.activate(alloc["allocation_id"])
    n = ctl.restore()
    assert n == 1
    assert ctl.store.get(alloc["allocation_id"])["status"] == "RELEASED"


# ---------------------------------------------------------------------------
# Agent runtime + credential scope
# ---------------------------------------------------------------------------

def test_runtime_build_argv_never_binds_host_home_or_auth():
    rt = AgentRuntime(AgentRuntimeConfig(credential_ref=None))
    argv = rt.build_argv(rt.config.opencode_bin, "--version")
    if argv is None:
        pytest.skip("bwrap/opencode unavailable")
    home = os.path.expanduser("~")
    # The home *directory* must never be bound as a whole unit; only specific
    # files (e.g. the opencode binary) may be bound. Verify no
    # `--ro-bind <home> <home>` / `--bind <home> <home>` pairs, and no
    # auth.json / config-dir bind.
    pairs = list(zip(argv, argv[1:]))
    for host, sandbox in pairs:
        assert not (host == home and sandbox == home), "home dir bound wholesale"
        assert "auth.json" not in host
        assert "~/.config/opencode" not in host
        assert "~/.local/share/opencode" not in host


def test_runtime_build_argv_scoped_credential_mounts_to_sandbox(tmp_path):
    cred = tmp_path / "scoped-auth.json"
    cred.write_text("{}")
    rt = AgentRuntime(AgentRuntimeConfig(credential_ref=str(cred), work_dir=str(tmp_path / "work")))
    argv = rt.build_argv(rt.config.opencode_bin, "--version")
    if argv is None:
        pytest.skip("bwrap/opencode unavailable")
    joined = " ".join(argv)
    # Credential mounted to a sandbox-local path, NOT the host auth.json.
    assert ".local/share/opencode/auth.json" in joined
    assert str(cred) in joined
    assert os.path.expanduser("~/.local/share/opencode/auth.json") not in joined


def test_credential_scope_denies_host_auth_ref(tmp_path):
    cfg = AgentRuntimeConfig(credential_ref=os.path.expanduser("~/.local/share/opencode/auth.json"))
    acc = evaluate_runtime(cfg)
    assert acc.host_auth_bound is True
    assert acc.accepted() is False
    assert "HOST_AUTH_JSON_DIRECT_MOUNT" in acc.blocking_conditions()


def test_credential_scope_accepts_scoped_ref(tmp_path):
    cred = tmp_path / "scoped.json"
    cred.write_text("{}")
    cfg = AgentRuntimeConfig(credential_ref=str(cred))
    acc = evaluate_runtime(cfg)
    assert acc.credential_ref_configured is True
    assert acc.host_auth_bound is False
    assert acc.accepted() is True


# ---------------------------------------------------------------------------
# Real-agent gate
# ---------------------------------------------------------------------------

def test_real_agent_gate_blocked_without_budget_cap():
    gate = evaluate_real_agent_gate(allow_flag=True)
    assert gate["REAL_AGENT_GATE"] == "BLOCKED"
    assert "BUDGET_ENFORCEMENT_ACCEPTANCE" in gate["BLOCKING_CONDITIONS"]


def test_real_agent_gate_requires_operator():
    gate = evaluate_real_agent_gate(allow_flag=False)
    assert gate["REAL_AGENT_GATE"] == "BLOCKED"
    assert "OPERATOR_AUTHORIZATION" in gate["BLOCKING_CONDITIONS"]


def test_real_agent_gate_task_allowlist():
    gate = evaluate_real_agent_gate(allow_flag=True, task_type="NOT_A_REAL_TASK")
    assert "TASK_ALLOWLIST" in gate["BLOCKING_CONDITIONS"]


def test_real_agent_gate_not_env_alone(monkeypatch):
    # Even with the legacy env flag on, budget + operator still block.
    monkeypatch.setenv("DC_ALLOW_OPENCODE_EXECUTION", "true")
    gate = evaluate_real_agent_gate()
    assert gate["REAL_AGENT_GATE"] == "BLOCKED"
    assert "BUDGET_ENFORCEMENT_ACCEPTANCE" in gate["BLOCKING_CONDITIONS"]


# ---------------------------------------------------------------------------
# Executor audit integration
# ---------------------------------------------------------------------------

def test_executor_audit_includes_real_agent_gate():
    from backend.development_command.executor import get_task_controller

    audit = get_task_controller().audit()
    assert "REAL_AGENT_GATE" in audit
    assert audit["REAL_AGENT_GATE"]["REAL_AGENT_GATE"] in ("ENABLED", "BLOCKED")


# ---------------------------------------------------------------------------
# Knowledge Hub handoff (DC-08 events)
# ---------------------------------------------------------------------------

def test_dc08_handoff_events(tmp_path):
    from backend.development_command import task_types as tt
    from backend.development_command.executor import TaskController
    from backend.development_command.handoff_outbox import HandoffOutbox
    from backend.development_command.task_store import TaskStore

    outbox = HandoffOutbox(tmp_path / "outbox.sqlite3")
    ctl = TaskController(
        store=TaskStore(tmp_path / "tasks.sqlite3"),
        outbox=outbox,
    )

    task = {
        "task_id": "audit-dc08",
        "commit_hash": None,
        "status": tt.STATUS_BLOCKED,
        "acceptance_status": "BLOCKED",
        "error_detail": "REAL_AGENT_GATE=BLOCKED: BUDGET_ENFORCEMENT_ACCEPTANCE",
        "result": None,
    }
    spec = tt.spec_for("SOURCE_CONTRACT_AUDIT")
    ctl._emit_dc08_handoff(outbox, task, spec)

    events = outbox.list_events()
    types = {e["event_type"] for e in events}
    assert "REAL_AGENT_AUDIT_BLOCKED" in types
    # Runtime status is reported as READY or BLOCKED depending on host.
    assert ("AGENT_RUNTIME_READY" in types) or ("AGENT_RUNTIME_BLOCKED" in types)
    # No secret material is recorded: summaries contain no auth artifacts.
    for e in events:
        assert "sk-" not in (e.get("summary") or "")
        assert "auth.json" not in (e.get("summary") or "")
