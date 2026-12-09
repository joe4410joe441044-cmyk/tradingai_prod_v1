"""DC-09 tests: real agent adapter, execution contract, result collector,
workstream coordination, cross-workstream guard, and knowledge handoff."""

import os
import subprocess
from pathlib import Path

import pytest

from backend.development_command import budget_policy as bpol
from backend.development_command import task_types as tt
from backend.development_command.agent_execution_contract import (
    AgentExecutionContract,
    build_contract,
    assert_no_cross_workstream_mutation,
    contract_from_development_task,
    worktree_owner,
)
from backend.development_command.agent_result_collector import (
    AgentResultCollector,
)
from backend.development_command.real_agent_adapter import (
    MockRealAgentAdapter,
    RealAgentAdapter,
    RealAgentBlocked,
)
from backend.development_command.workstream_registry import (
    build_coordination_snapshot,
    cc_ff02_coordination,
    workstream_role,
)


# ---------------------------------------------------------------------------
# Phase E: execution contract + cross-workstream guard
# ---------------------------------------------------------------------------

def test_contract_builds_all_required_fields():
    c = build_contract(
        task_id="t1",
        workstream_id="DC",
        goal="audit",
        target_worktree="/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
        base_commit="abc123",
        allowed_files=["backend/x.py"],
        denied_files=["backend/main.py"],
        acceptance_criteria=["tests pass"],
        max_execution_seconds=600,
        max_repair_attempts=2,
    )
    d = c.to_dict()
    for field in (
        "TASK_ID", "WORKSTREAM_ID", "FINAL_GOAL", "TARGET_WORKTREE",
        "TARGET_BRANCH", "BASE_COMMIT", "ALLOWED_FILES", "DENIED_FILES",
        "IMPLEMENTATION_SCOPE", "TEST_COMMANDS", "ACCEPTANCE_CRITERIA",
        "SAFETY_BOUNDARY", "COMPLETION_CONTRACT", "MAX_EXECUTION_SECONDS",
        "MAX_REPAIR_ATTEMPTS",
    ):
        assert field in d
    assert d["TASK_ID"] == "t1"
    assert d["WORKSTREAM_ID"] == "DC"


def test_cross_workstream_mutation_rejected():
    # A CC task targeting the FF02 worktree is forbidden.
    with pytest.raises(ValueError) as exc:
        build_contract(
            task_id="t-cc",
            workstream_id="CC",
            goal="edit ff",
            target_worktree="/home/joe4410joe/tradingai_prod_v1.worktrees/work-ff-02-provider-aware-hyro-market-selection",
        )
    assert "CROSS_WORKSTREAM_MUTATION" in str(exc.value)


def test_worktree_owner_resolves():
    assert worktree_owner("/home/joe4410joe/tradingai_prod_v1.worktrees/development-command") == "DC"
    assert worktree_owner("/home/joe4410joe/tradingai_prod_v1") == "I"
    assert worktree_owner("/nonexistent") is None


def test_contract_from_development_task():
    rec = {
        "task_id": "t-dev",
        "workstream_id": "DC",
        "goal": "do things",
        "target_worktree": "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
        "base_commit": None,
        "scope_json": ["src/a.py"],
        "denied_paths_json": ["backend/main.py"],
        "acceptance_criteria_json": ["x"],
    }
    c = contract_from_development_task(rec)
    assert c.TASK_ID == "t-dev"
    assert c.ALLOWED_FILES == ["src/a.py"]


def test_read_only_source_audit_task_type_exists():
    assert tt.READ_ONLY_SOURCE_AUDIT in tt.ALLOWED_TASK_TYPES
    spec = tt.spec_for(tt.READ_ONLY_SOURCE_AUDIT)
    assert spec.mode == tt.MODE_OPENCODE_AGENT


# ---------------------------------------------------------------------------
# Phase B: real agent adapter (mock E2E + dedup + gate)
# ---------------------------------------------------------------------------

def _contract(task_id="t-run", workstream="DC", target=None):
    return build_contract(
        task_id=task_id,
        workstream_id=workstream,
        goal="mock audit",
        target_worktree=target or "/home/joe4410joe/tradingai_prod_v1.worktrees/development-command",
        base_commit=None,
    )


def test_mock_adapter_e2e_execution():
    adapter = MockRealAgentAdapter(exit_code=0, stdout="ok\n")
    c = _contract()
    run = adapter.execute(c)
    assert run.succeeded is True
    assert run.task_id == "t-run"
    assert len(adapter.calls) == 1


def test_real_adapter_dedup_prevents_double_execution():
    adapter = RealAgentAdapter(allow_agent_execution=True)
    c = _contract()
    adapter._assert_not_duplicate(c.TASK_ID)
    with pytest.raises(RealAgentBlocked):
        adapter._assert_not_duplicate(c.TASK_ID)


