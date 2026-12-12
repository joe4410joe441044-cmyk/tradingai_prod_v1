"""Synthetic acceptance of the BOT strategy loop → Hyro MCP order boundary.

The real strategy plugin, the real governance/execution runtime, the real
ExecutionEngine guards, the shared ExecutionIntent contract and the bounded
MCP adapter are composed together.  Only the MCP transport is synthetic.
"""

from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest

from Bot.engine.execution_engine import ExecutionEngine
from backend.accounts.models import (
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.execution.adapter_contracts import (
    AdapterCapabilities,
    BoundExecutionRequest,
    CapabilityState,
    ExecutionIntent,
    ExecutionOperation,
    OrderSide,
    OrderType,
)
from backend.bot_manager.bot_manager import BotManager
from backend.execution.hyro_mcp_trading_adapter import (
    HyroFillState,
    HyroMcpTradingAdapter,
    HyroOrderState,
    HyroTradingConfig,
)
from backend.money_management.enums import MoneyManagementProfile, TradingMode
from backend.money_management.models import MoneyManagementConfig
from backend.money_management.loss_execution_guard_models import (
    LossExecutionEntryDecision,
    LossExecutionOperation,
)
from backend.money_management.loss_execution_integration import (
    LossExecutionAdmissionReason,
    LossExecutionAdmissionResult,
)
from backend.portfolio.portfolio_manager import PortfolioManager
from backend.prop_trading.hyro_automation_service import HyroAutomationService
from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal
from backend.prop_trading.hyro_strategy_order_bridge import (
    HyroAccountBindingError,
    HyroEngineOrderSink,
    HyroExecutionAdapter,
    install_hyro_execution_route,
    remove_hyro_execution_route,
    strategy_client_order_id,
)
from backend.runtime.ExecutionRuntime import ExecutionRuntime
from backend.runtime.governance_runtime import governance_state
from backend.strategy.MicrostructureEdgeStrategy import MicrostructureEdgeStrategy


TRIAL = "trial-public-id-fixture"
STAGE = "stage-public-id-fixture"
NOW = datetime(2026, 11, 17, tzinfo=timezone.utc)
RUNTIME_CONTEXT = {
    "symbol": "BTCUSDT",
    "runtimeId": "feed-runtime-1",
    "runtimeInstanceId": "feed-runtime-1",
    "exchangeSymbol": "BTCUSDT",
    "contextKey": "HYRO:MCP:BTCUSDT",
}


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


class SyntheticHyroTransport:
    external_network_calls = 0

    def __init__(self):
        self.calls = []
        self.last_order_link_id = None

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=TOOLS)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": TRIAL,
                "status": "active",
                "currentStage": {"publicId": STAGE},
            }, None
        if name == "get_stage_metrics":
            return {
                "equityMetrics": {"currentDrawdown": "10", "currentLoss": "20"},
                "violations": [],
            }, None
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
            self.last_order_link_id = arguments["orderLinkId"]
            return {
                "orderId": "synthetic-order-id",
                "orderLinkId": arguments["orderLinkId"],
            }, None
        if name == "list_open_orders":
            return {"data": [{
                "orderId": "synthetic-order-id",
                "orderLinkId": self.last_order_link_id,
            }]}, None
        if name == "list_positions":
            return {"data": []}, None
        raise AssertionError(name)

    def count(self, name):
        return [call for call in self.calls if call[0] == name]

    def mutations(self):
        return {
            name for name, _ in self.calls
            if name in {"place_order", "cancel_order", "cancel_all_orders", "close_position"}
        }


class PriceManager:
    def __init__(self, price):
        self.price = price

    def get_current_price(self):
        return self.price


def confirmed_capabilities():
    """Capabilities a caller may only claim after independent confirmation.

    Tests use this to exercise the send/reconcile mechanics; the production
    default stays fail-closed (stop_order=UNSUPPORTED, fills_read=UNKNOWN).
    """
    return AdapterCapabilities(
        account_read=CapabilityState.SUPPORTED,
        positions_read=CapabilityState.SUPPORTED,
        orders_read=CapabilityState.SUPPORTED,
        fills_read=CapabilityState.SUPPORTED,
        order_submit=CapabilityState.SUPPORTED,
        order_cancel=CapabilityState.SUPPORTED,
        reduce_only=CapabilityState.SUPPORTED,
        stop_order=CapabilityState.SUPPORTED,
        client_order_id_lookup=CapabilityState.SUPPORTED,
        idempotent_submit=CapabilityState.SUPPORTED,
        instrument_rules=CapabilityState.SUPPORTED,
        server_time=CapabilityState.SUPPORTED,
        rule_snapshot_read=CapabilityState.SUPPORTED,
    )


