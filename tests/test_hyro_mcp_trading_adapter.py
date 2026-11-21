from datetime import datetime, timezone
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.execution.hyro_mcp_trading_adapter import (
    HyroFillState,
    HyroMcpTradingAdapter,
    HyroOrderState,
    HyroPositionState,
    HyroRuntimeState,
    HyroStrategyOrder,
    HyroTradingConfig,
    HyroTradingError,
)


TRIAL = "trial-secret-value"
STAGE = "stage-secret-value"
NOW = datetime(2026, 11, 17, tzinfo=timezone.utc)


def descriptor(name, required, *, trade):
    return SimpleNamespace(
        name=name,
        description=("requires the `trade` scope" if trade else "read only"),
        input_schema={"type": "object", "required": list(required), "properties": {}},
    )


TOOLS = (
    descriptor("get_challenge", ["challengePublicId"], trade=False),
    descriptor("get_stage_metrics", ["stagePublicId"], trade=False),
    descriptor("get_instruments", ["challengePublicId"], trade=True),
    descriptor("preview_order", ["challengePublicId", "symbol", "side", "orderType", "qty"], trade=True),
    descriptor("place_order", ["challengePublicId", "symbol", "side", "orderType", "qty"], trade=True),
    descriptor("list_open_orders", ["challengePublicId"], trade=True),
    descriptor("list_positions", ["challengePublicId"], trade=True),
    descriptor("cancel_order", ["challengePublicId", "symbol"], trade=True),
    descriptor("cancel_all_orders", ["challengePublicId"], trade=True),
    descriptor("close_position", ["challengePublicId", "symbol"], trade=True),
)


class FakeTransport:
    def __init__(self):
        self.calls = []
        self.challenge_id = TRIAL
        self.stage_id = STAGE
        self.challenge_status = "active"
        self.metrics = {
            "equityMetrics": {"currentDrawdown": "10", "currentLoss": "20"},
            "violations": [],
        }
        self.place_error = None
        self.open_orders = []
        self.positions = []
        self.on_preview = None
        self.on_place = None

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=TOOLS)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": self.challenge_id,
                "status": self.challenge_status,
                "currentStage": {"publicId": self.stage_id},
            }, None
        if name == "get_stage_metrics":
            return dict(self.metrics), None
        if name == "get_instruments":
            return {"data": [{
                "symbol": arguments["symbol"],
                "lotSizeFilter": {
                    "qtyStep": "0.001",
                    "minOrderQty": "0.001",
                    "maxOrderQty": "100",
                    "maxMktOrderQty": "10",
                    "minNotionalValue": "5",
                },
                "priceFilter": {"tickSize": "0.1"},
            }]}, None
        if name == "preview_order":
            if self.on_preview is not None:
                self.on_preview()
            return {"accepted": True}, None
        if name == "place_order":
            if self.on_place is not None:
                self.on_place()
            if self.place_error is not None:
                raise self.place_error
            return {"orderId": "redacted-order", "orderLinkId": arguments["orderLinkId"]}, None
        if name == "list_open_orders":
            return {"data": list(self.open_orders), "nextPageCursor": ""}, None
        if name == "list_positions":
            return {"data": list(self.positions)}, None
        raise AssertionError(name)

    def count(self, name):
        return [call for call in self.calls if call[0] == name]


def adapter(transport, *, enabled=True, token="HYRO_MCP_TRADING_TOKEN", trial=TRIAL):
    return HyroMcpTradingAdapter(
        config=HyroTradingConfig(enabled, token, trial),
        transport_factory=lambda _config: transport,
        clock=lambda: NOW,
    )


def order(client_id="cc-hyro-order-1", **overrides):
    values = {
        "client_order_id": client_id,
        "symbol": "BTCUSDT",
        "side": "BUY",
        "order_type": "MARKET",
        "quantity": Decimal("0.001"),
    }
    values.update(overrides)
    return HyroStrategyOrder(**values)


