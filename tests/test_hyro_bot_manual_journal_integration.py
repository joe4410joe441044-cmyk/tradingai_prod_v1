"""BOT and MANUAL share one Hyro safety gate and one durable journal.

The only substituted component is the MCP transport.  No network, no provider
credential, no real order: the synthetic transport records the calls.
"""

import time
from datetime import datetime, timezone
from types import SimpleNamespace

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
from backend.bot_manager.bot_manager import (
    BotManager,
    CONTROL_AUTHORITY_BOT,
    CONTROL_AUTHORITY_MANUAL,
)
from backend.execution.adapter_contracts import AdapterCapabilities, CapabilityState
from backend.execution.hyro_mcp_trading_adapter import (
    HyroMcpTradingAdapter,
    HyroTradingConfig,
)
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
    HyroEngineOrderSink,
    HyroExecutionAdapter,
    install_hyro_execution_route,
)
from backend.runtime.governance_runtime import (
    EMERGENCY_READY,
    governance_state,
)

SYMBOL = "BTCUSDT"
TRIAL = "trial-public-id-fixture"
NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
# FIX-R2: the PROP configuration the MANUAL intent was built against.  The
# Hyro route requires it; the fixture installs a provider so the happy path
# stays reachable without touching a real configuration store.
CONFIG_KEY = "HYROTRADER|challenge-fixture|FREE_TRIAL|acc_fixture"
CONFIG_REVISION = 4


@pytest.fixture(autouse=True)
def _isolated_hyro_state(tmp_path, monkeypatch):
    """Never leave a durable journal marker in the worktree."""
    monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(tmp_path / "hyro-state"))

