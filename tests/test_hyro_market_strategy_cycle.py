"""Synthetic no-order acceptance of Market Selection -> Microstrategy -> MM -> Hyro.

The real ranking engine, the real ``MicrostructureEdgeStrategy``, the real MM
sizing contract, the shared ``ExecutionIntent`` contract and the real Hyro
adapter are composed together.  Only the MCP transport is synthetic, and no
real network / credential / mutation is used.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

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
from backend.execution.hyro_mcp_trading_adapter import (
    HyroMcpTradingAdapter,
    HyroTradingConfig,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    CYCLE_BLOCKED,
    CYCLE_COMPLETED,
    CYCLE_HELD,
    CYCLE_NO_TRADE,
    CYCLE_NO_VALID_QUANTITY,
    CYCLE_NO_EXECUTABLE_SYMBOL,
    CYCLE_UNKNOWN,
    DECISION_ENTER,
    SIGNAL_NO_TRADE,
    SIGNAL_SHORT,
    AccountView,
    InstrumentContract,
    MarketObservation,
    PositionView,
    apply_cycle_result_to_budget,
    can_start_next_cycle,
    evaluate_strategy_signal,
    invalidate_on_symbol_change,
    plan_entry_decision,
    run_strategy_cycle,
    select_executable_candidates,
)


NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
TRIAL = "trial-public-id-fixture"
STAGE = "stage-public-id-fixture"
POLICY = SimpleNamespace(
    leverage=Decimal("1"),
    risk_per_trade_pct=Decimal("0.50"),
    assumed_adverse_percent=Decimal("1.0"),
    notional_cap=Decimal("100"),
    single_symbol_exposure_pct=Decimal("10"),
    loss_budget_usdt=Decimal("1"),
)


def _ctx(symbol):
    return {
        "symbol": symbol,
        "runtimeId": "fixture-feed",
        "runtimeInstanceId": "fixture-feed",
        "exchangeSymbol": symbol,
        "contextKey": f"HYRO:MCP:{symbol}",
    }


def _long_features():
    return {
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
    }


def _short_features():
    features = _long_features()
    features["buyPressure"] = 0.1
    features["sellPressure"] = 0.9
    return features


def _no_trade_features():
    features = _long_features()
    features["imbalanceStrength"] = 0.05
    features["momentumPersistence"] = 0.05
    features["buyPressure"] = 0.5
    features["sellPressure"] = 0.5
    return features


def _contract(symbol, *, complete=True, observed_at=NOW, venue="HYRO_MCP",
              min_qty="0.001", max_qty="10"):
    if not complete:
        return InstrumentContract(
            symbol=symbol, exchange_symbol=symbol, venue=venue,
            observed_at=observed_at, source="fixture-incomplete",
        )
    return InstrumentContract(
        symbol=symbol,
        exchange_symbol=symbol,
        venue=venue,
        category="linear",
        contract_type="perpetual",
        qty_unit="coin",
        qty_step=Decimal("0.001"),
        min_qty=Decimal(min_qty),
        max_qty=Decimal(max_qty),
        tick_size=Decimal("0.1"),
        min_notional=Decimal("5"),
        contract_multiplier=Decimal("1"),
        max_leverage=Decimal("10"),
        taker_fee=Decimal("0.0005"),
        leverage=Decimal("1"),
        observed_at=observed_at,
        source="fixture",
    )


def _observation(symbol="BTCUSDT", price="40000", *, features=None,
                 contract=None, observed_at=NOW, capital_eligible=True,
                 venue="HYRO_MCP"):
    price = Decimal(price)
    return MarketObservation(
        symbol=symbol,
        contract=contract if contract is not None else _contract(symbol),
        best_bid=price - Decimal("0.05"),
        best_ask=price + Decimal("0.05"),
        bid_size=Decimal("100"),
        ask_size=Decimal("100"),
        last_price=price,
        activity_metric=Decimal("100000"),
        strategy_features=dict(features or _long_features()),
        runtime_context=_ctx(symbol),
        parameter_authority=None,
        observed_at=observed_at,
        venue=venue,
        feature_source="fixture",
        sequence=1,
        capital_eligible=capital_eligible,
    )


def _account(*, equity="10000", positions=(), open_orders=0, complete=True,
             active=True, violations=0):
    return AccountView(
        complete=complete,
        observed_at=NOW,
        equity=Decimal(equity) if equity is not None else None,
        current_loss=Decimal("0"),
        violation_count=violations,
        target_active=active,
        positions=tuple(positions),
        open_order_count=open_orders,
    )


def _descriptor(name, required, *, trade):
    return SimpleNamespace(
        name=name,
        description=("requires the `trade` scope" if trade else "read only"),
        input_schema={"type": "object", "required": list(required), "properties": {}},
    )


TOOLS = tuple(
    _descriptor(name, fields, trade=trade)
    for name, fields, trade in (
        ("get_challenge", ["challengePublicId"], False),
        ("get_stage_metrics", ["stagePublicId"], False),
        ("get_instruments", ["challengePublicId"], True),
        ("preview_order", ["challengePublicId", "symbol", "side", "orderType", "qty"], True),
        ("place_order", ["challengePublicId", "symbol", "side", "orderType", "qty"], True),
        ("list_open_orders", ["challengePublicId"], True),
        ("list_positions", ["challengePublicId"], True),
        ("cancel_order", ["challengePublicId", "symbol"], True),
        ("cancel_all_orders", ["challengePublicId"], True),
        ("close_position", ["challengePublicId", "symbol"], True),
    )
)


class SyntheticTransport:
    external_network_calls = 0

    def __init__(self, *, price=Decimal("40000"), position_offset_seconds=-10):
        self.price = price
        self.position_offset_seconds = position_offset_seconds
        self.positions = []
        self.open_orders = []
        self.calls = []
        self.fail_place = None
        self.fail_close = None
        self.close_calls = 0

    def initialize_and_list_tools(self):
        return SimpleNamespace(tools=TOOLS)

    def count(self, name):
        return [call for call in self.calls if call[0] == name]

    def mutations(self):
        return {
            name for name, _ in self.calls
            if name in {"place_order", "close_position"}
        }

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_challenge":
            return {"publicId": TRIAL, "status": "active",
                    "currentStage": {"publicId": STAGE}}, None
        if name == "get_stage_metrics":
            return {
                "equityMetrics": {
                    "equity": "10000", "currentLoss": "0",
                    "currentDrawdown": "10",
                },
                "violations": [],
            }, None
        if name == "get_instruments":
            symbol = arguments["symbol"]
            if symbol != "BTCUSDT":
                return {"data": []}, None
            return {"data": [{
                "symbol": symbol,
                "lotSizeFilter": {
                    "qtyStep": "0.001", "minOrderQty": "0.001",
                    "maxOrderQty": "10", "maxMktOrderQty": "10",
                    "minNotionalValue": "5",
                },
                "priceFilter": {"tickSize": "0.1"},
            }]}, None
        if name == "preview_order":
            return {"accepted": True,
                    "estimatedFillPrice": str(self.price)}, None
        if name == "place_order":
            if self.fail_place:
                raise TimeoutError("synthetic place timeout")
            side = str(arguments["side"]).upper()
            qty = Decimal(str(arguments["qty"]))
            order = {
                "orderId": f"synthetic-{len(self.count('place_order'))}",
                "orderLinkId": arguments["orderLinkId"],
                "symbol": arguments["symbol"],
                "side": side,
            }
            self.open_orders = [order]
            self.positions = [{
                "symbol": arguments["symbol"],
                "size": str(qty),
                "positionSide": side,
                "entryPrice": str(self.price),
                "openedAt": (NOW + timedelta(
                    seconds=self.position_offset_seconds)).timestamp(),
            }]
            return {"orderId": order["orderId"],
                    "orderLinkId": order["orderLinkId"]}, None
        if name == "list_open_orders":
            return {"data": list(self.open_orders)}, None
        if name == "list_positions":
            return {"data": list(self.positions)}, None
        if name == "close_position":
            self.close_calls += 1
            if self.fail_close:
                raise TimeoutError("synthetic close timeout")
            self.positions = []
            self.open_orders = []
            return {"closed": True}, None
        raise AssertionError(name)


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


from backend.prop_trading.hyro_strategy_order_bridge import (  # noqa: E402
    HyroExecutionAdapter,
)


def _confirmed_capabilities():
    """Confirmed capabilities so cycle tests exercise the send mechanics.

    The production default stays fail-closed (stop_order=UNSUPPORTED /
    fills_read=UNKNOWN), which is covered by dedicated HIGH-1 tests.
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


