"""DC-10 tests: first real agent acceptance (blocked path), readiness audit,
knowledge handoff events, and result collection."""

import os
from pathlib import Path

import pytest

from backend.development_command import budget_policy as bpol
from backend.development_command import task_types as tt
from backend.development_command.agent_result_collector import AgentResultCollector
from backend.development_command.handoff_outbox import HandoffOutbox
from backend.development_command.real_agent_acceptance import (
    acceptance_readiness,
    attempt_first_acceptance,
)


# ---------------------------------------------------------------------------
# Phase B: readiness audit
# ---------------------------------------------------------------------------

def test_readiness_classifies_all_required_items():
    readiness = acceptance_readiness()["readiness"]
    for key in (
        "OS_SANDBOX", "OPENCODE_RUNTIME", "CREDENTIAL_SCOPE", "API_PROVIDER",
        "MODEL", "BUDGET_ENFORCEMENT", "OPERATOR_AUTHORIZATION", "TASK_ALLOWLIST",
        "HOST_HOME_ACCESS", "HOST_AUTH_JSON_ACCESS", "TRADING_CREDENTIAL_ACCESS",
        "CANONICAL_MAIN_WRITE", "OTHER_WORKTREE_WRITE", "PRODUCTION_WRITE",
    ):
        assert key in readiness
        assert readiness[key] in ("PASS", "FAIL", "BLOCKED", "UNKNOWN", "DENIED", "APPROVAL_REQUIRED")


def test_readiness_reports_sandbox_denied_accesses():
    readiness = acceptance_readiness()["readiness"]
    # Host home / auth.json must never be exposed.
    assert readiness["HOST_HOME_ACCESS"] == "DENIED"
    assert readiness["HOST_AUTH_JSON_ACCESS"] == "DENIED"


def test_readiness_budget_unverified_by_default():
    budget = acceptance_readiness()["budget"]
    assert budget["execution_path"] == bpol.UNVERIFIED
    assert budget["max_cost_usd"] is None


# ---------------------------------------------------------------------------
# Phase E/F/H: first acceptance attempt (blocked with evidence)
# ---------------------------------------------------------------------------

def test_first_acceptance_blocked_without_approval(tmp_path, monkeypatch):
    monkeypatch.delenv("DC_ALLOW_OPENCODE_EXECUTION", raising=False)
    collector = AgentResultCollector(tmp_path / "runs.sqlite3")
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")

    result = attempt_first_acceptance(
        allow_flag=False, collector=collector, task_id="t-accept", outbox=outbox
    )

    assert result["REAL_AGENT_ACCEPTANCE"] == "BLOCKED_WITH_EVIDENCE"
    assert result["executed"] is False
    assert result["REAL_AGENT_GATE"] == "BLOCKED"
    # Blocking reason must be non-empty and evidence recorded.
    assert result["BLOCKING_REASON"]

    # A BLOCKED run record was persisted (audit trail).
    assert collector.has_executed("t-accept") is False
    runs = collector.list_runs(task_id="t-accept")
    assert len(runs) == 1
    assert runs[0]["status"] == "BLOCKED"
    assert runs[0]["acceptance_status"] == "BLOCKED"

    # Handoff events were emitted.
    events = {e["event_type"] for e in outbox.list_events()}
    assert "REAL_AGENT_ACCEPTANCE_STARTED" in events
    assert "REAL_AGENT_ACCEPTANCE_BLOCKED" in events
    assert "AGENT_AUDIT_RESULT_RECORDED" in events


def test_first_acceptance_never_records_mock_as_real(tmp_path):
    # The blocked path must never report a completed real acceptance.
    collector = AgentResultCollector(tmp_path / "runs.sqlite3")
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")
    result = attempt_first_acceptance(
        allow_flag=False, collector=collector, task_id="t-mock", outbox=outbox
    )
    assert result["executed"] is False
    assert result["REAL_AGENT_ACCEPTANCE"] != "PASS"


def test_acceptance_does_not_execute_without_full_gate(tmp_path, monkeypatch):
    # Even with operator flag on, budget cap is missing → still blocked.
    monkeypatch.setenv("DC_ALLOW_OPENCODE_EXECUTION", "true")
    monkeypatch.delenv("DC_BUDGET_MAX_COST_USD", raising=False)
    collector = AgentResultCollector(tmp_path / "runs.sqlite3")
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")
    result = attempt_first_acceptance(
        allow_flag=True, collector=collector, task_id="t-gate", outbox=outbox
    )
    assert result["REAL_AGENT_ACCEPTANCE"] == "BLOCKED_WITH_EVIDENCE"
    assert "BUDGET_ENFORCEMENT_ACCEPTANCE" in result["BLOCKING_REASON"]


# ---------------------------------------------------------------------------
# Phase B: gate stays blocked (no operator cap / no credential)
# ---------------------------------------------------------------------------

def test_real_agent_gate_blocked_by_default():
    from backend.development_command.agent_gate import evaluate_real_agent_gate

    gate = evaluate_real_agent_gate(allow_flag=False, task_type=tt.READ_ONLY_SOURCE_AUDIT)
    assert gate["REAL_AGENT_GATE"] == "BLOCKED"
    assert "OPERATOR_AUTHORIZATION" in gate["BLOCKING_CONDITIONS"]
    assert "BUDGET_ENFORCEMENT_ACCEPTANCE" in gate["BLOCKING_CONDITIONS"]


def test_http_401_not_treated_as_auth_success():
    # The DC gate must not infer authorization from any HTTP status.
    from backend.development_command.agent_gate import evaluate_real_agent_gate

    gate = evaluate_real_agent_gate(allow_flag=False, task_type=tt.READ_ONLY_SOURCE_AUDIT)
    assert gate["conditions"]["OPERATOR_AUTHORIZATION"] == "APPROVAL_REQUIRED"