def test_real_adapter_cross_workstream_blocked():
    adapter = RealAgentAdapter(allow_agent_execution=True)
    # Build a raw contract (bypassing build_contract's own guard) so the adapter
    # must independently reject the cross-workstream target.
    c = AgentExecutionContract(
        TASK_ID="t-cc", WORKSTREAM_ID="CC", FINAL_GOAL="edit ff",
        TARGET_WORKTREE="/home/joe4410joe/tradingai_prod_v1.worktrees/work-ff-02-provider-aware-hyro-market-selection",
        TARGET_BRANCH="", BASE_COMMIT="UNKNOWN",
        ALLOWED_FILES=[], DENIED_FILES=[], IMPLEMENTATION_SCOPE=[],
        TEST_COMMANDS=[], ACCEPTANCE_CRITERIA=[],
        SAFETY_BOUNDARY="s", COMPLETION_CONTRACT="c",
    )
    with pytest.raises(RealAgentBlocked):
        adapter._validate_contract(c)


def test_real_adapter_missing_worktree_blocked():
    adapter = RealAgentAdapter(allow_agent_execution=True)
    c = _contract(target="/nonexistent/worktree")
    with pytest.raises(RealAgentBlocked):
        adapter._validate_contract(c)


def test_real_adapter_blocked_without_operator_approval():
    adapter = RealAgentAdapter(allow_agent_execution=False)
    c = _contract()
    with pytest.raises(RealAgentBlocked):
        adapter.execute(c)


def test_real_adapter_gate_reports_blocked():
    adapter = RealAgentAdapter(allow_agent_execution=True)
    gate = adapter.gate(_contract())
    assert gate["REAL_AGENT_GATE"] == "BLOCKED"
    assert "BUDGET_ENFORCEMENT_ACCEPTANCE" in gate["BLOCKING_CONDITIONS"]


# ---------------------------------------------------------------------------
# Phase B: result collector (persistence + dedup ledger)
# ---------------------------------------------------------------------------

def test_result_collector_records_and_dedups(tmp_path):
    collector = AgentResultCollector(tmp_path / "runs.sqlite3")
    run = collector.record(
        task_id="t-x",
        workstream_id="DC",
        execution_mode=tt.MODE_OPENCODE_AGENT,
        agent_provider="deepseek",
        model="deepseek/deepseek-flash",
        exit_code=0,
        token_usage={"tokens_input": 10, "tokens_output": 5},
        cost_estimate=0.01,
        acceptance_status="PASS",
    )
    assert run["task_id"] == "t-x"
    assert run["token_usage"]["tokens_input"] == 10
    assert collector.has_executed("t-x") is True
    assert collector.has_executed("t-other") is False
    assert len(collector.list_runs()) == 1


def test_result_collector_blocked_record(tmp_path):
    collector = AgentResultCollector(tmp_path / "runs.sqlite3")
    run = collector.record(
        task_id="t-blk",
        status="BLOCKED",
        blocker_status="BUDGET_ENFORCEMENT_ACCEPTANCE",
    )
    assert run["status"] == "BLOCKED"
    assert collector.has_executed("t-blk") is False  # BLOCKED is not EXECUTED


# ---------------------------------------------------------------------------
# Phase I: workstream coordination
# ---------------------------------------------------------------------------

def test_workstream_roles():
    assert workstream_role("CC") == "PROVIDER_AUTHORITY"
    assert workstream_role("FF02") == "MARKET_SELECTION_AND_ACCOUNT_UI"
    assert workstream_role("DD") == "PROP_RULE_AUTHORITY"
    assert workstream_role("DDA") == "MONEY_MANAGEMENT_AND_CAPITAL_AUTHORITY"
    assert workstream_role("I") == "AI_ADVISOR_KNOWLEDGE"


def test_cc_ff02_handoffs_received_and_integration_pending():
    snapshot = build_coordination_snapshot()
    handoffs = {e["source_workstream"]: e for e in snapshot["cc_ff02_handoffs"]}
    # All 4 handoffs (A-D) accepted; FF02 integration pending evidence.
    accepted = [e for e in snapshot["cc_ff02_handoffs"] if e["state"] == "HANDOFF_ACCEPTED"]
    assert len(accepted) == 4
    assert snapshot["ff02_integration_completion"] == "PENDING_EVIDENCE"
    assert snapshot["cross_workstream_mutation_policy"] == "DENIED_WITHOUT_HANDOFF"


# ---------------------------------------------------------------------------
# Phase D: execution-path classification (no hard limit -> UNVERIFIED)
# ---------------------------------------------------------------------------

def test_execution_path_classification_unverified_by_default():
    policy = bpol.policy_from_env()
    assert bpol.classify_execution_path(policy) == bpol.UNVERIFIED