class FixturePort:
    def __init__(self, transport, observations):
        self.transport = transport
        self.observations = dict(observations)
        self.mcp = HyroMcpTradingAdapter(
            config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
            transport_factory=lambda _config: transport,
            clock=lambda: NOW,
        )
        self.mcp.start()
        self.execution = HyroExecutionAdapter(
            self.mcp, _identity(), trial_public_id=TRIAL, clock=lambda: NOW,
            capabilities=_confirmed_capabilities(),
        )

    def list_symbols(self):
        return tuple(self.observations)

    def read_account(self):
        challenge, _ = self.transport.call_tool_object(
            "get_challenge", {"challengePublicId": TRIAL},
        )
        metrics, _ = self.transport.call_tool_object(
            "get_stage_metrics", {"stagePublicId": STAGE, "period": "all"},
        )
        positions, _ = self.transport.call_tool_object(
            "list_positions", {"challengePublicId": TRIAL},
        )
        opens, _ = self.transport.call_tool_object(
            "list_open_orders", {"challengePublicId": TRIAL},
        )
        equity = metrics["equityMetrics"]
        views = tuple(
            PositionView(
                symbol=row["symbol"],
                side={"BUY": "BUY", "SELL": "SELL"}.get(
                    str(row.get("positionSide", "")).upper(),
                    str(row.get("positionSide", "")).upper(),
                ),
                size=Decimal(str(row["size"])),
                entry_price=Decimal(str(row["entryPrice"])),
                opened_at=float(row["openedAt"]),
            )
            for row in positions.get("data", [])
        )
        return AccountView(
            complete=True,
            observed_at=NOW,
            equity=Decimal(str(equity.get("equity"))),
            current_loss=Decimal(str(equity.get("currentLoss"))),
            violation_count=len(metrics.get("violations") or []),
            target_active=str(challenge.get("status")).lower() == "active",
            positions=views,
            open_order_count=len(opens.get("data", [])),
        )

    def read_market(self, symbol):
        return self.observations.get(symbol)

    def submit_entry(self, *, symbol, side, quantity, client_order_id,
                     strategy_state, runtime_context):
        intent = ExecutionIntent(
            account_id=self.execution.binding.identity.account_id,
            client_order_id=client_order_id,
            operation=ExecutionOperation.ENTRY,
            instrument_id=symbol,
            side=OrderSide(side),
            order_type=OrderType.MARKET,
            quantity=Decimal(quantity),
            reduce_only=False,
            created_at=NOW,
        )
        result = self.execution.submit_order(
            BoundExecutionRequest(self.execution.binding, intent)
        )
        status = result.result.status.value
        attempted = status in ("SUCCEEDED", "UNKNOWN")
        return type("Submission", (), {
            "status": status,
            "order_link_id": client_order_id,
            "order_attempted": attempted,
            "order_accepted": status == "SUCCEEDED",
            "reason": None if status != "UNKNOWN" else "ORDER_UNKNOWN",
            "venuesymbol": symbol,
        })()

    def close_position(self, symbol):
        try:
            self.transport.call_tool_object(
                "close_position",
                {"challengePublicId": TRIAL, "symbol": symbol},
            )
        except Exception:
            return type("Submission", (), {
                "status": "UNKNOWN", "order_link_id": "close",
                "order_attempted": True, "order_accepted": False,
                "reason": "CLOSE_UNKNOWN", "venuesymbol": symbol,
            })()
        return type("Submission", (), {
            "status": "SUCCEEDED", "order_link_id": "close",
            "order_attempted": True, "order_accepted": True,
            "reason": None, "venuesymbol": symbol,
        })()