class FixedClock:
    def __call__(self):
        return NOW


def _tmp_journal_dir():
    import tempfile

    return Path(tempfile.mkdtemp(prefix="hyro-journal-")) / "journal"


def _bound_store(directory):
    """Explicit operation-account binding for the synthetic run.

    The automation service refuses to start when a durable root exists but no
    account has been bound, so the test must make the same explicit choice an
    operator would.
    """

    from backend.accounts.models import (
        AccountType,
        ExecutionMode,
        ExecutionVenue,
        PropPhase,
        PropProgram,
    )
    from backend.prop_trading.execution_account_binding import (
        ExecutionAccountBindingStore,
    )

    store = ExecutionAccountBindingStore(Path(directory) / "binding.json")
    status, _snapshot = store.bind(
        account_id="acc_20000000000040008000000000000002",
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
        expected_revision=0,
    )
    assert status.value == "SAVED"
    return store


def _governing_configuration(account_id: str, revision: int = 1):
    """FIX-U1: the minimal provider a Hyro route must be armed under."""

    return lambda: {
        "key": f"HYROTRADER|CORE|PHASE_1|{account_id}",
        "revision": revision,
    }


def hyro_identity(account_id=None):
    return AccountIdentity(
        schema_version="tradingai-account-identity/v1",
        account_id=account_id or AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
    )


def allow_entry(intent):
    operation = {
        "BUY": LossExecutionOperation.NEW_BUY,
        "SELL": LossExecutionOperation.NEW_SELL,
    }[intent.requested_side]
    return LossExecutionAdmissionResult(
        operation=operation,
        decision=LossExecutionEntryDecision.ALLOW,
        allowed=True,
        reason=LossExecutionAdmissionReason.ENTRY_ALLOWED,
        generated_at=datetime.now(timezone.utc),
        revision=1,
        sequence=1,
        accepted=True,
    )


def build_engine(transport, *, install_route=True, journal=None):
    engine = ExecutionEngine(
        exchange=None,
        portfolio=PortfolioManager(25000.0),
        price_manager=PriceManager(100.0),
    )
    engine.symbol = "BTCUSDT"
    engine.set_config({
        "mode": "paper",
        "dry_run": True,
        "position_size": 100,
        "leverage": 5,
        "sl_percent": 1,
        "tp_percent": 2,
    })
    engine.set_execution_entry_guard(allow_entry)
    from sizing_support import install_sizing
    install_sizing(engine)

    mcp = HyroMcpTradingAdapter(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        transport_factory=lambda _config: transport,
        clock=FixedClock(),
    )
    execution = HyroExecutionAdapter(
        mcp, hyro_identity(), trial_public_id=TRIAL,
        capabilities=confirmed_capabilities(),
        journal=journal,
    )
    sink = HyroEngineOrderSink(execution, clock=FixedClock())
    if install_route:
        assert install_hyro_execution_route(engine, sink) is True
    engine.start()
    engine.on_price(engine.symbol, 100.0)
    return engine, mcp, execution, sink


def strategy_state():
    state = {
        "imbalanceStrength": 1.0,
        "momentumPersistence": 1.0,
        "spreadQuality": 1.0,
        "liquidityQuality": 1.0,
        "spread": 0.0001,
        "spreadVolatility": 0.1,
        "buyPressure": 0.8,
        "sellPressure": 0.2,
        "absorptionDetected": False,
        "stagnantHeavyFlow": False,
        "fakePressureDetected": False,
        "liquidityInstabilityDebug": {"totalVolume": 100000},
        "runtimeSymbolContext": RUNTIME_CONTEXT,
    }
    result = MicrostructureEdgeStrategy().process_microstructure_strategy(state)
    assert result["valid"] is True
    strategy = dict(result["strategy"])
    strategy["runtimeSymbolContext"] = RUNTIME_CONTEXT
    return strategy