def test_execution_path_classification_monitoring_only():
    p = bpol.BudgetPolicy(
        provider="deepseek",
        model="deepseek/deepseek-flash",
        max_cost_usd=0.50,
        enforcement_tier=None,
        price_known=True,
    )
    assert bpol.classify_execution_path(p) == bpol.MONITORING_ONLY


def test_execution_path_classification_estimation_only():
    p = bpol.BudgetPolicy(
        provider="deepseek",
        model="deepseek/deepseek-flash",
        max_cost_usd=None,
        enforcement_tier=bpol.TIER_ESTIMATION,
        price_known=True,
    )
    assert bpol.classify_execution_path(p) == bpol.ESTIMATION_ONLY


def test_execution_path_hard_limit_verified(monkeypatch):
    monkeypatch.setattr(bpol, "gateway_reachable", lambda url, timeout=2.0: True)
    p = bpol.BudgetPolicy(
        provider="deepseek",
        model="deepseek/deepseek-flash",
        max_cost_usd=0.50,
        enforcement_tier=bpol.TIER_GATEWAY,
        gateway_url="http://127.0.0.1:9/budget",
        price_known=True,
    )
    assert bpol.classify_execution_path(p) == bpol.HARD_LIMIT_VERIFIED


# ---------------------------------------------------------------------------
# Phase J: knowledge handoff events
# ---------------------------------------------------------------------------

def test_agent_handoff_events_emitted(tmp_path):
    from backend.development_command import development_state as ds
    from backend.development_command.development_orchestrator import (
        DevelopmentOrchestrator,
        DevelopmentTaskStore,
        MockDevelopmentAgent,
        OrchestratorConfig,
    )
    from backend.development_command.handoff_outbox import HandoffOutbox

    def _make_repo(path):
        path.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q"], cwd=path, check=True)
        subprocess.run(["git", "config", "user.email", "t@t"], cwd=path, check=True)
        subprocess.run(["git", "config", "user.name", "t"], cwd=path, check=True)
        (path / "src").mkdir()
        (path / "src" / "x.py").write_text("VALUE = 0\n")
        subprocess.run(["git", "add", "-A"], cwd=path, check=True)
        subprocess.run(["git", "commit", "-qm", "base"], cwd=path, check=True)
        return str(path)

    class _Pass:
        def run(self, name, repo):
            from backend.development_command.development_test_runner import TestResult
            return TestResult(name, 0, 1, {"pass_count": 1, "fail_count": 0}, "ok", False)

    repo = _make_repo(tmp_path / "r")
    orch = DevelopmentOrchestrator(
        store=DevelopmentTaskStore(tmp_path / "d.sqlite3"),
        agent=MockDevelopmentAgent(default_content="VALUE = 1\n"),
        test_runner=_Pass(),
        config=OrchestratorConfig(max_repair_attempts=2),
        outbox=HandoffOutbox(tmp_path / "h.sqlite3"),
    )
    rec = orch.create(goal="g", scope=["src/x.py"], acceptance_criteria=["VALUE==1"], target_worktree=repo)
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    orch.run(tid)
    orch.commit(tid, operator_authorized=True)

    events = [e["event_type"] for e in orch._outbox_impl().list_events()]
    assert "AGENT_TASK_CREATED" in events
    assert "AGENT_TASK_STARTED" in events
    assert "AGENT_TASK_COMPLETED" in events
    assert "AGENT_ACCEPTANCE_COMPLETED" in events


def test_agent_blocked_handoff_event(tmp_path):
    from backend.development_command import development_state as ds
    from backend.development_command.development_orchestrator import (
        DevelopmentOrchestrator,
        DevelopmentTaskStore,
        MockDevelopmentAgent,
        OrchestratorConfig,
    )
    from backend.development_command.handoff_outbox import HandoffOutbox

    repo = tmp_path / "r"
    repo.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

    orch = DevelopmentOrchestrator(
        store=DevelopmentTaskStore(tmp_path / "d.sqlite3"),
        agent=MockDevelopmentAgent(),
        test_runner=None,
        config=OrchestratorConfig(max_repair_attempts=2),
        outbox=HandoffOutbox(tmp_path / "h.sqlite3"),
    )
    rec = orch.create(
        goal="real", scope=["src/x.py"], acceptance_criteria=["x"],
        target_worktree=str(repo), execution_mode=ds.DEV_MODE_OPENCODE_AGENT,
    )
    tid = rec["task_id"]
    orch.validate(tid); orch.plan(tid); orch.mark_ready(tid)
    # mark_ready routes real-agent to APPROVAL_REQUIRED (no run).
    events = [e["event_type"] for e in orch._outbox_impl().list_events()]
    assert "AGENT_TASK_CREATED" in events
    assert "DEVELOPMENT_APPROVAL_REQUIRED" in events
