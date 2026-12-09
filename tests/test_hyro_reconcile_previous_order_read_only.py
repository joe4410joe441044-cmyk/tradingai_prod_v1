from datetime import timedelta
from types import SimpleNamespace

import pytest

from scripts import cc_hyro_reconcile_previous_order_read_only as script


try:
    NOW = script.load_previous_attempt()["recordedAt"] + timedelta(minutes=30)
except Exception as exc:  # runtime journal evidence is not committed
    pytest.skip(f"HYRO previous-attempt journal fixture unavailable: {exc}", allow_module_level=True)


class _Guard:
    """Minimal stand-in for the transport allowlist boundary."""

    def __init__(self, tools, payloads):
        self._tools = tools
        self._payloads = payloads
        self.calls = []

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=[
            SimpleNamespace(name=name, description=description)
            for name, description in self._tools
        ])

    def call_tool_object(self, name, arguments):
        if name not in script.READ_TOOLS:
            raise PermissionError("MCP_TOOL_NOT_IN_READ_ALLOWLIST")
        self.calls.append(name)
        return self._payloads.get(name, {}), "CONTENT_TEXT_JSON_OBJECT"


def _tools(*, include_history=True):
    tools = [
        ("get_challenge", "Read the challenge."),
        ("list_positions", "List positions."),
        (
            "list_open_orders",
            "List all resting and untriggered orders with nextPageCursor.",
        ),
        ("preview_order", "Preview an order."),
        ("place_order", "Place an order."),
    ]
    if include_history:
        tools.append(("get_stage_trades", "Closed trades for a stage."))
    return tools


def _previous():
    return script.load_previous_attempt()


def _flat_reads(*, history_rows=None, open_rows=None, positions_rows=None):
    return {
        "get_challenge": {
            "publicId": "trial-fixture",
            "status": "active",
            "currentStage": {"publicId": "stage-fixture", "type": "evaluation"},
        },
        "list_positions": {"list": positions_rows or [], "nextPageCursor": ""},
        "list_open_orders": {"list": open_rows or [], "nextPageCursor": ""},
        "get_stage_trades": {
            "data": history_rows or [],
            "page": 1,
            "pageSize": 100,
            "total": len(history_rows or []),
            "totalPages": 1,
        },
    }


def test_allowlist_structurally_excludes_preview_and_mutations():
    assert "preview_order" not in script.READ_TOOLS
    assert script.FORBIDDEN_TOOLS.intersection(script.READ_TOOLS) == frozenset()
    guard = _Guard(_tools(), _flat_reads())
    with pytest.raises(PermissionError):
        guard.call_tool_object("preview_order", {})
    with pytest.raises(PermissionError):
        guard.call_tool_object("place_order", {})


def test_previous_journal_identifies_attempt_without_order_link_id():
    previous = _previous()
    assert previous["phase"] == "SEND_STARTED"
    assert str(previous["quantity"]) == "0.001"
    assert previous["targetKey"] == script.EXPECTED_TARGET_KEY
    assert previous["orderLinkId"] is None


def test_open_order_candidate_is_accepted_open():
    row = {
        "symbol": "BTCUSDT", "side": "Buy", "qty": "0.001",
        "orderType": "Market", "status": "New", "orderLinkId": "hyro-open-1",
        "createdAt": (NOW - timedelta(minutes=20)).isoformat(),
    }
    transport = _Guard(_tools(), _flat_reads(open_rows=[row]))
    state = script.reconcile(transport, "trial-fixture", _previous(), NOW)
    assert state["assessment"]["previousOrderAcceptance"] == "ACCEPTED_OPEN_CANDIDATE"
    assert state["assessment"]["fillAndHistoryEvidence"] == "UNFILLED_OPEN_CANDIDATE"
    assert len(state["match"]["openCandidates"]) == 1
    assert state["mutationCalls"] == 0
    assert state["previewCalls"] == 0


def test_settled_history_candidate_is_filled():
    row = {
        "symbol": "BTCUSDT", "side": "Buy", "qty": "0.001",
        "orderLinkId": "hyro-filled-1",
        "closedAt": (NOW - timedelta(minutes=10)).isoformat(),
        "netPnl": "-0.25", "accepted": True,
    }
    transport = _Guard(_tools(), _flat_reads(history_rows=[row]))
    state = script.reconcile(transport, "trial-fixture", _previous(), NOW)
    assert state["assessment"]["previousOrderAcceptance"] == "ACCEPTED_SETTLED_CANDIDATE"
    assert state["assessment"]["fillAndHistoryEvidence"] == "FILLED_SETTLED_CANDIDATE"
    assert len(state["match"]["historyCandidates"]) == 1


def test_flat_zero_orders_without_history_contract_stays_unknown():
    transport = _Guard(_tools(include_history=False), _flat_reads())
    state = script.reconcile(transport, "trial-fixture", _previous(), NOW)
    assert state["assessment"]["previousOrderAcceptance"] == "UNKNOWN"
    assert "HISTORY_INCOMPLETE_OR_UNAVAILABLE" in state["assessment"]["unknowns"]


def test_flat_zero_orders_with_complete_reads_is_not_proof_of_not_sent():
    transport = _Guard(_tools(), _flat_reads())
    state = script.reconcile(transport, "trial-fixture", _previous(), NOW)
    assert state["assessment"]["previousOrderAcceptance"] == "NO_MATCH_OBSERVED_NOT_PROOF"
    assert state["assessment"]["previousOrderAcceptance"] != "NOT_SENT"
    assert state["read"]["history"]["complete"] is True
    assert state["read"]["openOrders"]["complete"] is True


def test_never_calls_preview_or_mutation_even_when_advertised():
    transport = _Guard(_tools(), _flat_reads())
    script.reconcile(transport, "trial-fixture", _previous(), NOW)
    assert set(transport.calls) <= set(script.READ_TOOLS)
    assert "preview_order" not in transport.calls
    assert "place_order" not in transport.calls