def test_full_cycle_selects_ranks_strategy_sizes_sends_exits_and_confirms_flat():
    transport = SyntheticTransport()
    ineligible = _observation(
        "AAAUSDT", "40000", contract=_contract("AAAUSDT", complete=False),
    )
    btc = _observation("BTCUSDT", "40000")
    ports = FixturePort(transport, {"BTCUSDT": btc, "AAAUSDT": ineligible})

    report = run_strategy_cycle(
        ports=ports,
        observations=[ineligible, btc],
        now=NOW,
        policy=POLICY,
    )

    assert report.status == CYCLE_COMPLETED, report.to_dict()
    assert report.symbol == "BTCUSDT"
    assert report.side == "BUY"
    assert report.quantity == Decimal("0.002")
    assert report.flat is True
    assert report.mutations == {"place": 1, "cancel": 0, "close": 1}
    assert report.exit is not None and report.exit.decision == "EXIT"
    assert len(transport.count("place_order")) == 1
    assert len(transport.count("close_position")) == 1
    placed = transport.count("place_order")[0][1]
    assert placed["symbol"] == "BTCUSDT"
    assert placed["qty"] == "0.002"
    # The first-ranked candidate is market-visible but execution-ineligible.
    assert report.selection.market_eligible_symbols[0] == "AAAUSDT"
    assert report.selection.selected_symbol == "BTCUSDT"