def run_loop(engine):
    runtime = ExecutionRuntime()
    runtime.set_engine(engine)
    previous = dict(governance_state)
    try:
        governance_state["execution_enabled"] = True
        governance_state["emergency_stop"] = False
        with patch("backend.runtime.ExecutionRuntime.config.ALLOW_LIVE", False), patch(
            "backend.runtime.ExecutionRuntime.config.TRADE_MODE", "paper"
        ):
            return runtime.process_execution_runtime(
                strategy_state(),
                governance_decision={
                    "allowed": True,
                    "reason": None,
                    "direction": "BUY",
                },
                runtime_symbol_context=RUNTIME_CONTEXT,
            )
    finally:
        governance_state.clear()
        governance_state.update(previous)


def test_real_strategy_loop_sends_one_intent_and_reconciles_without_fill_claim():
    transport = SyntheticHyroTransport()
    engine, mcp, _execution, _sink = build_engine(transport)
    mcp.start()

    result = run_loop(engine)

    assert result["runtime"]["executionAllowed"] is True
    assert result["handoffExecuted"] is True
    assert len(transport.count("preview_order")) == 1
    assert len(transport.count("place_order")) == 1
    assert engine.last_external_execution["orderAccepted"] is True
    assert engine.last_external_execution["fillState"] == HyroFillState.UNKNOWN.value
    # No local position may be fabricated from an unconfirmed fill.
    assert engine.actual_position is None
    assert transport.mutations() == {"place_order"}

    # The next cycle must not create a second order while the fill is unknown.
    engine.last_execution_time = 0
    engine.last_signal_id = None
    blocked = run_loop(engine)
    assert blocked["handoffExecuted"] is False
    assert "HYRO_UNRESOLVED_ORDER_RECONCILE_REQUIRED" in str(
        blocked.get("handoffBlockedReason")
    )
    assert len(transport.count("place_order")) == 1


def test_bot_entry_writes_a_durable_pre_send_marker(tmp_path):
    from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal

    journal = HyroExecutionJournal(tmp_path / "journal")
    transport = SyntheticHyroTransport()
    engine, mcp, _execution, _sink = build_engine(transport, journal=journal)
    mcp.start()

    run_loop(engine)

    assert len(transport.count("place_order")) == 1
    entries = journal.entries()
    assert len(entries) == 1
    assert entries[0]["phase"] == "RESULT_RECORDED"
    assert entries[0]["orderAccepted"] is True
    # The observed output contract cannot confirm a fill, so the durable marker
    # stays unresolved and a restart must reconcile before a new entry.
    assert journal.blocker() is not None


def test_stop_revokes_new_entry_and_never_cancels_or_closes():
    transport = SyntheticHyroTransport()
    engine, mcp, _execution, _sink = build_engine(transport)
    mcp.start()
    run_loop(engine)
    assert len(transport.count("place_order")) == 1

    stopped = mcp.stop()
    assert stopped["newOrderAllowed"] is False
    # Keep the route installed: STOP must still block at the adapter boundary.
    engine.last_external_execution = None
    engine.last_execution_time = 0
    engine.last_signal_id = None
    blocked = run_loop(engine)
    assert blocked["handoffExecuted"] is False
    assert len(transport.count("place_order")) == 1
    assert transport.mutations() == {"place_order"}


def test_removing_the_route_restores_the_untouched_kucoin_paper_path():
    hyro_transport = SyntheticHyroTransport()
    engine, mcp, _execution, _sink = build_engine(hyro_transport)
    mcp.start()
    remove_hyro_execution_route(engine)

    paper_engine, paper_portfolio = _paper_loop_engine()
    result = run_loop(paper_engine)

    assert result["handoffExecuted"] is True
    assert paper_engine.actual_position is not None
    assert len(paper_engine.paper_orders) == 1
    assert paper_portfolio.balance == 25000.0
    assert len(hyro_transport.count("place_order")) == 0


