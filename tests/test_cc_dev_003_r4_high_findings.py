"""CC-DEV-003-R4 reproduction evidence for the three HIGH findings.

Fake-transport evidence that the final-send boundary now rejects unprotected
entries (H1), that a non-RUNNING / revoked adapter cannot be used as an
authority-bypass ingress (H3), and that the adapter never double-sends or
re-sends an ambiguous order (H2).

Each test is self-contained: only the MCP transport is synthetic, and no
credential / network / real mutation is used.
"""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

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
    AdapterErrorCode,
    AdapterResultStatus,
    BoundExecutionRequest,
    CapabilityState,
    ExecutionIntent,
    ExecutionOperation,
    OrderSide,
    OrderType,
)
from backend.execution.hyro_mcp_trading_adapter import (
    HyroMcpTradingAdapter,
    HyroRuntimeState,
    HyroTradingConfig,
)
from backend.prop_trading.hyro_strategy_order_bridge import (
    HyroExecutionAdapter,
    entry_protection_code,
    hyro_default_capabilities,
    strategy_client_order_id,
)


TRIAL = "trial-public-id-fixture"
STAGE = "stage-public-id-fixture"
NOW = datetime(2026, 12, 6, tzinfo=timezone.utc)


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


class FakeHyroTransport:
    """Synthetic transport; counts place_order and can fail it to simulate ACK loss."""

    def __init__(self, *, fail_place: bool = False) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.fail_place = fail_place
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
            if self.fail_place:
                raise TimeoutError("synthetic place timeout")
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


def _identity():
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


def _confirmed_capabilities():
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


def _build_mcp(transport):
    return HyroMcpTradingAdapter(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        transport_factory=lambda _config: transport,
        clock=lambda: NOW,
    )


def _entry_request(execution, client_order_id=None):
    identity = execution.binding.identity
    client_order_id = client_order_id or strategy_client_order_id(
        trace_id="t", signal_id="s", symbol="BTCUSDT", side="BUY",
    )
    intent = ExecutionIntent(
        account_id=identity.account_id,
        client_order_id=client_order_id,
        operation=ExecutionOperation.ENTRY,
        instrument_id="BTCUSDT",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Decimal("0.001"),
        reduce_only=False,
        created_at=NOW,
    )
    return BoundExecutionRequest(execution.binding, intent)


# ---------------------------------------------------------------------------
# H1 - unprotected entry
# ---------------------------------------------------------------------------

def test_h1_unprotected_entry_rejected_at_final_send_boundary():
    """A default (fail-closed) adapter must reject ENTRY even after START."""
    transport = FakeHyroTransport()
    mcp = _build_mcp(transport)
    mcp.start()
    execution = HyroExecutionAdapter(mcp, _identity(), trial_public_id=TRIAL)

    result = execution.submit_order(_entry_request(execution))

    assert result.result.status is AdapterResultStatus.REJECTED
    assert result.result.failure.code is AdapterErrorCode.UNSUPPORTED_CAPABILITY
    assert len(transport.count("place_order")) == 0


def test_h1_entry_allowed_only_when_protection_and_fill_confirmed():
    """With confirmed protection+fill capabilities the same entry succeeds."""
    transport = FakeHyroTransport()
    mcp = _build_mcp(transport)
    mcp.start()
    execution = HyroExecutionAdapter(
        mcp, _identity(), trial_public_id=TRIAL,
        capabilities=_confirmed_capabilities(),
    )

    result = execution.submit_order(_entry_request(execution))

    assert result.result.status is AdapterResultStatus.SUCCEEDED
    assert len(transport.count("place_order")) == 1


def test_h1_entry_protection_code_maps_unknown_to_capability_unknown():
    """fills_read=UNKNOWN (not definitively unsupported) is fail-closed too."""
    caps = AdapterCapabilities(
        stop_order=CapabilityState.SUPPORTED,
        fills_read=CapabilityState.UNKNOWN,
    )
    assert entry_protection_code(caps) is AdapterErrorCode.CAPABILITY_UNKNOWN

    caps = AdapterCapabilities(
        stop_order=CapabilityState.SUPPORTED,
        fills_read=CapabilityState.SUPPORTED,
    )
    assert entry_protection_code(caps) is None


