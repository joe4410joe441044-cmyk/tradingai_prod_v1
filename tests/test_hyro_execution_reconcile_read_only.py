import json
from datetime import timedelta
from decimal import Decimal

import pytest

from scripts import cc_hyro_execution_reconcile_read_only as script


try:
    NOW = script.load_send_journal()["recordedAt"] + timedelta(minutes=30)
except Exception as exc:  # runtime journal evidence is not committed
    pytest.skip(f"HYRO execution journal fixture unavailable: {exc}", allow_module_level=True)


class _FakeTransport:
    """Minimal stand-in for the official MCP read transport."""

    def __init__(
        self,
        *,
        tools=None,
        challenge=None,
        all_positions=None,
        symbol_positions=None,
        open_orders=None,
        history=None,
        positions_cursor=None,
    ):
        self._tools = tools if tools is not None else _tools()
        self._challenge = challenge or {
            "publicId": "trial-fixture",
            "status": "active",
            "currentStage": {
                "publicId": script.EXPECTED_STAGE_PUBLIC_ID,
                "type": "evaluation",
            },
        }
        self._all_positions = all_positions or []
        self._symbol_positions = symbol_positions if symbol_positions is not None else []
        self._open_orders = open_orders or []
        self._history = history or []
        self._positions_cursor = positions_cursor
        self._cursor_counter = 0
        self.calls = []

    def initialize_and_list_tools(self):
        from types import SimpleNamespace

        return SimpleNamespace(tools=[
            SimpleNamespace(name=name, description=description)
            for name, description in self._tools
        ])

    def call_tool_object(self, name, arguments):
        if name not in script.READ_TOOLS:
            raise PermissionError("MCP_TOOL_NOT_IN_READ_ALLOWLIST")
        assert name in [tool[0] for tool in self._tools]
        self.calls.append(name)
        if name == "get_challenge":
            return self._challenge, "CONTENT_TEXT_JSON_OBJECT"
        if name == "list_positions":
            rows = (
                self._symbol_positions
                if arguments.get("symbol")
                else self._all_positions
            )
            return {
                "list": rows,
                "nextPageCursor": self._next_positions_cursor(),
            }, "CONTENT_TEXT_JSON_OBJECT"
        if name == "list_open_orders":
            return {"list": self._open_orders, "nextPageCursor": ""}, "CONTENT_TEXT_JSON_OBJECT"
        if name == "get_stage_trades":
            return {
                "data": self._history,
                "page": 1,
                "pageSize": script.HISTORY_PAGE_SIZE,
                "total": len(self._history),
                "totalPages": 1,
            }, "CONTENT_TEXT_JSON_OBJECT"
        raise AssertionError(f"unexpected tool {name}")

    def _next_positions_cursor(self):
        if self._positions_cursor is None:
            return ""
        self._cursor_counter += 1
        return f"{self._positions_cursor}-{self._cursor_counter}"


def _tools(*, include_open_orders=True, include_history=True):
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
    if include_open_orders is False:
        tools = [tool for tool in tools if tool[0] != "list_open_orders"]
    if include_history:
        tools.append(("get_stage_trades", "Closed trades for a stage."))
    return tools


def _binding():
    return script.load_send_journal()


def _close():
    return script.load_close_journal()


def _reconcile(fake):
    wrapper = script._ReadOnlyTransport(fake)
    return script.reconcile(wrapper, "trial-fixture", _binding(), _close(), NOW)


def test_allowlist_structurally_excludes_preview_and_mutations():
    assert "preview_order" not in script.READ_TOOLS
    assert script.FORBIDDEN_TOOLS.intersection(script.READ_TOOLS) == frozenset()
    for required in script.REQUIRED_TOOLS:
        assert required in script.READ_TOOLS


def test_wrapper_rejects_preview_and_mutation_before_transport():
    wrapper = script._ReadOnlyTransport(_FakeTransport())
    for forbidden in ("preview_order", "place_order", "close_position"):
        with pytest.raises(script._ReconcileFailure) as excinfo:
            wrapper.call_tool_object(forbidden, {})
        assert excinfo.value.safe_code == "HYRO_RECONCILE_MUTATION_BLOCKED"


def test_send_journal_is_bound_to_execution_target_and_client_order_id():
    binding = script.load_send_journal()
    assert binding["sha256MatchesExpected"] is True
    assert binding["executionId"] == script.EXECUTION_ID
    assert binding["clientOrderId"] == script.EXPECTED_CLIENT_ORDER_ID
    assert binding["stagePublicId"] == script.EXPECTED_STAGE_PUBLIC_ID
    assert binding["targetKey"] == script.EXPECTED_TARGET_KEY
    assert str(binding["quantity"]) == "0.001"


def test_send_journal_with_wrong_execution_id_is_rejected(tmp_path):
    payload = json.loads(script.SEND_JOURNAL.read_text())
    payload["executionId"] = "hyro-exec-other"
    path = tmp_path / "send.json"
    path.write_text(json.dumps(payload))
    with pytest.raises(script._ReconcileFailure) as excinfo:
        script.load_send_journal(path)
    assert excinfo.value.safe_code == "HYRO_RECONCILE_EXECUTION_ID_MISMATCH"