def test_no_trade_signal_never_sends_and_is_a_normal_cycle():
    transport = SyntheticTransport()
    btc = _observation("BTCUSDT", "40000", features=_no_trade_features())
    ports = FixturePort(transport, {"BTCUSDT": btc})

    report = run_strategy_cycle(
        ports=ports, observations=[btc], now=NOW, policy=POLICY,
    )

    assert report.status == CYCLE_NO_TRADE
    assert report.signal.action == SIGNAL_NO_TRADE
    assert report.mutations["place"] == 0
    assert transport.count("place_order") == []
    assert transport.mutations() == set()


def test_no_executable_symbol_never_sends():
    transport = SyntheticTransport()
    broken = _observation(
        "ETHUSDT", "2500", contract=_contract("ETHUSDT", complete=False),
    )
    ports = FixturePort(transport, {"ETHUSDT": broken})

    report = run_strategy_cycle(
        ports=ports, observations=[broken], now=NOW, policy=POLICY,
    )

    assert report.status == CYCLE_NO_EXECUTABLE_SYMBOL
    assert report.mutations["place"] == 0
    assert transport.count("place_order") == []


def test_ranked_fallback_skips_ineligible_top_candidate():
    better_but_ineligible = _observation(
        "AAAUSDT", "40000", contract=_contract("AAAUSDT", complete=False),
    )
    eligible = _observation("BTCUSDT", "40000")
    selection = select_executable_candidates(
        [better_but_ineligible, eligible],
        now=NOW,
        requested_leverage=Decimal("1"),
    )
    assert selection.market_eligible_symbols[0] == "AAAUSDT"
    assert selection.status == "SELECTED"
    assert selection.selected_symbol == "BTCUSDT"
    assert "AAAUSDT" in selection.execution_rejections


def test_mm_rejects_when_instrument_minimum_cannot_fit_the_loss_budget():
    transport = SyntheticTransport()
    btc = _observation(
        "BTCUSDT", "40000",
        contract=_contract("BTCUSDT", min_qty="1", max_qty="10"),
    )
    ports = FixturePort(transport, {"BTCUSDT": btc})
    report = run_strategy_cycle(
        ports=ports, observations=[btc], now=NOW, policy=POLICY,
    )
    assert report.status == CYCLE_NO_VALID_QUANTITY
    assert report.sizing is not None and report.sizing.allowed is False
    assert transport.count("place_order") == []


def test_stale_missing_and_venue_mismatch_are_not_executable():
    stale = _observation(
        "BTCUSDT", "40000", observed_at=NOW - timedelta(seconds=60),
    )
    assert select_executable_candidates(
        [stale], now=NOW, requested_leverage=Decimal("1"),
    ).status == "NO_RANKABLE_MARKET"

    mismatched = _observation(
        "BTCUSDT", "40000", contract=_contract("BTCUSDT", venue="KUCOIN_FUTURES"),
    )
    selection = select_executable_candidates(
        [mismatched], now=NOW, requested_leverage=Decimal("1"),
    )
    assert selection.status == "NO_EXECUTABLE_SYMBOL"
    assert "EXECUTION_VENUE_MISMATCH" in selection.execution_rejections["BTCUSDT"]
    signal = evaluate_strategy_signal(selection.selected, now=NOW)
    assert signal.action == SIGNAL_NO_TRADE