# ---------------------------------------------------------------------------
# H3 - authority bypass
# ---------------------------------------------------------------------------

def test_h3_entry_rejected_when_adapter_not_running():
    """An internal entry to a non-RUNNING (never started) adapter is rejected."""
    transport = FakeHyroTransport()
    mcp = _build_mcp(transport)
    execution = HyroExecutionAdapter(
        mcp, _identity(), trial_public_id=TRIAL,
        capabilities=_confirmed_capabilities(),
    )
    assert mcp.state is HyroRuntimeState.STOPPED

    result = execution.submit_order(_entry_request(execution))

    assert result.result.status is AdapterResultStatus.REJECTED
    assert result.result.failure.code is AdapterErrorCode.PERMISSION_DENIED
    assert len(transport.count("place_order")) == 0


def test_h3_stop_revokes_new_entry_after_running():
    """STOP revokes new-entry authority even on an already-started adapter."""
    transport = FakeHyroTransport()
    mcp = _build_mcp(transport)
    mcp.start()
    execution = HyroExecutionAdapter(
        mcp, _identity(), trial_public_id=TRIAL,
        capabilities=_confirmed_capabilities(),
    )

    first = execution.submit_order(_entry_request(execution))
    assert first.result.status is AdapterResultStatus.SUCCEEDED
    assert len(transport.count("place_order")) == 1

    mcp.stop()
    second = execution.submit_order(
        _entry_request(execution, client_order_id=strategy_client_order_id(
            trace_id="t", signal_id="s2", symbol="BTCUSDT", side="BUY",
        ))
    )
    assert second.result.status is AdapterResultStatus.REJECTED
    assert second.result.failure.code is AdapterErrorCode.PERMISSION_DENIED
    assert len(transport.count("place_order")) == 1


# ---------------------------------------------------------------------------
# H2 - persistent journal / double-send prevention
# ---------------------------------------------------------------------------

def test_h2_same_client_order_id_is_never_double_sent():
    """Re-submitting the identical client_order_id does not place twice."""
    transport = FakeHyroTransport()
    mcp = _build_mcp(transport)
    mcp.start()
    execution = HyroExecutionAdapter(
        mcp, _identity(), trial_public_id=TRIAL,
        capabilities=_confirmed_capabilities(),
    )
    request = _entry_request(execution, client_order_id="hyro-fixed-client-id")

    first = execution.submit_order(request)
    second = execution.submit_order(request)

    assert first.result.status is AdapterResultStatus.SUCCEEDED
    assert len(transport.count("place_order")) == 1
    # The second call is deduplicated at the adapter, not re-sent.
    assert second.result.status is AdapterResultStatus.SUCCEEDED


def test_h2_ambiguous_send_is_not_resent():
    """An UNKNOWN (ACK-lost) order is reconciled read-only, never re-placed."""
    transport = FakeHyroTransport(fail_place=True)
    mcp = _build_mcp(transport)
    mcp.start()
    execution = HyroExecutionAdapter(
        mcp, _identity(), trial_public_id=TRIAL,
        capabilities=_confirmed_capabilities(),
    )
    request = _entry_request(execution, client_order_id="hyro-ambiguous-id")

    first = execution.submit_order(request)
    assert first.result.status is AdapterResultStatus.UNKNOWN
    assert len(transport.count("place_order")) == 1

    second = execution.submit_order(request)
    # Reconcile-only: the ambiguous order is never re-submitted.
    assert len(transport.count("place_order")) == 1
    assert second.result.status in (AdapterResultStatus.UNKNOWN, AdapterResultStatus.REJECTED)


def test_h2_default_capabilities_are_fail_closed():
    """The default capability declaration blocks new entries by construction."""
    caps = hyro_default_capabilities()
    assert caps.stop_order is CapabilityState.UNSUPPORTED
    assert caps.fills_read is CapabilityState.UNKNOWN
    assert entry_protection_code(caps) is AdapterErrorCode.UNSUPPORTED_CAPABILITY