def _paper_loop_engine():
    portfolio = PortfolioManager(25000.0)
    engine = ExecutionEngine(
        exchange=None,
        portfolio=portfolio,
        price_manager=PriceManager(100.0),
    )
    engine.symbol = "BTCUSDT"
    engine.set_config({
        "mode": "paper",
        "dry_run": True,
        "position_size": 100,
        "leverage": 5,
        "sl_percent": 1,
        "tp_percent": 2,
    })
    engine.set_execution_entry_guard(allow_entry)
    from sizing_support import install_sizing
    install_sizing(engine)
    engine.start()
    engine.on_price(engine.symbol, 100.0)
    return engine, portfolio


def test_non_hyro_account_and_secondary_operations_are_rejected_before_send():
    with pytest.raises(HyroAccountBindingError):
        HyroExecutionAdapter(
            HyroMcpTradingAdapter(
                config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
                transport_factory=lambda _config: SyntheticHyroTransport(),
            ),
            AccountIdentity(
                schema_version="tradingai-account-identity/v1",
                account_id=AccountId.new(),
                account_type=AccountType.NORMAL,
                execution_mode=ExecutionMode.LIVE,
                execution_venue=ExecutionVenue.KUCOIN_FUTURES,
                lifecycle_state=AccountLifecycleState.REGISTERED,
                revision=1,
                created_at=NOW,
                updated_at=NOW,
            ),
            trial_public_id=TRIAL,
        )

    transport = SyntheticHyroTransport()
    mcp = HyroMcpTradingAdapter(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        transport_factory=lambda _config: transport,
        clock=FixedClock(),
    )
    mcp.start()
    identity = hyro_identity()
    execution = HyroExecutionAdapter(mcp, identity, trial_public_id=TRIAL)
    reduce_only = ExecutionIntent(
        account_id=identity.account_id,
        client_order_id=strategy_client_order_id(
            trace_id="t", signal_id="s", symbol="BTCUSDT", side="SELL",
        ),
        operation=ExecutionOperation.REDUCE_OR_CLOSE,
        instrument_id="BTCUSDT",
        side=OrderSide.SELL,
        order_type=OrderType.MARKET,
        quantity=Decimal("0.001"),
        reduce_only=True,
        created_at=NOW,
    )
    bound = BoundExecutionRequest(execution.binding, reduce_only)
    result = execution.submit_order(bound)
    assert result.result.status.value == "REJECTED"
    assert len(transport.count("place_order")) == 0


def _manager_mm_config():
    return MoneyManagementConfig(
        MoneyManagementProfile.CAPITAL_PROTECTION_STANDARD,
        TradingMode.PAPER,
        Decimal("25000"), Decimal("0.50"), Decimal("100"),
        Decimal("5"), Decimal("20"), Decimal("10"),
        Decimal("5"), False,
    )


def _manager_start_config():
    return {
        "symbol": "BTCUSDT",
        "exchange": "kucoin",
        "mode": "paper",
        "dry_run": True,
        "risk_percent": 0.5,
        "position_size": 100,
        "max_drawdown_pct": 5,
        "sl_percent": 1,
        "tp_percent": 2,
        "timeframe": "5m",
        "trailing_stop": True,
        "leverage": 5.0,
    }


