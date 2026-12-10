"""CC-DEV-006 targeted integration evidence (fake transport, no network).

Covers the two residual defects resolved in this task plus the cross-workstream
separation facts that must stay true for the Free-Trial PROP environment:

* M1: a new ``client_order_id`` is not a bypass for an unresolved prior order,
  and the API ``/start`` ingress fails closed on an unresolved durable journal.
* Free Trial / Paid Challenge and NORMAL PAPER / LIVE separation stay distinct:
  the Hyro adapter is EXTERNAL_SIMULATION + HYRO_MCP + FREE_TRIAL, never NORMAL.

No credentials, external calls, or mutations are used.
"""

from datetime import datetime, timezone
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.execution.hyro_mcp_trading_adapter import (
    HyroMcpTradingAdapter,
    HyroOrderState,
    HyroRuntimeState,
    HyroStrategyOrder,
    HyroTradingConfig,
    HyroTradingError,
)
import backend.prop_trading.hyro_automation_service as automation_module
from backend.prop_trading.hyro_automation_service import HyroAutomationService
from backend.prop_trading.hyro_bounded_trial_runner import target_binding_key


TRIAL = "trial-secret-value"
STAGE = "stage-secret-value"
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _isolated_hyro_state(tmp_path, monkeypatch):
    """Never leave a durable journal marker in the worktree."""
    monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(tmp_path / "hyro-state"))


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
    def __init__(self, *, fail_place: bool = False) -> None:
        self.calls = []
        self.challenge_id = TRIAL
        self.stage_id = STAGE
        self.challenge_status = "active"
        self.metrics = {
            "equityMetrics": {"currentDrawdown": "10", "currentLoss": "20"},
            "violations": [],
        }
        self.fail_place = fail_place
        self.last_order_link_id = None
        self.open_orders = []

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
            return {"accepted": True}, None
        if name == "place_order":
            if self.fail_place:
                raise TimeoutError("synthetic place timeout")
            self.last_order_link_id = arguments["orderLinkId"]
            return {
                "orderId": "synthetic-order-id",
                "orderLinkId": arguments["orderLinkId"],
            }, None
        if name == "list_open_orders":
            return {"data": list(self.open_orders)}, None
        if name == "list_positions":
            return {"data": []}, None
        raise AssertionError(name)

    def count(self, name):
        return [call for call in self.calls if call[0] == name]


def adapter(transport, *, trial=TRIAL):
    return HyroMcpTradingAdapter(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", trial),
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


# ---------------------------------------------------------------------------
# M1 residual — a new client_order_id cannot bypass an unresolved prior order
# ---------------------------------------------------------------------------

def test_m1_new_client_order_id_blocked_while_reconciled_open():
    transport = FakeTransport()
    transport.open_orders = [
        {"orderId": "synthetic-order-id", "orderLinkId": "cc-hyro-order-1"},
    ]
    subject = adapter(transport)
    subject.start()

    first = subject.submit_strategy_order(order("cc-hyro-order-1"))
    assert first.state is HyroOrderState.RECONCILED_OPEN

    second = subject.submit_strategy_order(order("cc-hyro-order-2"))
    assert second.state is HyroOrderState.REJECTED
    assert second.safe_code == "HYRO_UNRESOLVED_ORDER_RECONCILE_REQUIRED"
    assert len(transport.count("place_order")) == 1


def test_m1_new_client_order_id_blocked_while_order_unknown():
    transport = FakeTransport(fail_place=True)
    subject = adapter(transport)
    subject.start()

    first = subject.submit_strategy_order(order("cc-hyro-order-1"))
    assert first.state is HyroOrderState.UNKNOWN

    second = subject.submit_strategy_order(order("cc-hyro-order-2"))
    assert second.state is HyroOrderState.REJECTED
    assert second.safe_code == "HYRO_UNRESOLVED_ORDER_RECONCILE_REQUIRED"
    assert len(transport.count("place_order")) == 1


def test_m1_same_client_order_id_still_reconciles_read_only():
    """Dedup for the same id is unchanged: it never double-sends."""
    transport = FakeTransport(fail_place=True)
    subject = adapter(transport)
    subject.start()

    subject.submit_strategy_order(order("cc-hyro-order-1"))
    subject.submit_strategy_order(order("cc-hyro-order-1"))
    assert len(transport.count("place_order")) == 1


# ---------------------------------------------------------------------------
# M1 residual — API /start ingress fails closed on an unresolved journal
# ---------------------------------------------------------------------------

def _write_unresolved_journal(directory, binding):
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "cc_hyro_exec_ccdev006_send_attempt.json"
    path.write_text(
        json.dumps({"targetKey": binding, "phase": "SEND_STARTED"}),
        encoding="utf-8",
    )
    return path


def test_m1_service_start_blocks_on_unresolved_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(automation_module, "_HYRO_JOURNAL_DIR", tmp_path)
    binding = target_binding_key(TRIAL)
    _write_unresolved_journal(tmp_path, binding)

    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
    )
    with pytest.raises(HyroTradingError, match="HYRO_PRIOR_EXECUTION_UNRESOLVED"):
        service.start(manager=object())


def test_m1_service_start_ignores_foreign_journal(tmp_path, monkeypatch):
    """A journal bound to a different trial must not block this trial."""
    monkeypatch.setattr(automation_module, "_HYRO_JOURNAL_DIR", tmp_path)
    _write_unresolved_journal(tmp_path, target_binding_key("some-other-trial"))

    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
    )
    with pytest.raises(HyroTradingError) as exc_info:
        service.start(manager=object())
    assert exc_info.value.safe_code != "HYRO_PRIOR_EXECUTION_UNRESOLVED"


def test_m1_service_start_skips_guard_without_trial_id(tmp_path, monkeypatch):
    monkeypatch.setattr(automation_module, "_HYRO_JOURNAL_DIR", tmp_path)
    _write_unresolved_journal(tmp_path, target_binding_key(TRIAL))

    service = HyroAutomationService(
        config=HyroTradingConfig(True, None, None),
    )
    with pytest.raises(HyroTradingError) as exc_info:
        service.start(manager=object())
    assert exc_info.value.safe_code != "HYRO_PRIOR_EXECUTION_UNRESOLVED"


# ---------------------------------------------------------------------------
# Free Trial / Paid Challenge and NORMAL PAPER / LIVE separation
# ---------------------------------------------------------------------------

def test_hyro_identity_is_free_trial_external_simulation_not_normal():
    from backend.accounts.models import (
        ExecutionMode,
        ExecutionVenue,
        PropPhase,
        PropProgram,
    )
    identity = automation_module.HyroAutomationService._default_identity()
    assert identity.execution_mode is ExecutionMode.EXTERNAL_SIMULATION
    assert identity.execution_venue is ExecutionVenue.HYRO_MCP
    assert identity.prop_phase is PropPhase.FREE_TRIAL
    assert identity.prop_program is PropProgram.HYROTRADER


def test_adapter_runtime_is_external_simulation_not_paper_or_live():
    transport = FakeTransport()
    subject = adapter(transport)
    status = subject.start()
    assert status["runtimeState"] == "RUNNING"
    assert status["executionMode"] == "EXTERNAL_SIMULATION"
    assert subject.state is HyroRuntimeState.RUNNING