TOOLS = (
    SimpleNamespace(name="get_challenge", description="read only", input_schema={"type": "object", "required": ["challengePublicId"], "properties": {}}),
    SimpleNamespace(name="get_stage_metrics", description="read only", input_schema={"type": "object", "required": ["stagePublicId"], "properties": {}}),
    SimpleNamespace(name="get_instruments", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId"], "properties": {}}),
    SimpleNamespace(name="preview_order", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId", "symbol", "side", "orderType", "qty"], "properties": {}}),
    SimpleNamespace(name="place_order", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId", "symbol", "side", "orderType", "qty"], "properties": {}}),
    SimpleNamespace(name="list_open_orders", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId"], "properties": {}}),
    SimpleNamespace(name="list_positions", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId"], "properties": {}}),
    SimpleNamespace(name="cancel_order", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId", "symbol"], "properties": {}}),
    SimpleNamespace(name="cancel_all_orders", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId"], "properties": {}}),
    SimpleNamespace(name="close_position", description="requires the `trade` scope", input_schema={"type": "object", "required": ["challengePublicId", "symbol"], "properties": {}}),
)


class FakeTransport:
    """In-memory MCP transport; every mutation is counted, never performed."""

    external_network_calls = 0

    def __init__(self):
        self.calls = []
        self.place_orders = []
        self.ack = True
        self.last_order_link_id = None

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=TOOLS)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {
                "publicId": TRIAL,
                "status": "active",
                "currentStage": {"publicId": "stage-public-id-fixture"},
            }, None
        if name == "get_stage_metrics":
            return {
                "equityMetrics": {"currentDrawdown": "10", "currentLoss": "20"},
                "violations": [],
            }, None
        if name == "get_instruments":
            return {
                "data": [{
                    "symbol": arguments.get("symbol", SYMBOL),
                    "lotSizeFilter": {
                        "qtyStep": "0.001",
                        "minOrderQty": "0.001",
                        "maxOrderQty": "100",
                        "maxMktOrderQty": "10",
                        "minNotionalValue": "5",
                    },
                    "priceFilter": {"tickSize": "0.1"},
                }]
            }, None
        if name == "preview_order":
            return {"accepted": True}, None
        if name == "place_order":
            self.place_orders.append(dict(arguments))
            if not self.ack:
                # ACK loss: the venue may or may not have accepted the order.
                raise TimeoutError("synthetic ack loss")
            self.last_order_link_id = arguments.get("orderLinkId")
            return {
                "orderId": "synthetic-order-id",
                "orderLinkId": arguments.get("orderLinkId"),
            }, None
        if name == "list_open_orders":
            if self.last_order_link_id:
                return {"data": [{
                    "orderId": "synthetic-order-id",
                    "orderLinkId": self.last_order_link_id,
                }]}, None
            return {"data": []}, None
        if name == "list_positions":
            return {"data": []}, None
        raise AssertionError(name)


class PriceManager:
    def __init__(self, price):
        self.price = price

    def get_current_price(self):
        return self.price


class AdmissionRecorder:
    def __init__(self):
        self.intents = []

    def __call__(self, intent):
        self.intents.append(intent)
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


def confirmed_capabilities():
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


def hyro_identity():
    return AccountIdentity(
        schema_version="tradingai-account-identity/v1",
        account_id=AccountId.new(),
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


@pytest.fixture(autouse=True)
def _governance():
    previous = dict(governance_state)
    governance_state["emergency_state"] = EMERGENCY_READY
    governance_state["emergency_stop"] = False
    governance_state["execution_enabled"] = False
    yield
    governance_state.clear()
    governance_state.update(previous)


def build_engine(*, journal, capabilities, transport=None):
    manager = BotManager()
    engine = ExecutionEngine(
        exchange=None,
        portfolio=PortfolioManager(25000.0),
        price_manager=PriceManager(100.0),
    )
    engine.symbol = SYMBOL
    engine.set_config({
        "mode": "paper",
        "dry_run": True,
        "position_size": 100,
        "leverage": 5,
        "sl_percent": 1,
        "tp_percent": 2,
    })
    engine.status = "RUNNING"
    engine.price_ready = True
    engine.last_market_update = time.time()
    engine.latest_price = 100.0
    recorder = AdmissionRecorder()
    from sizing_support import install_sizing
    install_sizing(engine)
    engine.set_execution_entry_guard(recorder)
    engine.set_execution_authority_guard(manager._dispatch_execution_authority_guard)
    engine.start()
    engine.on_price(SYMBOL, 100.0)

    transport = transport or FakeTransport()
    mcp = HyroMcpTradingAdapter(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        transport_factory=lambda _config: transport,
    )
    adapter = HyroExecutionAdapter(
        mcp,
        hyro_identity(),
        trial_public_id=TRIAL,
        capabilities=capabilities,
        journal=journal,
    )
    mcp.start()
    sink = HyroEngineOrderSink(adapter)
    assert install_hyro_execution_route(engine, sink) is True
    return manager, engine, transport, mcp, recorder


def build_manual_manager(*, journal, capabilities, transport=None):
    manager, engine, transport, mcp, recorder = build_engine(
        journal=journal, capabilities=capabilities, transport=transport
    )
    manager.engine = engine
    manager.config = {"mode": "paper", "dry_run": True}
    manager.lifecycle_state = "RUNNING"
    manager.loop_state = "RUNNING"
    manager._running = True
    manager.active_runtime_id = "manual-runtime-1"
    manager._active_symbol = SYMBOL
    manager.state.position_state = "FLAT"
    manager.pending_order = False
    manager.get_authoritative_pending_order_state = lambda **kw: {
        "known": True,
        "pending": False,
        "safe": True,
        "pending_order": False,
        "reason": "NO_PENDING_ORDER",
    }
    result = manager.set_execution_control(CONTROL_AUTHORITY_MANUAL)
    assert result["success"] is True
    manager.set_configuration_authority_provider(
        lambda: {"key": CONFIG_KEY, "revision": CONFIG_REVISION}
    )
    return manager, engine, transport, mcp, recorder


def manual_trade(manager, action="BUY", request_id="manual-1", **overrides):
    request = {
        "action": action,
        "requestId": request_id,
        "expectedMode": "paper",
        "expectedSymbol": SYMBOL,
        "expectedControlRevision": manager.control_revision,
        "expectedConfigurationKey": CONFIG_KEY,
        "expectedConfigurationRevision": CONFIG_REVISION,
    }
    request.update(overrides)
    return manager.execute_manual_trade(request)


def test_manual_entry_requires_manual_control_authority(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    manager, _engine, transport, _mcp, _recorder = build_manual_manager(
        journal=journal, capabilities=confirmed_capabilities()
    )
    manager.set_execution_control(CONTROL_AUTHORITY_BOT)
    result = manual_trade(manager, request_id="manual-bot-mode")
    assert result["success"] is False
    assert result["reason"] == "MANUAL_CONTROL_REQUIRED"
    assert transport.place_orders == []


def test_manual_entry_uses_the_same_capability_gate(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    manager, _engine, transport, _mcp, _recorder = build_manual_manager(
        journal=journal, capabilities=None
    )
    result = manual_trade(manager, request_id="manual-unconfirmed")
    assert result["success"] is False
    assert result["denied"] is True
    assert transport.place_orders == []
    assert journal.entries() == ()


def test_manual_entry_reports_submission_without_claiming_a_fill(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    manager, engine, transport, _mcp, recorder = build_manual_manager(
        journal=journal, capabilities=confirmed_capabilities()
    )
    result = manual_trade(manager, request_id="manual-ok")
    assert result["success"] is False
    assert result["denied"] is False
    assert result["reason"] == "EXTERNAL_ORDER_SUBMITTED_FILL_UNCONFIRMED"
    assert result["orderAttempted"] is True
    assert result["fillState"] == "UNKNOWN"
    assert result["reconciliationRequired"] is True
    assert len(transport.place_orders) == 1
    assert recorder.intents, "manual entry must pass the MM admission gate"
    # Never fabricate a local position from an unconfirmed external fill.
    assert engine.actual_position is None
    entries = journal.entries()
    assert len(entries) == 1
    assert entries[0]["orderAccepted"] is True
    # Idempotent replay returns the same result and does not send again.
    replay = manual_trade(manager, request_id="manual-ok")
    assert replay["reason"] == "EXTERNAL_ORDER_SUBMITTED_FILL_UNCONFIRMED"
    assert len(transport.place_orders) == 1


def test_ack_loss_keeps_journal_unresolved_and_blocks_resend(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    manager, _engine, transport, _mcp, _recorder = build_manual_manager(
        journal=journal, capabilities=confirmed_capabilities()
    )
    transport.ack = False
    first = manual_trade(manager, request_id="manual-ack-loss")
    assert first["orderAttempted"] is True
    assert first["orderAccepted"] is False
    assert first["orderState"] == "UNKNOWN"
    assert first["fillState"] == "UNKNOWN"
    assert len(transport.place_orders) == 1
    assert journal.blocker() is not None

    # A restart rebuilds the adapter from the same durable journal: the
    # ambiguous prior attempt must block a fresh manual entry.
    transport2 = FakeTransport()
    manager2, _engine2, _t2, _mcp2, _r2 = build_manual_manager(
        journal=journal, capabilities=confirmed_capabilities(), transport=transport2
    )
    second = manual_trade(manager2, request_id="manual-after-restart")
    assert second["success"] is False
    assert second["reason"] == "HYRO_PRIOR_EXECUTION_UNRESOLVED"
    assert transport2.place_orders == []


def test_reconciliation_clears_the_block_only_on_a_complete_read(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        journal=journal,
    )
    manager, _engine, transport, _mcp, _recorder = build_manual_manager(
        journal=journal, capabilities=confirmed_capabilities()
    )
    manual_trade(manager, request_id="manual-reconcile")
    assert len(transport.place_orders) == 1

    partial = service.reconcile(reader=lambda _cid: {"observed": True, "readComplete": False})
    assert partial["reconciliation"]["unresolvedCount"] == 1

    complete = service.reconcile(reader=lambda _cid: {
        "observed": True,
        "readComplete": True,
        "venueOrderId": "venue-1",
    })
    assert complete["reconciliation"]["unresolvedCount"] == 0
    assert journal.blocker() is None


def test_manual_readiness_projection_grants_no_authority(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    manager, engine, _transport, _mcp, _recorder = build_manual_manager(
        journal=journal, capabilities=confirmed_capabilities()
    )
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        journal=journal,
    )
    service._bound_manager = manager
    service._bound_engine = engine
    service._bound_sink = getattr(engine, "external_execution_sink", None)
    readiness = service.manual_entry_readiness()
    assert readiness["grantsAuthority"] is False
    # No official available-margin or PROP rule authority exists, so the
    # projection can never advertise an executable manual entry.
    assert readiness["available"] is False
    assert "HYRO_AVAILABLE_MARGIN_UNCONFIRMED" in readiness["blockers"]
    assert "HYRO_PROP_RULES_UNCONFIRMED" in readiness["blockers"]
    names = {check["name"] for check in readiness["checks"]}
    assert {
        "automationRoute",
        "accountIdentity",
        "executionControl",
        "orderProtection",
        "availableMargin",
        "instrumentEligibility",
        "propRules",
        "executionJournal",
    } <= names


def test_service_restart_is_blocked_by_an_unresolved_route_marker(tmp_path):
    from backend.execution.hyro_mcp_trading_adapter import HyroTradingError
    from backend.prop_trading.hyro_bounded_trial_runner import target_binding_key

    journal = HyroExecutionJournal(tmp_path / "journal")
    journal.record_started(
        client_order_id="hyro-doomed-attempt",
        binding=target_binding_key(TRIAL),
        symbol=SYMBOL,
        side="BUY",
        quantity="0.001",
        order_type="MARKET",
        recorded_at=NOW,
    )
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        journal=journal,
    )
    status = service.status()
    assert status["persistentJournal"] == "ENABLED"
    assert status["unresolvedExecutionCount"] == 1
    assert status["reconciliationStatus"] == "UNRESOLVED_PRIOR_EXECUTION"

    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=SimpleNamespace())
    assert raised.value.safe_code == "HYRO_PRIOR_EXECUTION_UNRESOLVED"


def test_service_reports_journal_unavailable_without_writing(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        journal=journal,
    )
    status = service.status()
    assert status["persistentJournal"] == "ENABLED"
    assert status["unresolvedExecutionCount"] == 0
    assert status["reconciliationStatus"] == "NO_UNRESOLVED_EXECUTION"
    assert not (tmp_path / "journal").exists()


def test_start_refuses_a_repository_relative_journal_root(monkeypatch):
    """A release-relative state root cannot be the durable execution journal."""

    from backend.execution.hyro_mcp_trading_adapter import HyroTradingError

    monkeypatch.delenv("TRADINGAI_HYRO_STATE_DIR", raising=False)
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
    )
    status = service.status()
    assert status["persistentJournal"] == "UNCONFIGURED"
    assert status["journalRoot"] is None
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=SimpleNamespace())
    assert raised.value.safe_code == "HYRO_EXECUTION_JOURNAL_UNCONFIGURED"