def test_normal_bot_manager_start_strategy_hyro_reconcile_and_stop_path():
    from backend.routers import positions as positions_router
    from backend.runtime import runtime_registry

    previous_governance = dict(governance_state)
    previous_positions_engine = positions_router.engine
    execution_runtime = (
        getattr(runtime_registry.trading_runtime, "execution_runtime", None)
        if runtime_registry.trading_runtime is not None
        else None
    )
    previous_runtime_engine = (
        getattr(execution_runtime, "engine", None)
        if execution_runtime is not None
        else None
    )
    manager = BotManager()
    restarted_manager = None
    manager.configure_money_management_config_provider(_manager_mm_config)
    ws = Mock(connected=False, MARKET_TYPE="spot")
    ws.start = Mock()
    ws.stop = Mock()
    transport = SyntheticHyroTransport()
    adapter = HyroMcpTradingAdapter(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        transport_factory=lambda _config: transport,
        clock=FixedClock(),
    )
    service = HyroAutomationService(
        adapter=adapter,
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        capabilities=confirmed_capabilities(),
        # Isolated journal: the durable marker from this synthetic run must
        # never leak into the shared runtime state or a later test run.
        journal=HyroExecutionJournal(_tmp_journal_dir()),
        binding_store=_bound_store(_tmp_journal_dir().parent),
        # FIX-U1: arming requires a governing configuration that names the
        # bound account.  This synthetic composition wires one explicitly, the
        # same way main.py wires the real provider.
        configuration_authority=_governing_configuration(
            "acc_20000000000040008000000000000002"
        ),
    )

    try:
        with patch(
            "backend.bot_manager.bot_manager.ExchangeFactory.create_market_ws",
            return_value=ws,
        ):
            started = manager.start(_manager_start_config())
        assert started["status"] == "started"
        assert manager.lifecycle_state == "RUNNING"
        assert manager.loop_state == "STOPPED"
        assert governance_state["execution_enabled"] is False
        assert getattr(manager.engine, "external_execution_venue", None) is None

        manager.engine.price_manager = PriceManager(100.0)
        from sizing_support import install_sizing
        install_sizing(manager.engine)
        manager.engine.set_execution_entry_guard(allow_entry)
        manager.engine.on_price("BTCUSDT", 100.0)
        automation = service.start(manager=manager)
        assert automation["botManagerBinding"] == "BOUND"
        assert automation["botLoopState"] == "RUNNING"
        assert automation["botExecutionAuthority"] == "ENABLED"
        assert manager.engine.external_execution_venue == "HYRO_MCP"

        with manager.execution_authority_lock:
            reservation = manager._begin_execution_admission("BOT")
            try:
                result = run_loop(manager.engine)
            finally:
                manager._end_execution_admission(reservation)
        assert result["handoffExecuted"] is True, {k: result.get(k) for k in ("handoffBlockedReason", "executionRuntimeStatus", "executionAllowed", "governanceDecision", "runtime", "reason")}
        assert len(transport.count("place_order")) == 1
        assert manager.engine.last_external_execution["fillState"] == HyroFillState.UNKNOWN.value

        manager.engine.last_execution_time = 0
        manager.engine.last_signal_id = None
        with manager.execution_authority_lock:
            reservation = manager._begin_execution_admission("BOT")
            try:
                unresolved = run_loop(manager.engine)
            finally:
                manager._end_execution_admission(reservation)
        assert unresolved["handoffExecuted"] is False
        assert len(transport.count("place_order")) == 1

        with patch.object(
            manager, "_preserve_stopped_paper_engine_safety_snapshot",
            return_value={},
        ), patch.object(
            manager, "_stopped_paper_snapshot_authority_state",
            return_value={"valid": True},
        ), patch("backend.bot_manager.bot_manager.time.sleep", return_value=None):
            stopped = manager.stop()
        assert stopped["status"] == "error", stopped
        assert stopped["reason"] == "POSITION_REMAINING"
        assert service.status()["botManagerBinding"] == "UNBOUND"
        assert service.status()["botExecutionAuthority"] == "DISABLED"
        assert len(transport.count("place_order")) == 1
        assert transport.mutations() == {"place_order"}
        assert not hasattr(manager, "_hyro_automation_service")

        restarted_manager = BotManager()
        restarted_manager.configure_money_management_config_provider(_manager_mm_config)
        ws2 = Mock(connected=False, MARKET_TYPE="spot")
        ws2.start = Mock()
        ws2.stop = Mock()
        with patch(
            "backend.bot_manager.bot_manager.ExchangeFactory.create_market_ws",
            return_value=ws2,
        ):
            restarted = restarted_manager.start(_manager_start_config())
        assert restarted["status"] == "started"
        assert restarted_manager.loop_state == "STOPPED"
        assert governance_state["execution_enabled"] is False
        assert getattr(restarted_manager.engine, "external_execution_venue", None) is None
    finally:
        cleanup_manager = restarted_manager if restarted_manager is not None else manager
        if cleanup_manager.lifecycle_state == "RUNNING":
            with patch.object(
                cleanup_manager, "_preserve_stopped_paper_engine_safety_snapshot",
                return_value={},
            ), patch.object(
                cleanup_manager, "_stopped_paper_snapshot_authority_state",
                return_value={"valid": True},
            ), patch("backend.bot_manager.bot_manager.time.sleep", return_value=None):
                cleanup_manager.stop()
        governance_state.clear()
        governance_state.update(previous_governance)
        positions_router.set_engine(previous_positions_engine)
        if execution_runtime is not None:
            execution_runtime.set_engine(previous_runtime_engine)