def test_symbol_change_invalidates_signal_but_never_abandons_open_position():
    changed, reason = invalidate_on_symbol_change(
        previous_symbol="BTCUSDT", new_symbol="ETHUSDT", position_open=False,
    )
    assert changed is True
    assert reason == "SYMBOL_CHANGED_SIGNAL_INVALIDATED"

    changed, reason = invalidate_on_symbol_change(
        previous_symbol="BTCUSDT", new_symbol="ETHUSDT", position_open=True,
    )
    assert changed is False
    assert reason == "SYMBOL_CHANGE_BLOCKED_POSITION_OPEN"


def test_unknown_send_is_not_resent_and_blocks_next_cycle():
    transport = SyntheticTransport()
    transport.fail_place = True
    btc = _observation("BTCUSDT", "40000")
    ports = FixturePort(transport, {"BTCUSDT": btc})

    report = run_strategy_cycle(
        ports=ports, observations=[btc], now=NOW, policy=POLICY,
    )
    assert report.status == CYCLE_UNKNOWN
    assert report.mutations["place"] == 1
    assert len(transport.count("place_order")) == 1

    allowed, reason = can_start_next_cycle(
        loss={"unknown": False, "remainingUsdt": "1"},
        pending_cycle=True,
        cycles_attempted=1,
        max_cycles=3,
        now=NOW,
        deadline_at=NOW + timedelta(minutes=5),
        max_monitor_seconds=30,
    )
    assert allowed is False
    assert reason == "HYRO_SESSION_PENDING_CYCLE"


def test_close_unknown_keeps_position_and_blocks_flat_claim():
    transport = SyntheticTransport()
    transport.fail_close = True
    btc = _observation("BTCUSDT", "40000")
    ports = FixturePort(transport, {"BTCUSDT": btc})

    report = run_strategy_cycle(
        ports=ports, observations=[btc], now=NOW, policy=POLICY,
    )
    assert report.status == CYCLE_UNKNOWN
    assert report.flat in (None, False)
    assert transport.close_calls == 1
    assert transport.positions  # residual position is never reported flat
    allowed, reason = can_start_next_cycle(
        loss={"unknown": True, "remainingUsdt": None},
        pending_cycle=True,
        cycles_attempted=1,
        max_cycles=3,
        now=NOW,
        deadline_at=NOW + timedelta(minutes=5),
        max_monitor_seconds=30,
    )
    assert allowed is False


def test_open_pending_order_blocks_new_entry():
    transport = SyntheticTransport()
    btc = _observation("BTCUSDT", "40000")
    ports = FixturePort(transport, {"BTCUSDT": btc})
    original = ports.read_account

    def with_pending():
        view = original()
        view.open_order_count = 1
        return view

    ports.read_account = with_pending
    report = run_strategy_cycle(
        ports=ports, observations=[btc], now=NOW, policy=POLICY,
    )
    assert report.status == CYCLE_BLOCKED
    assert report.reason == "OPEN_ORDERS_PRESENT"
    assert transport.count("place_order") == []


def test_exit_hold_keeps_position_without_close():
    transport = SyntheticTransport(position_offset_seconds=0)
    btc = _observation("BTCUSDT", "40000")
    ports = FixturePort(transport, {"BTCUSDT": btc})

    # Enter, and the immediate exit evaluation holds (no min-hold decay yet).
    report = run_strategy_cycle(
        ports=ports, observations=[btc], now=NOW, policy=POLICY,
    )
    assert report.status == CYCLE_HELD
    assert report.exit.decision == "HOLD"
    assert transport.close_calls == 0
    assert len(transport.count("place_order")) == 1


def test_short_signal_is_decided_by_the_real_strategy():
    btc = _observation("BTCUSDT", "40000", features=_short_features())
    signal = evaluate_strategy_signal(btc, now=NOW)
    assert signal.action == SIGNAL_SHORT
    assert signal.side == "SELL"
    decision = plan_entry_decision(
        [btc], account=_account(), now=NOW, policy=POLICY,
    )
    assert decision.status == DECISION_ENTER
    assert decision.side == "SELL"