def test_flat_complete_reads_and_zero_orders_is_current_exposure_clear():
    state = _reconcile(_FakeTransport())
    assert state["assessment"]["currentExposure"] == "CURRENT_EXPOSURE_CLEAR"
    assert state["read"]["positions"]["complete"] is True
    assert state["read"]["openOrders"]["complete"] is True
    assert state["read"]["openOrders"]["conditionalScope"] == "CONFIRMED"
    assert state["assessment"]["historyMatch"] == "NO_MATCH_OBSERVED_IN_COMPLETE_HISTORY"
    assert state["mutationCalls"] == 0
    assert state["previewCalls"] == 0
    assert state["orderCalls"] == 0


def test_nonzero_position_is_reported_as_exposure_present():
    state = _reconcile(_FakeTransport(all_positions=[
        {"symbol": "BTCUSDT", "side": "Buy", "size": "0.001"},
    ]))
    assert state["assessment"]["currentExposure"] == "EXPOSURE_PRESENT"
    assert state["read"]["positions"]["exposed"] is True
    assert state["read"]["positions"]["exposedRowCount"] == 1


def test_resting_order_is_reported_as_open_orders_present():
    state = _reconcile(_FakeTransport(open_orders=[
        {
            "symbol": "BTCUSDT",
            "side": "Buy",
            "qty": "0.001",
            "orderType": "Limit",
            "orderLinkId": script.EXPECTED_CLIENT_ORDER_ID,
        },
    ]))
    assert state["assessment"]["currentExposure"] == "OPEN_ORDERS_PRESENT"
    assert state["read"]["openOrders"]["rowCount"] == 1
    assert len(state["match"]["openCandidates"]) == 1
    assert state["match"]["openCandidates"][0]["clientOrderIdMatch"] is True


def test_unrelated_limit_order_is_not_a_candidate():
    state = _reconcile(_FakeTransport(open_orders=[
        {"symbol": "BTCUSDT", "side": "Buy", "qty": "0.001", "orderType": "Limit"},
    ]))
    assert state["assessment"]["currentExposure"] == "OPEN_ORDERS_PRESENT"
    assert state["match"]["openCandidates"] == []


def test_incomplete_pagination_is_unknown_not_empty():
    state = _reconcile(_FakeTransport(positions_cursor="more"))
    assert state["assessment"]["currentExposure"] == "UNKNOWN"
    assert state["read"]["positions"]["complete"] is False
    assert "POSITIONS_INCOMPLETE" in state["assessment"]["unknowns"]
    assert "HYRO_RECONCILE_POSITIONS_INCOMPLETE" in state["assessment"]["blockers"]


def test_missing_history_contract_keeps_exposure_clear_but_history_unknown():
    state = _reconcile(_FakeTransport(tools=_tools(include_history=False)))
    assert state["assessment"]["currentExposure"] == "CURRENT_EXPOSURE_CLEAR"
    assert state["assessment"]["historyMatch"] == "UNKNOWN"
    assert "HISTORY_CONTRACT_UNAVAILABLE" in state["assessment"]["unknowns"]
    assert state["read"]["history"]["tool"] is None


def test_missing_required_tool_is_refused():
    with pytest.raises(script._ReconcileFailure) as excinfo:
        _reconcile(_FakeTransport(tools=_tools(include_open_orders=False)))
    assert excinfo.value.safe_code == "HYRO_RECONCILE_REQUIRED_TOOL_MISSING"


def test_stage_mismatch_is_refused():
    challenge = {
        "publicId": "trial-fixture",
        "status": "active",
        "currentStage": {"publicId": "stage-other", "type": "evaluation"},
    }
    with pytest.raises(script._ReconcileFailure) as excinfo:
        _reconcile(_FakeTransport(challenge=challenge))
    assert excinfo.value.safe_code == "HYRO_RECONCILE_STAGE_ID_MISMATCH"


def test_history_client_order_id_is_positive_identity_match():
    state = _reconcile(_FakeTransport(history=[
        {
            "symbol": "BTCUSDT",
            "side": "Buy",
            "qty": "0.001",
            "orderLinkId": script.EXPECTED_CLIENT_ORDER_ID,
            "closedAt": (NOW - timedelta(minutes=10)).isoformat(),
            "netPnl": "-0.03",
        },
    ]))
    assert state["assessment"]["historyMatch"] == "CLIENT_ORDER_ID_MATCH"
    assert state["match"]["historyCandidates"][0]["clientOrderIdMatch"] is True


def test_write_state_serializes_decimal_and_leaves_no_temp(tmp_path):
    path = script.write_state(
        {"observedQuantity": Decimal("0.001"), "ok": True}, directory=tmp_path,
    )
    assert path.exists()
    payload = json.loads(path.read_text())
    assert payload["observedQuantity"] == "0.001"
    assert not list(tmp_path.glob(".*.tmp"))


def test_write_state_failure_leaves_no_partial_file(tmp_path):
    with pytest.raises(TypeError):
        script.write_state({"bad": object()}, directory=tmp_path)
    assert list(tmp_path.iterdir()) == []
