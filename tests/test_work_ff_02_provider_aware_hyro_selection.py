"""Work FF-02 provider-aware Hyro market selection — offline acceptance.

All data is synthetic.  No exchange, MCP, credential, order or network call is
performed.  Synthetic Hyro symbols are explicitly labelled and are NOT claims of
officially confirmed HyroTrader tradable instruments.
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from backend.accounts.models import (
    ACCOUNT_IDENTITY_SCHEMA_VERSION,
    AccountId,
    AccountIdentity,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.auto_market_selection.dashboard_status import (
    build_auto_market_selection_status,
)
from backend.auto_market_selection.provider_selection import (
    ProviderSelectionContext,
    ProviderSelectionInput,
    ProviderSelectionRegistry,
    ProviderSelectionStatus,
    build_market_data_compatibility,
    select_provider_market,
    selection_is_current,
)
from backend.auto_market_selection.provider_universe import (
    HYRO_PROVIDER,
    ProviderInstrument,
    ProviderUniverseSnapshot,
    QuantityUnit,
    UniverseCompleteness,
    provider_identity,
)
from backend.market.kucoin_futures_public import FuturesTicker
from backend.auto_market_selection.market_scanner import TickerSnapshot
from backend.money_management.capital_eligibility import (
    build_capital_eligibility_contract,
)
from backend.prop_trading.contracts import (
    PROP_RULE_EVALUATION_SCHEMA_VERSION,
    EvaluationState,
    FreshnessState,
    PropRuleEvaluation,
    RuleOperation,
    RuleResult,
)


NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
D = Decimal
HYRO_VENUE = "BYBIT_DEMO"
HYRO_MD_VENUE = "BYBIT_DEMO_PUBLIC"
KUCOIN_MD_VENUE = "KUCOIN_FUTURES_PUBLIC"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def hyro_account(*, phase=PropPhase.CHALLENGE, revision=1):
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.BYBIT_DEMO,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=revision,
        created_at=NOW,
        updated_at=NOW,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=phase,
    )


def kucoin_account():
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.NORMAL,
        execution_mode=ExecutionMode.LIVE,
        execution_venue=ExecutionVenue.KUCOIN_FUTURES,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
    )


def hyro_instrument(symbol="BTCUSDT", **changes):
    base = symbol[:-4] if symbol.endswith("USDT") else symbol
    value = ProviderInstrument(
        symbol=symbol,
        exchange_symbol=symbol,
        quantity_unit=QuantityUnit.BASE_ASSET,
        trading_status="Trading",
        category="linear",
        contract_type="LinearPerpetual",
        account_eligible=True,
        quantity_step=D("0.001"),
        minimum_quantity=D("0.001"),
        maximum_quantity=D("100"),
        maximum_market_quantity=D("50"),
        tick_size=D("0.1"),
        minimum_notional=D("5"),
        base_asset=base,
        quote_asset="USDT",
        settle_asset="USDT",
        contract_multiplier=None,
        maximum_leverage=D("10"),
        taker_fee=D("0.0006"),
        last_price=D("60000"),
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
    )
    return replace(value, **changes)


def kucoin_instrument(**changes):
    value = ProviderInstrument(
        symbol="BTCUSDT",
        exchange_symbol="XBTUSDTM",
        quantity_unit=QuantityUnit.CONTRACT,
        trading_status="Open",
        category="FFWCSX",
        contract_type="FFWCSX",
        account_eligible=True,
        quantity_step=D("1"),
        minimum_quantity=D("1"),
        maximum_quantity=D("100000"),
        tick_size=D("0.1"),
        minimum_notional=D("5"),
        base_asset="XBT",
        quote_asset="USDT",
        settle_asset="USDT",
        contract_multiplier=D("0.001"),
        maximum_leverage=D("100"),
        taker_fee=D("0.0006"),
        last_price=D("60000"),
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
    )
    return replace(value, **changes)


def universe(account, instruments, *, provider=None, venue=HYRO_VENUE,
             stage="CHALLENGE", rule_revision=3, revision="rev-1",
             completeness=UniverseCompleteness.FULL, freshness="FRESH",
             evaluated_at=NOW):
    return ProviderUniverseSnapshot(
        provider=provider or provider_identity(account),
        execution_venue=venue,
        account_id=account.account_id,
        stage=stage,
        rule_revision=rule_revision,
        universe_revision=revision,
        acquired_at=evaluated_at,
        evaluated_at=evaluated_at,
        freshness=freshness,
        provenance="SYNTHETIC_FIXTURE",
        completeness=completeness,
        instruments=tuple(instruments),
    )


def ticker(symbol="BTCUSDT", *, bid=D("60000"), ask=D("60001"),
           bid_size=D("2"), ask_size=D("2"), at=NOW, venue_symbol=None):
    return FuturesTicker(
        exchange_symbol=venue_symbol or symbol,
        last_price=(bid + ask) / D("2"),
        best_bid=bid,
        best_ask=ask,
        bid_size=bid_size,
        ask_size=ask_size,
        volume_activity=D("1000"),
        timestamp=None,
    )


def ticker_snapshot(*tickers, evaluated_at=NOW, freshness="FRESH"):
    return TickerSnapshot(tickers=tuple(tickers), evaluated_at=evaluated_at,
                          freshness=freshness)


def capital(*, equity=D("1000"), entry_allowed=True, fresh=True,
            evaluated_at=NOW, risk_percent=D("0.5")):
    return build_capital_eligibility_contract(
        equity=equity,
        available_capital=equity,
        capital_basis=equity,
        risk_budget=equity * risk_percent / D("100"),
        max_position_notional=equity,
        total_exposure_percent=D("100"),
        single_symbol_exposure_percent=D("100"),
        open_exposure=D("0"),
        position_count=0,
        pending_order_count=0,
        mm_regime="NORMAL",
        policy_version="work-ff-02/test-v1",
        evaluated_at=evaluated_at,
        authority_fresh=fresh,
        execution_entry_allowed=entry_allowed,
        capital_source="EXTERNAL_SIMULATION",
        input_authority="ACCOUNT_OBSERVATION",
    )


def compatibility(symbol, *, venue=HYRO_MD_VENUE, at=NOW, **flags):
    return build_market_data_compatibility(
        symbol=symbol,
        market_data_venue=venue,
        observed_at=at,
        provenance="SYNTHETIC_FIXTURE",
        now=NOW,
        max_age_seconds=60,
        quantity_unit=QuantityUnit.BASE_ASSET.value,
        price_unit="QUOTE",
        **flags,
    )


def prop_evaluation(account, *, entry_allowed=True, revision=3,
                    operation=RuleOperation.ENTRY,
                    freshness=FreshnessState.FRESH, evaluated_at=NOW):
    if entry_allowed:
        overall = EvaluationState.PASS
        results = (RuleResult("DAILY_LOSS", EvaluationState.PASS, "percent", None, None, None, None),)
        blocking = ()
        unknown = ()
    else:
        overall = EvaluationState.BLOCK
        results = (RuleResult("DAILY_LOSS", EvaluationState.BLOCK, "percent", D("6"), D("5"), D("-1"), "DAILY_LOSS_EXCEEDED"),)
        blocking = ("DAILY_LOSS",)
        unknown = ()
    return PropRuleEvaluation(
        schema_version=PROP_RULE_EVALUATION_SCHEMA_VERSION,
        evaluation_id="eval-1",
        account_id=account.account_id,
        rule_set_id="hyro-synthetic",
        rule_set_revision=revision,
        observation_id="obs-1",
        evaluated_at=evaluated_at,
        operation=operation,
        overall_state=overall,
        entry_allowed=entry_allowed if operation is RuleOperation.ENTRY and freshness is FreshnessState.FRESH else None,
        rule_results=results,
        blocking_rule_codes=blocking,
        unknown_rule_codes=unknown,
        warnings=(),
        freshness_state=freshness,
        calculation_version="work-ff-02/test-v1",
    )


def hyro_request(account=None, *, instruments=None, tickers=None, compat=None,
                 capital_contract=None, prop=None, venue=HYRO_VENUE,
                 md_venue=HYRO_MD_VENUE, stage="CHALLENGE", rule_revision=3,
                 completeness=UniverseCompleteness.FULL, freshness="FRESH",
                 universe_at=NOW, evaluated_at=NOW, excluded=()):
    account = account or hyro_account()
    instruments = instruments or [hyro_instrument()]
    tickers = tickers if tickers is not None else [ticker()]
    compat = compat if compat is not None else {
        item.symbol: compatibility(item.symbol, venue=md_venue) for item in instruments
    }
    return ProviderSelectionInput(
        context=ProviderSelectionContext(
            account_identity=account,
            market_data_venue=md_venue,
            stage=stage,
            rule_revision=rule_revision,
        ),
        universe=universe(
            account, instruments, venue=venue, stage=stage,
            rule_revision=rule_revision, completeness=completeness,
            freshness=freshness, evaluated_at=universe_at,
        ),
        capital=capital_contract or capital(evaluated_at=evaluated_at),
        ticker_snapshot=ticker_snapshot(*tickers, evaluated_at=evaluated_at),
        market_data_compatibility=compat,
        evaluated_at=evaluated_at,
        risk_percent=D("0.5"),
        stop_loss_percent=D("1"),
        effective_cost_percent=D("0.2"),
        effective_leverage=D("1"),
        prop_evaluation=prop if prop is not None else prop_evaluation(account),
        excluded_symbols=tuple(excluded),
    )


# ---------------------------------------------------------------------------
# 1. Existing KuCoin path regression (provider-aware wrapper)
# ---------------------------------------------------------------------------

def test_kucoin_provider_selection_still_selects():
    account = kucoin_account()
    instrument = kucoin_instrument()
    request = ProviderSelectionInput(
        context=ProviderSelectionContext(
            account_identity=account,
            market_data_venue=KUCOIN_MD_VENUE,
            stage="NORMAL",
        ),
        universe=universe(
            account, [instrument], provider="KUCOIN_FUTURES",
            venue="KUCOIN_FUTURES", stage="NORMAL", rule_revision=None,
        ),
        capital=capital(),
        ticker_snapshot=ticker_snapshot(
            ticker("XBTUSDTM", venue_symbol="XBTUSDTM")
        ),
        market_data_compatibility={
            "BTCUSDT": compatibility("BTCUSDT", venue=KUCOIN_MD_VENUE),
        },
        evaluated_at=NOW,
        risk_percent=D("0.5"), stop_loss_percent=D("1"),
        effective_cost_percent=D("0.2"), effective_leverage=D("1"),
    )
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "BTCUSDT"
    assert result.provider == "KUCOIN_FUTURES"
    assert result.prop_required is False
    assert result.selected_market_context["quantityUnit"] == "CONTRACT"
    assert result.selected_market_context["contractMultiplier"] == "0.001"
    assert result.analysis_top_symbol == "BTCUSDT"
    assert result.selected_symbol == result.analysis_top_symbol
    assert result.order_authority is False


# ---------------------------------------------------------------------------
# 2-4. Instrument normalization and quantity-unit semantics
# ---------------------------------------------------------------------------

def test_hyro_base_asset_quantity_unit_uses_unit_multiplier():
    instrument = hyro_instrument()
    assert instrument.symbol == "BTCUSDT"
    assert instrument.effective_multiplier == D("1")
    assert instrument.quantity_unit is QuantityUnit.BASE_ASSET
    metadata = instrument.to_market_metadata()
    assert metadata.contract_multiplier == D("1")
    assert metadata.quantity_step == D("0.001")


def test_contract_quantity_requires_multiplier():
    instrument = hyro_instrument(
        quantity_unit=QuantityUnit.CONTRACT, contract_multiplier=None
    )
    codes = instrument.validation_reason_codes()
    assert "CONTRACT_MULTIPLIER_MISSING" in codes
    assert instrument.structurally_usable is False


def test_base_asset_with_nonunit_multiplier_is_inconsistent():
    instrument = hyro_instrument(contract_multiplier=D("2"))
    assert "QUANTITY_UNIT_INCONSISTENT" in instrument.validation_reason_codes()


def test_provider_identity_derived_from_account_identity():
    assert provider_identity(hyro_account()) == HYRO_PROVIDER
    assert provider_identity(kucoin_account()) == "KUCOIN_FUTURES"


# ---------------------------------------------------------------------------
# 5-7. Account and provider isolation
# ---------------------------------------------------------------------------

def test_cross_account_universe_rejected():
    account = hyro_account()
    other = hyro_account()
    request = hyro_request(account)
    # Re-bind the universe to a different account (late/foreign publication).
    request = replace(
        request,
        universe=replace(request.universe, account_id=other.account_id),
    )
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "ACCOUNT_CONTEXT_MISMATCH" in result.reason_codes
    assert result.selected_symbol is None


def test_hyro_accepts_kucoin_market_data_venue():
    # KuCoin is the common market-analysis feed for Work CC.  Using it as the
    # *market-data* venue for a Hyro candidate is permitted; only a KuCoin
    # *execution* fallback is forbidden (the execution venue stays HYRO_MCP /
    # BYBIT_DEMO, never KuCoin — enforced by HYRO_EXECUTION_VENUES).
    account = hyro_account()
    request = hyro_request(account, md_venue="KUCOIN_FUTURES_PUBLIC")
    result = select_provider_market(request)
    assert "HYRO_KUCOIN_FALLBACK_FORBIDDEN" not in result.reason_codes
    assert result.status is not ProviderSelectionStatus.UNAVAILABLE
    assert result.market_data_venue == "KUCOIN_FUTURES_PUBLIC"


def test_cross_account_prop_evaluation_rejected():
    account = hyro_account()
    other = hyro_account()
    request = hyro_request(account, prop=prop_evaluation(other))
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count >= 1
    assert any("PROP_ACCOUNT_CONTEXT_MISMATCH" in item["reasonCodes"]
               for item in result.skipped_candidates)


# ---------------------------------------------------------------------------
# 8 & universe completeness / freshness
# ---------------------------------------------------------------------------

def test_missing_metadata_instrument_is_unevaluated():
    good = hyro_instrument("BTCUSDT")
    broken = hyro_instrument("ETHUSDT", tick_size=None)
    request = hyro_request(instruments=[good, broken])
    result = select_provider_market(request)
    assert result.universe_count == 2
    assert result.evaluated_count == 1
    assert result.unevaluated_count == 1
    assert result.status is ProviderSelectionStatus.SELECTED


def test_stale_universe_is_unavailable():
    request = hyro_request(universe_at=NOW - timedelta(hours=2))
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "UNIVERSE_STALE" in result.reason_codes


def test_unknown_completeness_is_unavailable():
    request = hyro_request(completeness=UniverseCompleteness.UNKNOWN)
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "UNIVERSE_COMPLETENESS_UNKNOWN" in result.reason_codes


@pytest.mark.parametrize("completeness", [
    UniverseCompleteness.FULL, UniverseCompleteness.RESTRICTED,
    UniverseCompleteness.PARTIAL,
])
def test_full_restricted_partial_scope_preserved(completeness):
    request = hyro_request(completeness=completeness)
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.completeness == completeness.value


def test_no_eligible_market_when_all_untradable():
    request = hyro_request(instruments=[hyro_instrument(trading_status="Closed")])
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.NO_ELIGIBLE_MARKET
    assert result.market_eligible_count == 0


# ---------------------------------------------------------------------------
# 9-11. Capital / MM / PROP eligibility
# ---------------------------------------------------------------------------

def test_mm_locked_prevents_selection():
    account = hyro_account()
    request = hyro_request(account, capital_contract=capital(entry_allowed=False))
    result = select_provider_market(request)
    assert result.selected_symbol is None
    assert result.status in {
        ProviderSelectionStatus.NO_RANKABLE_MARKET,
        ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL,
    }
    assert result.execution_outcomes
    assert result.reason_codes != ("NO_RANKABLE_MARKET",)
    assert any(item["reasonCodes"] for item in result.execution_outcomes)


def test_capital_insufficient_min_notional():
    instrument = hyro_instrument(minimum_notional=D("1000000"))
    request = hyro_request(instruments=[instrument])
    result = select_provider_market(request)
    assert result.selected_symbol is None
    assert result.status is not ProviderSelectionStatus.SELECTED


def test_prop_block_prevents_execution():
    account = hyro_account()
    request = hyro_request(account, prop=prop_evaluation(account, entry_allowed=False))
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.prop_eligible is False
    assert "DAILY_LOSS" in result.reason_codes


def test_unknown_prop_authority_fails_closed():
    account = hyro_account()
    request = replace(hyro_request(account), prop_evaluation=None)
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count >= 1
    assert "PROP_AUTHORITY_UNAVAILABLE" in result.reason_codes


def test_stale_prop_authority_fails_closed():
    account = hyro_account()
    stale = PropRuleEvaluation(
        schema_version=PROP_RULE_EVALUATION_SCHEMA_VERSION,
        evaluation_id="eval-stale",
        account_id=account.account_id,
        rule_set_id="hyro-synthetic",
        rule_set_revision=3,
        observation_id="obs-1",
        evaluated_at=NOW,
        operation=RuleOperation.ENTRY,
        overall_state=EvaluationState.UNKNOWN,
        entry_allowed=None,
        rule_results=(RuleResult("DAILY_LOSS", EvaluationState.UNKNOWN, "percent", None, None, None, "STATE_UNKNOWN"),),
        blocking_rule_codes=(),
        unknown_rule_codes=("DAILY_LOSS",),
        warnings=(),
        freshness_state=FreshnessState.STALE,
        calculation_version="work-ff-02/test-v1",
    )
    result = select_provider_market(hyro_request(account, prop=stale))
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count >= 1


# ---------------------------------------------------------------------------
# 12-14. Ranked fallback / no executable
# ---------------------------------------------------------------------------

def _fallback_fixture():
    account = hyro_account()
    top = hyro_instrument("BTCUSDT", account_eligible=False)
    second = hyro_instrument("ETHUSDT")
    tickers = [
        ticker("BTCUSDT", bid=D("60000"), ask=D("60001"), bid_size=D("5"), ask_size=D("5")),
        ticker("ETHUSDT", bid=D("3000"), ask=D("3001"), bid_size=D("1"), ask_size=D("1")),
    ]
    compat = {
        "BTCUSDT": compatibility("BTCUSDT"),
        "ETHUSDT": compatibility("ETHUSDT"),
    }
    return account, [top, second], tickers, compat


def test_ranked_fallback_after_top_account_ineligible():
    account, instruments, tickers, compat = _fallback_fixture()
    request = hyro_request(
        account, instruments=instruments, tickers=tickers, compat=compat
    )
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "ETHUSDT"
    assert result.fallback_applied is True
    assert result.ranked_symbols[0] == "BTCUSDT"
    assert any(item["symbol"] == "BTCUSDT"
               and "ACCOUNT_INSTRUMENT_INELIGIBLE" in item["reasonCodes"]
               for item in result.skipped_candidates)


def test_all_candidates_rejected_returns_no_executable_symbol():
    account = hyro_account()
    instruments = [
        hyro_instrument("BTCUSDT", account_eligible=False),
        hyro_instrument("ETHUSDT", account_eligible=False),
    ]
    tickers = [ticker("BTCUSDT"), ticker("ETHUSDT")]
    compat = {item.symbol: compatibility(item.symbol) for item in instruments}
    result = select_provider_market(
        hyro_request(account, instruments=instruments, tickers=tickers, compat=compat)
    )
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.selected_symbol is None
    assert result.execution_eligible_count == 0


def test_missing_market_data_compatibility_is_unknown():
    request = hyro_request(compat={})
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count == result.evaluated_count
    assert "MARKET_DATA_COMPATIBILITY_UNKNOWN" in result.reason_codes


# ---------------------------------------------------------------------------
# 15. Market-data compatibility rejection
# ---------------------------------------------------------------------------

def test_market_data_venue_mismatch_rejected():
    account = hyro_account()
    compat = {"BTCUSDT": compatibility("BTCUSDT", venue="OTHER_VENUE")}
    result = select_provider_market(hyro_request(account, compat=compat))
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert any("MARKET_DATA_VENUE_MISMATCH" in item["reasonCodes"]
               for item in result.skipped_candidates)


def test_stale_market_data_compatibility_rejected():
    account = hyro_account()
    compat = {"BTCUSDT": compatibility("BTCUSDT", at=NOW - timedelta(minutes=10))}
    result = select_provider_market(hyro_request(account, compat=compat))
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count >= 1


def test_unverified_price_deviation_is_unknown():
    account = hyro_account()
    compat = {"BTCUSDT": compatibility("BTCUSDT", price_deviation_validated=None)}
    result = select_provider_market(hyro_request(account, compat=compat))
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count >= 1


# ---------------------------------------------------------------------------
# 16-17. No order authority / external simulation distinct from REAL
# ---------------------------------------------------------------------------

def test_selection_never_grants_order_authority():
    result = select_provider_market(hyro_request())
    assert result.status is ProviderSelectionStatus.SELECTED
    payload = result.to_dict()
    assert payload["orderAuthority"] is False
    assert payload["orderCreated"] is False
    assert payload["orderSubmitted"] is False
    handoff = result.to_work_cc_handoff()
    assert handoff["orderAuthority"] is False
    assert handoff["requiresExecutionTimeRevalidation"] is True
    assert handoff["requiresMmRevalidation"] is True


def test_hyro_demo_is_external_simulation_not_real():
    account = hyro_account()
    result = select_provider_market(hyro_request(account))
    assert result.provider == HYRO_PROVIDER
    assert result.execution_venue == ExecutionVenue.BYBIT_DEMO.value
    assert account.execution_mode is ExecutionMode.EXTERNAL_SIMULATION
    with pytest.raises(ValueError):
        AccountIdentity(
            schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
            account_id=AccountId.new(),
            account_type=AccountType.NORMAL,
            execution_mode=ExecutionMode.LIVE,
            execution_venue=ExecutionVenue.BYBIT_DEMO,
            lifecycle_state=AccountLifecycleState.REGISTERED,
            revision=1,
            created_at=NOW,
            updated_at=NOW,
        )


# ---------------------------------------------------------------------------
# 18. Observation refresh / context isolation / micro edge / read model
# ---------------------------------------------------------------------------

def test_micro_edge_compatible_selected_context():
    result = select_provider_market(hyro_request())
    context = result.selected_market_context
    assert context["symbol"] == "BTCUSDT"
    assert context["executionVenue"] == HYRO_VENUE
    assert context["marketDataVenue"] == HYRO_MD_VENUE
    assert context["microEdgeCompatible"] is True
    assert result.to_work_cc_handoff()["microEdgeCompatible"] is True


def test_read_model_projection_is_provider_bound():
    account = hyro_account()
    result = select_provider_market(hyro_request(account))
    status = build_auto_market_selection_status(provider_selection=result)
    projected = status["providerSelection"]
    assert projected["provider"] == HYRO_PROVIDER
    assert projected["accountId"] == account.account_id.value
    assert projected["completeness"] == "FULL"
    assert projected["orderAuthority"] is False


def test_registry_rejects_cross_account_and_stale_publication():
    registry = ProviderSelectionRegistry()
    account_a = hyro_account()
    account_b = hyro_account()
    result_a = select_provider_market(hyro_request(account_a))
    result_b = select_provider_market(hyro_request(account_b))
    assert registry.publish(result_a) is True
    assert registry.publish(result_b) is True
    assert registry.current(account_a.account_id) is result_a
    assert registry.current(account_b.account_id) is result_b

    older = replace(result_a, evaluated_at=NOW - timedelta(minutes=5))
    assert registry.publish(older) is False
    assert registry.current(account_a.account_id) is result_a


def test_registry_invalidates_on_context_revision_change():
    registry = ProviderSelectionRegistry()
    account = hyro_account()
    result = select_provider_market(hyro_request(account))
    registry.publish(result)
    assert selection_is_current(result, account_identity=account,
                                stage="CHALLENGE", rule_revision=3,
                                universe_revision="rev-1") is True
    assert selection_is_current(result, account_identity=account,
                                universe_revision="rev-2") is False
    assert registry.invalidate_if_context_changed(
        account.account_id,
        provider=HYRO_PROVIDER,
        stage="CHALLENGE",
        rule_revision=3,
        universe_revision="rev-2",
    ) is True
    assert registry.current(account.account_id) is None


def test_stage_and_rule_revision_mismatch_is_unavailable():
    account = hyro_account(phase=PropPhase.CHALLENGE)
    request = hyro_request(account, stage="FUNDED")
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "STAGE_CONTEXT_MISMATCH" in result.reason_codes


# ---------------------------------------------------------------------------
# Offline end-to-end scenario
# ---------------------------------------------------------------------------

def test_offline_end_to_end_hyro_selection():
    account = hyro_account()
    instruments = [hyro_instrument("BTCUSDT"), hyro_instrument("ETHUSDT")]
    tickers = [
        ticker("BTCUSDT", bid=D("60000"), ask=D("60002"),
               bid_size=D("3"), ask_size=D("3")),
        ticker("ETHUSDT", bid=D("3000"), ask=D("3001"),
               bid_size=D("1"), ask_size=D("1")),
    ]
    compat = {item.symbol: compatibility(item.symbol) for item in instruments}
    request = hyro_request(
        account, instruments=instruments, tickers=tickers, compat=compat
    )
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "BTCUSDT"
    assert result.fallback_applied is False
    assert result.execution_eligible_count == 2
    handoff = result.to_work_cc_handoff()
    assert handoff["selectionStatus"] == "SELECTED"
    assert handoff["selectedSymbol"] == "BTCUSDT"
    assert handoff["orderAuthority"] is False
    assert handoff["requiresOfficialAccountRevalidation"] is True


def test_unknown_account_eligibility_is_analyzed_and_not_executable():
    instrument = hyro_instrument(
        account_eligible=None,
        missing_reason_codes=("ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN",),
    )
    assert instrument.account_eligible is None
    assert instrument.structurally_usable is True
    assert "ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN" in instrument.validation_reason_codes()
    request = hyro_request(instruments=[instrument])
    before = request.universe.instruments[0].account_eligible
    result = select_provider_market(request)
    again = select_provider_market(request)
    assert request.universe.instruments[0].account_eligible is before
    assert result.evaluated_count == 1
    assert result.selected_symbol is None
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.execution_unknown_count == 1
    assert result.analysis_ranked_symbols == ("BTCUSDT",)
    assert result.analysis_ranking_status == "RANKED_CANDIDATES_AVAILABLE"
    assert result.analysis_top_symbol != result.selected_symbol
    assert any(
        "ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN" in item["reasonCodes"]
        for item in result.skipped_candidates
    )
    handoff = result.to_analysis_handoff()
    assert handoff["kind"] == "MARKET_ANALYSIS_ONLY"
    assert handoff["orderAuthority"] is False
    assert handoff["analysisIsExecutionSelection"] is False
    assert handoff["microEdgeInput"]["symbol"] == "BTCUSDT"
    assert handoff["microEdgeInput"]["mustNotBuildExecutionIntent"] is True
    assert handoff["selectedSymbol"] is None
    assert result.analysis_ranked_symbols == again.analysis_ranked_symbols
    assert result.reason_codes == again.reason_codes


def test_false_account_eligibility_stays_rejected_and_analyzable():
    request = hyro_request(instruments=[hyro_instrument(account_eligible=False)])
    result = select_provider_market(request)
    assert result.evaluated_count == 1
    assert result.selected_symbol is None
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.analysis_ranked_symbols == ("BTCUSDT",)
    assert any(
        "ACCOUNT_INSTRUMENT_INELIGIBLE" in item["reasonCodes"]
        for item in result.skipped_candidates
    )
    assert result.order_authority is False


def test_mm_lock_keeps_analysis_rank_without_a_selected_symbol():
    request = hyro_request(capital_contract=capital(entry_allowed=False))
    result = select_provider_market(request)
    assert result.selected_symbol is None
    assert result.ranked_symbols == ()
    assert result.analysis_ranked_symbols == ("BTCUSDT",)
    assert result.analysis_top_symbol == "BTCUSDT"
    assert result.order_authority is False
    assert result.to_analysis_handoff()["selectedSymbol"] is None


def test_stale_or_crossed_book_has_no_analysis_rank():
    stale = replace(
        hyro_request(),
        ticker_snapshot=ticker_snapshot(ticker(), freshness="STALE"),
    )
    stale_result = select_provider_market(stale)
    assert stale_result.market_eligible_count == 0
    assert stale_result.analysis_ranked_symbols == ()
    assert stale_result.analysis_ranking_status == "NO_RANKABLE_MARKET"
    crossed = hyro_request(tickers=[ticker(bid=D("10"), ask=D("9"))])
    crossed_result = select_provider_market(crossed)
    assert crossed_result.market_eligible_count == 0
    assert crossed_result.analysis_ranked_symbols == ()
    assert crossed_result.selected_symbol is None


def test_execution_pass_keeps_analysis_symbol_without_replacing_selection():
    request = hyro_request()
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "BTCUSDT"
    assert "BTCUSDT" in result.analysis_ranked_symbols
    assert result.order_authority is False


def test_two_market_eligible_symbols_keep_ranking_engine_order():
    account, instruments, tickers, compat = _fallback_fixture()
    request = hyro_request(
        account, instruments=instruments, tickers=tickers, compat=compat,
    )
    result = select_provider_market(request)
    assert result.selected_symbol == "ETHUSDT"
    assert result.analysis_ranked_symbols[0] == "BTCUSDT"
    assert result.analysis_ranked_symbols == ("BTCUSDT", "ETHUSDT")
    assert result.analysis_top_symbol != result.selected_symbol
    assert result.ranked_symbols[0] == "BTCUSDT"


def test_pre_scan_structural_reasons_remain_visible():
    broken = hyro_instrument(
        "ETHUSDT",
        tick_size=None,
        missing_reason_codes=("ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN",),
    )
    request = hyro_request(instruments=[broken])
    result = select_provider_market(request)
    assert result.evaluated_count == 0
    assert result.status is ProviderSelectionStatus.NO_ELIGIBLE_MARKET
    assert result.unevaluated_candidates[0]["symbol"] == "ETHUSDT"
    assert "TICK_SIZE_MISSING" in result.unevaluated_candidates[0]["reasonCodes"]
    assert "ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN" not in (
        result.unevaluated_candidates[0]["reasonCodes"]
    )
    assert "NO_ELIGIBLE_MARKET" in result.reason_codes
    assert "TICK_SIZE_MISSING" in result.reason_codes
    assert result.analysis_ranked_symbols == ()


def test_binding_mismatch_still_stops_before_analysis():
    request = hyro_request(universe_at=NOW - timedelta(hours=2))
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "UNIVERSE_STALE" in result.reason_codes
    assert result.analysis_ranking_status == "NOT_RUN"
    assert result.unevaluated_candidates[0]["reasonCodes"] == ["UNIVERSE_STALE"]
    assert result.selected_symbol is None