def test_start_verifies_contract_target_stage_and_separates_risk_judgments():
    transport = FakeTransport()
    subject = adapter(transport)
    status = subject.start()
    assert status["runtimeState"] == "RUNNING"
    assert status["executionMode"] == "EXTERNAL_SIMULATION"
    assert status["newOrderAllowed"] is True
    assert status["entryAllowed"] is True
    assert status["trialRulesState"] == "PASS"
    assert status["core25kReferenceState"] == "PASS"
    assert status["trialRulesCode"] != status["core25kReferenceCode"]
    assert status["fillReconciliationStatus"] == "UNCONFIRMED_OUTPUT_CONTRACT"
    assert status["orderLinkIdSupport"] == "UNCONFIRMED_MCP_SCHEMA"
    assert status["readWriteSeparation"] == "SEPARATE_TOKEN_REFERENCES"
    assert status["blockers"] == []
    assert "trial-secret-value" not in json.dumps(status)
    assert "stage-secret-value" not in json.dumps(status)
    assert subject.state is HyroRuntimeState.RUNNING


def test_start_rejects_cross_account_halted_missing_config_and_trial_violation():
    transport = FakeTransport()
    transport.challenge_id = "different"
    with pytest.raises(HyroTradingError, match="HYRO_TRADING_CHALLENGE_ID_MISMATCH"):
        adapter(transport).start()

    halted = FakeTransport()
    halted.challenge_status = "halted"
    with pytest.raises(HyroTradingError, match="HYRO_TRADING_CHALLENGE_NOT_ACTIVE"):
        adapter(halted).start()

    with pytest.raises(HyroTradingError, match="HYRO_AUTOMATION_DISABLED"):
        adapter(FakeTransport(), enabled=False).start()

    with pytest.raises(HyroTradingError, match="HYRO_AUTOMATION_CONFIGURATION_INCOMPLETE"):
        adapter(FakeTransport(), token=None).start()

    violated = FakeTransport()
    violated.metrics = {
        "equityMetrics": {"currentDrawdown": "10", "currentLoss": "20"},
        "violations": [{"severity": "failed", "code": "MAX_LOSS"}],
    }
    subject = adapter(violated)
    with pytest.raises(HyroTradingError, match="HYRO_TRIAL_RULE_FAILED"):
        subject.start()
    status = subject.status()
    assert status["trialRulesState"] == "BLOCKED"
    # Core 25K is judged independently from the provider's failed Trial rule.
    assert status["core25kReferenceState"] == "PASS"


def test_core_25k_guard_is_independent_and_unknown_metrics_block():
    core_blocked = FakeTransport()
    core_blocked.metrics = {
        "equityMetrics": {"currentDrawdown": "750", "currentLoss": "20"},
        "violations": [],
    }
    subject = adapter(core_blocked)
    with pytest.raises(HyroTradingError, match="HYRO_CORE_DAILY_LOSS_GUARD"):
        subject.start()
    assert subject.status()["trialRulesState"] == "PASS"
    assert subject.status()["core25kReferenceState"] == "BLOCKED"

    unknown = FakeTransport()
    unknown.metrics = {"violations": []}
    with pytest.raises(HyroTradingError, match="HYRO_RISK_METRICS_UNCONFIRMED"):
        adapter(unknown).start()


def test_order_is_previewed_submitted_and_reconciled_open_without_fill_claim():
    transport = FakeTransport()
    transport.open_orders = [{"orderId": "redacted", "orderLinkId": "cc-hyro-order-1"}]
    subject = adapter(transport)
    subject.start()
    result = subject.submit_strategy_order(order())
    assert result.state is HyroOrderState.RECONCILED_OPEN
    assert result.order_identity_confirmed is True
    assert result.order_accepted is True
    assert result.fill_state is HyroFillState.UNKNOWN
    names = [name for name, _ in transport.calls]
    assert names.index("preview_order") < names.index("place_order") < names.index("list_open_orders")


