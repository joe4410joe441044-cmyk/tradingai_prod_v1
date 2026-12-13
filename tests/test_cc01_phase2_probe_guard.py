"""Invariants for the Phase 2 external READ-ONLY probe (CC① §7).

No network, no credential: a fake inner transport stands in for the MCP one, so
these tests pin the *budget and allowlist* the real probe cannot exceed.
"""

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def load_probe():
    spec = importlib.util.spec_from_file_location(
        "cc_hyro_phase2_readonly_probe",
        ROOT / "scripts" / "cc_hyro_phase2_readonly_probe.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PROBE = load_probe()


class FakeInner:
    def __init__(self):
        self.calls = []

    def initialize_and_list_tools(self):
        return None

    def call_tool_object(self, name, arguments):
        self.calls.append(name)
        return ({"ok": True}, "OBJECT")


def test_budget_and_allowlist_are_pinned():
    assert PROBE.MAX_TOOL_CALLS == 4
    assert PROBE.FORBIDDEN_TOOLS.isdisjoint(PROBE.ALLOWED_TOOLS)
    assert PROBE.BASE_TOOLS == (
        "get_challenge", "get_stage_metrics", "get_wallet_balance",
    )
    PROBE._preflight()


def test_no_mutation_tool_is_ever_reachable():
    transport = PROBE._BudgetedTransport(FakeInner())
    for name in PROBE.FORBIDDEN_TOOLS:
        with pytest.raises(PROBE.ProbeError) as excinfo:
            transport.call(name, {})
        assert str(excinfo.value) == "HYRO_PHASE2_TOOL_NOT_ALLOWED"
    assert transport.calls == []


def test_fifth_call_and_duplicate_call_are_refused():
    transport = PROBE._BudgetedTransport(FakeInner())
    for name in ("get_challenge", "get_stage_metrics", "get_wallet_balance"):
        transport.call(name, {})
    with pytest.raises(PROBE.ProbeError):
        transport.call("get_challenge", {})  # duplicate never re-sends
    transport.call("list_positions", {})
    with pytest.raises(PROBE.ProbeError) as excinfo:
        transport.call("list_open_orders", {})
    assert str(excinfo.value) == "HYRO_PHASE2_CALL_BUDGET_EXHAUSTED"
    assert len(transport.calls) == 4


def test_stage_id_is_read_from_current_stage_only():
    assert PROBE._stage_id({"currentStage": {"publicId": "stg_1"}}) == "stg_1"
    assert PROBE._stage_id({"stagePublicId": "stg_2"}) == "stg_2"
    assert PROBE._stage_id({"currentStage": {"publicId": "  "}}) is None
    assert PROBE._stage_id({}) is None
