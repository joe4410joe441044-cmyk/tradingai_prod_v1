"""Surviving-logic acceptance for Market Selection -> Microstrategy -> MM -> Hyro.

Restored during DC-PRES recovery from ``tests/test_hyro_market_strategy_cycle.py``
(735 lines at production commit 747a95b).  Byte-for-byte the original helper
block and the original six test bodies.

Scope note
----------
The original module also exercised the Hyro *send* path through
``HyroMcpTradingAdapter`` (``backend.execution.hyro_mcp_trading_adapter``) and
``HyroExecutionAdapter`` (``backend.prop_trading.hyro_strategy_order_bridge``).
The recovery candidate removes those modules by design - they are the external
execution-authority surface - so those cases cannot be restored without
reintroducing the surface the recovery exists to eliminate.  Everything the
still-live ``backend.prop_trading.hyro_market_strategy_cycle`` module decides on
its own is restored here.

Test-only: no runtime code was changed to make this file pass.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

from backend.prop_trading.hyro_market_strategy_cycle import (
    DECISION_ENTER,
    SIGNAL_NO_TRADE,
    SIGNAL_SHORT,
    AccountView,
    InstrumentContract,
    MarketObservation,
    apply_cycle_result_to_budget,
    can_start_next_cycle,
    evaluate_strategy_signal,
    invalidate_on_symbol_change,
    plan_entry_decision,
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