def test_loss_budget_accounting_is_never_zero_filled():
    loss = {"budgetUsdt": "1", "remainingUsdt": "1", "unknown": False}
    updated = apply_cycle_result_to_budget(
        loss, net_pnl=Decimal("-0.4"), complete=True,
        cycle_id="c1", budget_usdt=Decimal("1"),
    )
    assert updated["unknown"] is False
    assert Decimal(updated["remainingUsdt"]) == Decimal("0.6")

    unknown = apply_cycle_result_to_budget(
        loss, net_pnl=None, complete=False,
        cycle_id="c2", budget_usdt=Decimal("1"),
    )
    assert unknown["unknown"] is True
    assert unknown["remainingUsdt"] is None
    allowed, reason = can_start_next_cycle(
        loss=unknown, pending_cycle=False, cycles_attempted=1, max_cycles=3,
        now=NOW, deadline_at=NOW + timedelta(minutes=5), max_monitor_seconds=30,
    )
    assert allowed is False
    assert reason == "HYRO_SESSION_LOSS_BUDGET_UNKNOWN"


def test_position_exit_detects_symbol_mismatch_as_unknown():
    transport = SyntheticTransport()
    btc = _observation("BTCUSDT", "40000")
    ports = FixturePort(transport, {"BTCUSDT": btc})
    from backend.prop_trading.hyro_market_strategy_cycle import (
        evaluate_position_exit,
    )
    view = evaluate_position_exit(
        observation=btc,
        position=PositionView(
            symbol="ETHUSDT", side="BUY", size=Decimal("0.001"),
            entry_price=Decimal("2500"), opened_at=NOW.timestamp(),
        ),
        now=NOW,
    )
    assert view.decision == "UNKNOWN"
    assert view.reason == "SYMBOL_MISMATCH"


def test_reduced_session_budget_blocks_the_next_entry():
    btc = _observation("BTCUSDT", "40000")
    account = _account()
    fresh = plan_entry_decision(
        [btc], account=account, now=NOW, policy=POLICY,
    )
    assert fresh.should_send is True

    updated = apply_cycle_result_to_budget(
        {"budgetUsdt": "1", "remainingUsdt": "1", "unknown": False},
        net_pnl=Decimal("-1.0"), complete=True,
        cycle_id="c1", budget_usdt=Decimal("1"),
    )
    blocked = plan_entry_decision(
        [btc], account=account, now=NOW, policy=POLICY,
        loss_budget_remaining=Decimal(updated["remainingUsdt"]),
    )
    assert blocked.should_send is False
    assert blocked.status == "MM_BLOCK"
    assert blocked.reason == "SESSION_LOSS_BUDGET_EXHAUSTED"


def test_execution_eligibility_is_opt_in_not_a_default():
    """PHASE C: a market row alone never authorizes an executable size.

    The producer carries no authoritative available-margin source, so it must
    not claim capital eligibility.  Equity or balance is deliberately not
    substituted, and the symbol stays ranked but not executable.
    """

    observation = _observation(capital_eligible=False)
    selection = select_executable_candidates(
        [observation], now=NOW, requested_leverage=Decimal("1"),
    )
    assert selection.market_eligible_symbols == ("BTCUSDT",)
    assert selection.execution_eligible_symbols == ()
    assert selection.selected_symbol is None
    assert selection.status == "NO_EXECUTABLE_SYMBOL"
    assert "EXECUTION_CAPITAL_INELIGIBLE" in selection.execution_rejections[
        "BTCUSDT"
    ]


def test_an_undecided_observation_is_not_capital_eligible():
    """The dataclass default is False, so forgetting the field fails closed."""

    from backend.prop_trading.hyro_market_strategy_cycle import MarketObservation

    observation = _observation()
    assert isinstance(observation, MarketObservation)
    without_flag = MarketObservation(
        symbol=observation.symbol,
        contract=observation.contract,
        best_bid=observation.best_bid,
        best_ask=observation.best_ask,
        bid_size=observation.bid_size,
        ask_size=observation.ask_size,
        last_price=observation.last_price,
        activity_metric=observation.activity_metric,
        strategy_features=dict(observation.strategy_features),
        runtime_context=dict(observation.runtime_context),
        parameter_authority=None,
        observed_at=observation.observed_at,
        venue=observation.venue,
        feature_source=observation.feature_source,
        sequence=observation.sequence,
    )
    assert without_flag.capital_eligible is False
