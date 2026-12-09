"""DC-11 tests: operator approval contract, task-scoped gate, budget policy
connection, and workstream-I knowledge-manifest notification."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from backend.development_command import task_types as tt
from backend.development_command.agent_gate import (
    evaluate_real_agent_gate_for_task,
)
from backend.development_command.operator_approval import (
    APPROVAL_CONSUMED,
    APPROVAL_EXPIRED,
    APPROVAL_GRANTED,
    APPROVAL_REJECTED,
    APPROVAL_REQUESTED,
    OperatorApprovalStore,
    approval_status_dict,
    budget_policy_from_approval,
    effective_status,
    is_granted,
)
from backend.development_command.workstream_notifications import (
    WORK_I_MANIFEST_EVENT_TYPE,
    WORK_I_MANIFEST_HANDOFF_ID,
    notify_work_i_manifest_failure,
)
from backend.development_command.handoff_outbox import HandoffOutbox


def _store(tmp_path: Path) -> OperatorApprovalStore:
    return OperatorApprovalStore(tmp_path / "approvals.sqlite3")


def _verified_budget() -> dict:
    return {
        "provider": "deepseek",
        "model": "deepseek/deepseek-flash",
        "max_cost_usd": 5.0,
        "enforcement_tier": "PROVIDER_SIDE_HARD_LIMIT",
        "provider_side_hard_limit_verified": True,
        "price_known": True,
    }


# ---------------------------------------------------------------------------
# Phase B: approval lifecycle + task scoping
# ---------------------------------------------------------------------------

def test_approval_request_grant_consume_lifecycle(tmp_path):
    s = _store(tmp_path)
    r = s.request("t1", task_type="READ_ONLY_SOURCE_AUDIT", requested_by="op")
    assert effective_status(r) == APPROVAL_REQUESTED

    r = s.grant(
        "t1",
        approved_by="op",
        approved_provider="deepseek",
        approved_model="deepseek/deepseek-flash",
        task_type="READ_ONLY_SOURCE_AUDIT",
        budget_policy=_verified_budget(),
    )
    assert effective_status(r) == APPROVAL_GRANTED
    assert is_granted(r) is True
    assert r["approved_by"] == "op"

    consumed = s.consume("t1")
    assert effective_status(consumed) == APPROVAL_CONSUMED
    assert is_granted(consumed) is False
    # One-time: a second consume yields None.
    assert s.consume("t1") is None


def test_approval_is_task_scoped_no_reuse(tmp_path):
    s = _store(tmp_path)
    s.request("t-a", task_type="READ_ONLY_SOURCE_AUDIT")
    s.grant(
        "t-a",
        approved_by="op",
        approved_provider="deepseek",
        approved_model="deepseek/deepseek-flash",
        task_type="READ_ONLY_SOURCE_AUDIT",
        budget_policy=_verified_budget(),
    )
    # A different task has no approval.
    assert s.get("t-b") is None
    assert is_granted(s.get("t-b")) is False


def test_approval_reject(tmp_path):
    s = _store(tmp_path)
    s.request("t1", task_type="READ_ONLY_SOURCE_AUDIT")
    r = s.reject("t1", rejected_by="op", reason="not needed")
    assert effective_status(r) == APPROVAL_REJECTED
    assert r["rejection_reason"] == "not needed"
    # Rejected cannot be granted.
    with pytest.raises(ValueError):
        s.grant(
            "t1", approved_by="op", approved_provider="deepseek",
            approved_model="deepseek/deepseek-flash", task_type="READ_ONLY_SOURCE_AUDIT",
        )


def test_approval_expiry_is_bounded(tmp_path):
    s = _store(tmp_path)
    s.request("t1", task_type="READ_ONLY_SOURCE_AUDIT")
    # Over 24h into the future → rejected.
    far = (datetime.now(timezone.utc) + timedelta(hours=48)).isoformat()
    with pytest.raises(ValueError):
        s.grant(
            "t1", approved_by="op", approved_provider="deepseek",
            approved_model="deepseek/deepseek-flash", task_type="READ_ONLY_SOURCE_AUDIT",
            budget_policy=_verified_budget(), expires_at=far,
        )


def test_approval_expires_after_window(tmp_path):
    s = _store(tmp_path)
    s.request("t1", task_type="READ_ONLY_SOURCE_AUDIT")
    r = s.grant(
        "t1", approved_by="op", approved_provider="deepseek",
        approved_model="deepseek/deepseek-flash", task_type="READ_ONLY_SOURCE_AUDIT",
        budget_policy=_verified_budget(),
    )
    # Simulate an already-expired grant.
    r["expires_at"] = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    assert effective_status(r) == APPROVAL_EXPIRED
    assert is_granted(r) is False


def test_budget_policy_from_approval_never_fabricates_cap(tmp_path):
    s = _store(tmp_path)
    s.request("t1", task_type="READ_ONLY_SOURCE_AUDIT")
    r = s.grant(
        "t1", approved_by="op", approved_provider="deepseek",
        approved_model="deepseek/deepseek-flash", task_type="READ_ONLY_SOURCE_AUDIT",
        budget_policy={},  # no cap
    )
    bp = budget_policy_from_approval(r)
    assert bp.max_cost_usd is None


def test_approval_status_dict_no_secrets(tmp_path):
    s = _store(tmp_path)
    s.request("t1", task_type="READ_ONLY_SOURCE_AUDIT")
    d = approval_status_dict(s.get("t1"))
    # Budget policy fields only; no credential keys ever present.
    assert "OPERATOR_APPROVAL_STATUS" in d
    assert not any("secret" in k.lower() or "credential" in k.lower() for k in d)


# ---------------------------------------------------------------------------
# Phase E: task-scoped gate activation
# ---------------------------------------------------------------------------

def test_gate_blocked_without_approval(tmp_path):
    g = evaluate_real_agent_gate_for_task(
        task_id="t-none", task_type=tt.READ_ONLY_SOURCE_AUDIT, approval_store=_store(tmp_path)
    )
    assert g["REAL_AGENT_GATE"] == "BLOCKED"
    assert g["conditions"]["OPERATOR_AUTHORIZATION"] == "APPROVAL_REQUIRED"


def test_gate_enabled_with_granted_verified_budget(tmp_path):
    s = _store(tmp_path)
    s.request("t-ok", task_type="READ_ONLY_SOURCE_AUDIT")
    s.grant(
        "t-ok", approved_by="op", approved_provider="deepseek",
        approved_model="deepseek/deepseek-flash", task_type="READ_ONLY_SOURCE_AUDIT",
        budget_policy=_verified_budget(),
    )
    g = evaluate_real_agent_gate_for_task(
        task_id="t-ok", task_type=tt.READ_ONLY_SOURCE_AUDIT, approval_store=s
    )
    assert g["REAL_AGENT_GATE"] == "ENABLED"
    assert g["conditions"]["OPERATOR_AUTHORIZATION"] == "PASS"
    assert g["conditions"]["BUDGET_ENFORCEMENT_ACCEPTANCE"] == "PASS"


def test_gate_budget_blocked_with_unverified_tier(tmp_path):
    s = _store(tmp_path)
    s.request("t-soft", task_type="READ_ONLY_SOURCE_AUDIT")
    s.grant(
        "t-soft", approved_by="op", approved_provider="deepseek",
        approved_model="deepseek/deepseek-flash", task_type="READ_ONLY_SOURCE_AUDIT",
        budget_policy={
            "provider": "deepseek", "model": "deepseek/deepseek-flash",
            "max_cost_usd": 5.0, "enforcement_tier": "PROVIDER_SIDE_HARD_LIMIT",
            "provider_side_hard_limit_verified": False, "price_known": True,
        },
    )
    g = evaluate_real_agent_gate_for_task(
        task_id="t-soft", task_type=tt.READ_ONLY_SOURCE_AUDIT, approval_store=s
    )
    # Operator PASS but budget BLOCKED (approval alone never bypasses budget).
    assert g["conditions"]["OPERATOR_AUTHORIZATION"] == "PASS"
    assert g["conditions"]["BUDGET_ENFORCEMENT_ACCEPTANCE"] == "BLOCKED"
    assert g["REAL_AGENT_GATE"] == "BLOCKED"


def test_env_flag_alone_does_not_open_task_gate(tmp_path, monkeypatch):
    monkeypatch.setenv("DC_ALLOW_OPENCODE_EXECUTION", "true")
    g = evaluate_real_agent_gate_for_task(
        task_id="t-none", task_type=tt.READ_ONLY_SOURCE_AUDIT, approval_store=_store(tmp_path)
    )
    assert g["conditions"]["OPERATOR_AUTHORIZATION"] == "APPROVAL_REQUIRED"
    assert g["REAL_AGENT_GATE"] == "BLOCKED"


# ---------------------------------------------------------------------------
# Phase H: workstream-I notification
# ---------------------------------------------------------------------------

def test_work_i_notification_emitted_via_outbox(tmp_path):
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")
    ev = notify_work_i_manifest_failure(outbox=outbox)
    assert ev["event_type"] == WORK_I_MANIFEST_EVENT_TYPE
    assert ev["task_id"] == WORK_I_MANIFEST_HANDOFF_ID
    assert ev["workstream"] == "DC"

    events = outbox.list_events()
    assert any(e["event_type"] == WORK_I_MANIFEST_EVENT_TYPE for e in events)


def test_work_i_notification_is_idempotent(tmp_path):
    outbox = HandoffOutbox(tmp_path / "handoff.sqlite3")
    ev1 = notify_work_i_manifest_failure(outbox=outbox)
    ev2 = notify_work_i_manifest_failure(outbox=outbox)
    assert ev1["event_id"] == ev2["event_id"]
    assert len([e for e in outbox.list_events() if e["event_type"] == WORK_I_MANIFEST_EVENT_TYPE]) == 1