def test_ambiguous_submit_is_never_resent_and_position_is_not_a_fill():
    transport = FakeTransport()
    subject = adapter(transport)
    subject.start()
    transport.place_error = TimeoutError()
    first = subject.submit_strategy_order(order())
    assert first.state is HyroOrderState.UNKNOWN
    assert len(transport.count("place_order")) == 1
    assert subject.status()["entryAllowed"] is False
    assert "HYRO_UNRESOLVED_ORDER_RECONCILE_REQUIRED" in subject.status()["blockers"]
    transport.place_error = None
    transport.positions = [{"symbol": "BTCUSDT", "size": "0.001"}]
    second = subject.submit_strategy_order(order())
    assert second.state is HyroOrderState.UNKNOWN
    assert second.safe_code == "HYRO_ORDER_NOT_FOUND_INCONCLUSIVE"
    assert second.position_state is HyroPositionState.OBSERVED
    assert second.fill_state is HyroFillState.UNKNOWN
    assert len(transport.count("place_order")) == 1


def test_duplicate_is_idempotent_and_stop_blocks_new_order_without_cancel_or_close():
    transport = FakeTransport()
    subject = adapter(transport)
    subject.start()
    first = subject.submit_strategy_order(order())
    second = subject.submit_strategy_order(order())
    assert second == first
    assert len(transport.count("place_order")) == 1
    stopped = subject.stop()
    assert stopped["newOrderAllowed"] is False
    assert stopped["stopPolicy"] == "BLOCK_NEW_ONLY_EXISTING_ORDERS_AND_POSITIONS_UNCHANGED"
    assert stopped["stopEpoch"] >= 1
    blocked = subject.submit_strategy_order(order("cc-hyro-order-2"))
    assert blocked.state is HyroOrderState.REJECTED
    assert blocked.safe_code == "HYRO_NEW_ORDER_BLOCKED_STOPPED"
    assert not {"cancel_order", "cancel_all_orders", "close_position"}.intersection(
        name for name, _ in transport.calls
    )


def test_stop_during_preview_blocks_the_send_boundary():
    transport = FakeTransport()
    subject = adapter(transport)
    subject.start()
    transport.on_preview = subject.stop
    result = subject.submit_strategy_order(order())
    assert result.state is HyroOrderState.REJECTED
    assert result.safe_code == "HYRO_NEW_ORDER_BLOCKED_STOPPED"
    assert len(transport.count("place_order")) == 0


def test_stop_after_send_keeps_the_order_for_reconciliation():
    transport = FakeTransport()
    subject = adapter(transport)
    subject.start()
    transport.on_place = subject.stop
    result = subject.submit_strategy_order(order())
    assert len(transport.count("place_order")) == 1
    assert result.state is not HyroOrderState.REJECTED
    assert result.unresolved is True
    # A new intent after STOP is blocked; the sent order is not re-sent.
    blocked = subject.submit_strategy_order(order("cc-hyro-order-2"))
    assert blocked.state is HyroOrderState.REJECTED
    assert len(transport.count("place_order")) == 1


def test_quantity_outside_instrument_step_is_rejected_before_place():
    transport = FakeTransport()
    subject = adapter(transport)
    subject.start()
    invalid = order("cc-invalid-step", quantity=Decimal("0.0015"))
    result = subject.submit_strategy_order(invalid)
    assert result.state is HyroOrderState.REJECTED
    assert result.safe_code == "HYRO_ORDER_QUANTITY_REJECTED"
    assert len(transport.count("place_order")) == 0


def test_market_quantity_uses_market_specific_maximum():
    transport = FakeTransport()
    original = transport.call_tool_object
    def smaller_market_max(name, arguments):
        payload, fmt = original(name, arguments)
        if name == "get_instruments":
            payload["data"][0]["lotSizeFilter"]["maxMktOrderQty"] = "0.001"
        return payload, fmt
    transport.call_tool_object = smaller_market_max
    subject = adapter(transport); subject.start()
    result = subject.submit_strategy_order(order("cc-market-max", quantity=Decimal("0.002")))
    assert result.safe_code == "HYRO_ORDER_QUANTITY_REJECTED"
    assert len(transport.count("place_order")) == 0


def test_restart_creates_a_stopped_adapter_that_cannot_send():
    first = FakeTransport()
    subject = adapter(first)
    subject.start()
    subject.stop()
    second = FakeTransport()
    restarted = adapter(second)
    result = restarted.submit_strategy_order(order())
    assert result.state is HyroOrderState.REJECTED
    assert restarted.state is HyroRuntimeState.STOPPED
    assert len(second.count("place_order")) == 0
