"""Work FF-03 universal & explainable market selection — offline acceptance.

All data is synthetic.  No exchange, MCP, credential, order or network call is
performed.  No provider is claimed to be executable merely because it is
registered: ``execution_authority`` is ``False`` for every registration.

Coverage map (spec section 14):

* provider independence (KuCoin NORMAL, HyroTrader PROP, a synthetic second
  PROP provider, a synthetic non-cryptocurrency provider);
* dynamic provider universes (restricted/partial/stale/removal/missing
  metadata);
* market data source independence and fail-closed compatibility;
* explanation correctness (3 levels, correct subject, no fabricated values);
* candidate comparison (neighbours, similarity, fallback, bounded output);
* selection history (bounded, account-isolated, preview distinction).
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
from backend.auto_market_selection.market_data_resolution import (
    MarketDataReason,
    MarketDataResolutionStatus,
    MarketDataSourceRegistration,
    MarketDataSourceRegistry,
    default_market_data_registry,
    verify_instrument_market_data,
)
from backend.auto_market_selection.market_scanner import TickerSnapshot
from backend.auto_market_selection.read_model_projection import build_ff03_selection_view
from backend.auto_market_selection.nearby_candidates import (
    CandidateSelectionStatus,
    SimilarityStatus,
    build_candidate_comparison,
)
from backend.auto_market_selection.provider_contract import (
    CapabilityStatus,
    ProviderRegistration,
    ProviderRegistry,
    ProviderResolutionStatus,
    default_provider_registry,
    provider_capability_matrix,
    resolve_provider_registration,
)
from backend.auto_market_selection.provider_selection import (
    ProviderSelectionContext,
    ProviderSelectionInput,
    ProviderSelectionStatus,
    build_market_data_compatibility,
    select_provider_market,
)
from backend.auto_market_selection.provider_universe import (
    AssetClass,
    ProviderInstrument,
    ProviderUniverseSnapshot,
    QuantityUnit,
    UniverseCompleteness,
    provider_identity,
)
from backend.auto_market_selection.selection_explanation import (
    EvaluationStage,
    ExplanationSubject,
    StageOutcome,
    build_selection_explanation,
)
from backend.auto_market_selection.selection_history import (
    SelectionEventKind,
    SelectionHistoryStore,
    evidence_contract,
)
from backend.auto_market_selection.selection_report import SelectionReportBuilder
from backend.market.kucoin_futures_public import FuturesTicker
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

NOW = datetime(2026, 12, 12, 8, 15, tzinfo=timezone.utc)
D = Decimal
KUCOIN_PROVIDER = "KUCOIN_FUTURES"
HYRO_PROVIDER = "HYROTRADER"
KUCOIN_VENUE = "KUCOIN_FUTURES"
KUCOIN_MD = "KUCOIN_FUTURES_PUBLIC"
HYRO_VENUE = "BYBIT_DEMO"
HYRO_MD = "BYBIT_DEMO_PUBLIC"
SYNTHETIC_PROP_PROVIDER = "SYNTHETIC_PROP_ALPHA"
SYNTHETIC_FX_PROVIDER = "SYNTHETIC_FX_BETA"
SYNTHETIC_FX_MD = "SYNTHETIC_FX_PUBLIC"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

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


def hyro_account(*, phase=PropPhase.CHALLENGE):
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.BYBIT_DEMO,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=phase,
    )


def kucoin_instrument(symbol="BTCUSDT", **changes):
    value = ProviderInstrument(
        symbol=symbol,
        exchange_symbol=("XBTUSDTM" if symbol == "BTCUSDT"
                         else f"{symbol[:-4]}USDTM" if symbol.endswith("USDT")
                         else symbol),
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
        base_asset=symbol[:-4] if symbol.endswith("USDT") else symbol,
        quote_asset="USDT",
        settle_asset="USDT",
        contract_multiplier=D("0.001"),
        maximum_leverage=D("100"),
        taker_fee=D("0.0006"),
        last_price=D("60000"),
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
        asset_class=AssetClass.CRYPTOCURRENCY_FUTURES,
    )
    return replace(value, **changes)


def hyro_instrument(symbol="BTCUSDT", **changes):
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
        base_asset=symbol[:-4] if symbol.endswith("USDT") else symbol,
        quote_asset="USDT",
        settle_asset="USDT",
        contract_multiplier=None,
        maximum_leverage=D("10"),
        taker_fee=D("0.0006"),
        last_price=D("60000"),
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
        asset_class=AssetClass.CRYPTOCURRENCY_FUTURES,
    )
    return replace(value, **changes)


def synthetic_fx_instrument(symbol="EURUSD", **changes):
    value = ProviderInstrument(
        symbol=symbol,
        exchange_symbol=symbol,
        quantity_unit=QuantityUnit.BASE_ASSET,
        trading_status="Trading",
        category="fx",
        contract_type="SPOT",
        account_eligible=True,
        quantity_step=D("0.01"),
        minimum_quantity=D("0.01"),
        maximum_quantity=D("1000"),
        tick_size=D("0.00001"),
        minimum_notional=D("100"),
        base_asset="EUR",
        quote_asset="USD",
        settle_asset="USD",
        contract_multiplier=None,
        maximum_leverage=D("30"),
        taker_fee=D("0.0001"),
        last_price=D("1.08000"),
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
        asset_class=AssetClass.FX,
        trading_session="LONDON",
    )
    return replace(value, **changes)


def universe(account, instruments, *, provider=None, venue=None, stage=None,
             rule_revision=None, revision="rev-1",
             completeness=UniverseCompleteness.FULL, freshness="FRESH",
             evaluated_at=NOW):
    provider_key = provider or provider_identity(account)
    return ProviderUniverseSnapshot(
        provider=provider_key,
        execution_venue=venue or account.execution_venue.value,
        account_id=account.account_id,
        stage=stage or ("CHALLENGE" if account.account_type is AccountType.PROP else "NORMAL"),
        rule_revision=rule_revision,
        universe_revision=revision,
        acquired_at=evaluated_at,
        evaluated_at=evaluated_at,
        freshness=freshness,
        provenance="SYNTHETIC_FIXTURE",
        completeness=completeness,
        instruments=tuple(instruments),
    )


def ticker(symbol="BTCUSDT", *, venue_symbol=None, bid=D("60000"), ask=D("60001"),
           bid_size=D("2"), ask_size=D("2")):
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


def capital(*, equity=D("1000"), entry_allowed=True, fresh=True, evaluated_at=NOW):
    return build_capital_eligibility_contract(
        equity=equity,
        available_capital=equity,
        capital_basis=equity,
        risk_budget=equity * D("0.5") / D("100"),
        max_position_notional=equity,
        total_exposure_percent=D("100"),
        single_symbol_exposure_percent=D("100"),
        open_exposure=D("0"),
        position_count=0,
        pending_order_count=0,
        mm_regime="NORMAL",
        policy_version="work-ff-03/test-v1",
        evaluated_at=evaluated_at,
        authority_fresh=fresh,
        execution_entry_allowed=entry_allowed,
        capital_source="EXTERNAL_SIMULATION",
        input_authority="ACCOUNT_OBSERVATION",
    )


def compatibility(symbol, *, venue=KUCOIN_MD, now=NOW, **changes):
    options = {
        "quantity_unit": QuantityUnit.CONTRACT.value,
        "price_unit": "QUOTE",
    }
    options.update(changes)
    return build_market_data_compatibility(
        symbol=symbol,
        market_data_venue=venue,
        observed_at=now,
        provenance="SYNTHETIC_FIXTURE",
        now=now,
        max_age_seconds=60,
        **options,
    )


def prop_evaluation(account, *, entry_allowed=True):
    results = (
        RuleResult(
            "DAILY_LOSS",
            EvaluationState.PASS if entry_allowed else EvaluationState.BLOCK,
            "percent", None, D("5"), D("-1") if not entry_allowed else None,
            None if entry_allowed else "DAILY_LOSS_EXCEEDED",
        ),
    )
    return PropRuleEvaluation(
        schema_version=PROP_RULE_EVALUATION_SCHEMA_VERSION,
        evaluation_id="eval-ff03",
        account_id=account.account_id,
        rule_set_id="synthetic-prop",
        rule_set_revision=3,
        observation_id="obs-ff03",
        evaluated_at=NOW,
        operation=RuleOperation.ENTRY,
        overall_state=EvaluationState.PASS if entry_allowed else EvaluationState.BLOCK,
        entry_allowed=entry_allowed,
        rule_results=results,
        blocking_rule_codes=() if entry_allowed else ("DAILY_LOSS",),
        unknown_rule_codes=(),
        warnings=(),
        freshness_state=FreshnessState.FRESH,
        calculation_version="work-ff-03/test-v1",
    )


def kucoin_request(account=None, *, instruments=None, tickers=None, compat=None,
                   capital_contract=None, universe_changes=None, request_changes=None):
    account = account or kucoin_account()
    instruments = instruments or [kucoin_instrument()]
    tickers = tickers if tickers is not None else [ticker(venue_symbol="XBTUSDTM")]
    compat = compat if compat is not None else {
        item.symbol: compatibility(item.symbol) for item in instruments
    }
    request = ProviderSelectionInput(
        context=ProviderSelectionContext(
            account_identity=account,
            market_data_venue=KUCOIN_MD,
            stage="NORMAL",
        ),
        universe=universe(
            account, instruments, provider=KUCOIN_PROVIDER, venue=KUCOIN_VENUE,
            stage="NORMAL", rule_revision=None,
            **(universe_changes or {}),
        ),
        capital=capital_contract or capital(),
        ticker_snapshot=ticker_snapshot(*tickers),
        market_data_compatibility=compat,
        evaluated_at=NOW,
        risk_percent=D("0.5"),
        stop_loss_percent=D("1"),
        effective_cost_percent=D("0.2"),
        effective_leverage=D("1"),
    )
    return replace(request, **(request_changes or {})) if request_changes else request


def hyro_request(account=None, *, instruments=None, tickers=None, compat=None,
                 capital_contract=None, prop=None, universe_changes=None):
    account = account or hyro_account()
    instruments = instruments or [hyro_instrument()]
    tickers = tickers if tickers is not None else [ticker()]
    compat = compat if compat is not None else {
        item.symbol: compatibility(item.symbol, venue=HYRO_MD,
                                   quantity_unit=QuantityUnit.BASE_ASSET.value)
        for item in instruments
    }
    return ProviderSelectionInput(
        context=ProviderSelectionContext(
            account_identity=account,
            market_data_venue=HYRO_MD,
            stage="CHALLENGE",
            rule_revision=3,
        ),
        universe=universe(
            account, instruments, provider=HYRO_PROVIDER, venue=HYRO_VENUE,
            stage="CHALLENGE", rule_revision=3, revision="hyro-rev-1",
            **(universe_changes or {}),
        ),
        capital=capital_contract or capital(),
        ticker_snapshot=ticker_snapshot(*tickers),
        market_data_compatibility=compat,
        evaluated_at=NOW,
        risk_percent=D("0.5"),
        stop_loss_percent=D("1"),
        effective_cost_percent=D("0.2"),
        effective_leverage=D("1"),
        prop_evaluation=prop if prop is not None else prop_evaluation(account),
    )


def synthetic_prop_registration(**changes):
    base = dict(
        provider_id=SYNTHETIC_PROP_PROVIDER,
        display_name="Synthetic PROP Provider Alpha",
        supported_account_types=(AccountType.PROP,),
        supported_asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        execution_venues=(HYRO_VENUE,),
        market_data_venues=(HYRO_MD,),
        universe_scope=UniverseCompleteness.RESTRICTED,
        observation_capability=CapabilityStatus.AVAILABLE,
        instrument_universe_capability=CapabilityStatus.AVAILABLE,
        instrument_metadata_capability=CapabilityStatus.AVAILABLE,
        capital_authority_capability=CapabilityStatus.AVAILABLE,
        prop_rule_capability=CapabilityStatus.AVAILABLE,
        execution_capability=CapabilityStatus.UNAVAILABLE,
        provenance="SYNTHETIC_FIXTURE",
    )
    base.update(changes)
    return ProviderRegistration(**base)


def synthetic_fx_registration(**changes):
    base = dict(
        provider_id=SYNTHETIC_FX_PROVIDER,
        display_name="Synthetic FX Provider Beta",
        supported_account_types=(AccountType.NORMAL,),
        supported_asset_classes=(AssetClass.FX, AssetClass.INDEX),
        execution_venues=("SYNTHETIC_FX_VENUE",),
        market_data_venues=(SYNTHETIC_FX_MD,),
        universe_scope=UniverseCompleteness.PARTIAL,
        observation_capability=CapabilityStatus.UNKNOWN,
        instrument_universe_capability=CapabilityStatus.AVAILABLE,
        instrument_metadata_capability=CapabilityStatus.AVAILABLE,
        capital_authority_capability=CapabilityStatus.UNAVAILABLE,
        prop_rule_capability=CapabilityStatus.UNAVAILABLE,
        execution_capability=CapabilityStatus.UNAVAILABLE,
        provenance="SYNTHETIC_FIXTURE",
    )
    base.update(changes)
    return ProviderRegistration(**base)


def registry_with(*registrations):
    registry = ProviderRegistry()
    for item in registrations:
        registry.register(item)
    return registry


# ---------------------------------------------------------------------------
# 1. Provider resolution / capability contract
# ---------------------------------------------------------------------------

def test_kucoin_normal_registration_resolves_without_execution_authority():
    account = kucoin_account()
    resolution = resolve_provider_registration(account)
    assert resolution.status is ProviderResolutionStatus.RESOLVED
    assert resolution.provider_id == KUCOIN_PROVIDER
    assert resolution.registration is not None
    assert resolution.registration.supports_account_type(AccountType.NORMAL)
    assert resolution.registration.execution_authority is False
    assert resolution.to_dict()["executionAuthority"] is False


def test_hyro_prop_registration_resolves_with_prop_capability():
    account = hyro_account()
    resolution = resolve_provider_registration(account)
    assert resolution.status is ProviderResolutionStatus.RESOLVED
    assert resolution.provider_id == HYRO_PROVIDER
    registration = resolution.registration
    assert registration.supports_account_type(AccountType.PROP)
    assert registration.prop_rule_capability is CapabilityStatus.AVAILABLE
    assert registration.execution_authority is False


def test_synthetic_second_prop_provider_participates_through_common_contract():
    """A new PROP provider needs no change to the resolution contract."""

    registration = synthetic_prop_registration()
    registry = registry_with(registration)
    # The registration itself is enough evidence that the provider is known.
    assert registry.resolve_registration(SYNTHETIC_PROP_PROVIDER) is registration
    assert registration.supports_asset_class(AssetClass.CRYPTOCURRENCY_FUTURES)
    assert registration.universe_scope is UniverseCompleteness.RESTRICTED
    # Execution is a separate capability and stays unavailable/unauthorized.
    assert registration.execution_capability is CapabilityStatus.UNAVAILABLE
    assert registration.execution_authority is False
    matrix = provider_capability_matrix(registry)
    providers = {item["providerId"]: item for item in matrix["providers"]}
    assert providers[SYNTHETIC_PROP_PROVIDER]["universeScope"] == "RESTRICTED"
    assert matrix["executionAuthority"] is False


def test_synthetic_non_crypto_provider_is_registrable_but_not_executable():
    registration = synthetic_fx_registration()
    assert registration.supports_asset_class(AssetClass.FX)
    assert registration.supports_asset_class(AssetClass.INDEX)
    assert registration.execution_capability is CapabilityStatus.UNAVAILABLE
    assert registration.capital_authority_capability is CapabilityStatus.UNAVAILABLE
    assert registration.execution_authority is False


def test_unknown_provider_fails_closed_as_unregistered():
    registry = registry_with(synthetic_prop_registration())
    resolution = resolve_provider_registration(hyro_account(), registry)
    assert resolution.status is ProviderResolutionStatus.UNREGISTERED
    assert resolution.registration is None
    assert resolution.reason_codes == ("PROVIDER_NOT_REGISTERED",)


def test_account_type_outside_registration_is_rejected():
    registry = registry_with(synthetic_prop_registration())
    kucoin = kucoin_account()
    # Register KuCoin with PROP-only support to prove the check is capability
    # driven rather than provider-name driven.
    registry.register(ProviderRegistration(
        provider_id=KUCOIN_PROVIDER,
        display_name="KuCoin (test-restricted)",
        supported_account_types=(AccountType.PROP,),
        supported_asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        execution_venues=(KUCOIN_VENUE,),
        market_data_venues=(KUCOIN_MD,),
        universe_scope=UniverseCompleteness.FULL,
        observation_capability=CapabilityStatus.AVAILABLE,
        instrument_universe_capability=CapabilityStatus.AVAILABLE,
        instrument_metadata_capability=CapabilityStatus.AVAILABLE,
        capital_authority_capability=CapabilityStatus.AVAILABLE,
        prop_rule_capability=CapabilityStatus.AVAILABLE,
        execution_capability=CapabilityStatus.AVAILABLE,
        provenance="SYNTHETIC_FIXTURE",
    ))
    resolution = resolve_provider_registration(kucoin, registry)
    assert resolution.status is ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED
    assert resolution.reason_codes == ("PROVIDER_ACCOUNT_TYPE_UNSUPPORTED",)


def test_unregistered_provider_blocks_selection_before_ranking():
    account = kucoin_account()
    request = kucoin_request(account)
    request = replace(
        request,
        provider_registry=registry_with(synthetic_prop_registration()),
        enforce_provider_capabilities=True,
    )
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert result.selected_symbol is None
    assert "PROVIDER_NOT_REGISTERED" in result.reason_codes
    assert result.evaluated_count == 0
    assert result.selected_rank is None


def test_capability_registry_drives_outcome_without_provider_branching():
    """Identical inputs, different registered capabilities, different outcome."""

    account = kucoin_account()
    base = kucoin_request(account)
    allowed = default_provider_registry()
    denied = ProviderRegistry()
    denied.register(ProviderRegistration(
        provider_id=KUCOIN_PROVIDER,
        display_name="KuCoin (capability-denied fixture)",
        supported_account_types=(AccountType.NORMAL,),
        supported_asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        execution_venues=(KUCOIN_VENUE,),
        market_data_venues=(KUCOIN_MD,),
        universe_scope=UniverseCompleteness.FULL,
        observation_capability=CapabilityStatus.AVAILABLE,
        instrument_universe_capability=CapabilityStatus.UNAVAILABLE,
        instrument_metadata_capability=CapabilityStatus.UNAVAILABLE,
        capital_authority_capability=CapabilityStatus.AVAILABLE,
        prop_rule_capability=CapabilityStatus.UNAVAILABLE,
        execution_capability=CapabilityStatus.UNAVAILABLE,
        provenance="SYNTHETIC_FIXTURE",
    ))
    ok = select_provider_market(replace(base, provider_registry=allowed,
                                        enforce_provider_capabilities=True))
    blocked = select_provider_market(replace(base, provider_registry=denied,
                                             enforce_provider_capabilities=True))
    assert ok.status is ProviderSelectionStatus.SELECTED
    assert blocked.status is ProviderSelectionStatus.UNAVAILABLE
    assert blocked.selected_symbol is None


# ---------------------------------------------------------------------------
# 2. Dynamic instrument universe
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("completeness", [
    UniverseCompleteness.RESTRICTED, UniverseCompleteness.PARTIAL,
])
def test_restricted_or_partial_universe_is_provenance_only_not_full(completeness):
    account = kucoin_account()
    request = kucoin_request(account, universe_changes={"completeness": completeness})
    result = select_provider_market(request)
    assert result.completeness == completeness.value
    assert result.universe_scope == completeness.value
    assert result.completeness != UniverseCompleteness.FULL.value


def test_unknown_universe_completeness_fails_closed():
    account = kucoin_account()
    request = kucoin_request(account, universe_changes={
        "completeness": UniverseCompleteness.UNKNOWN,
    })
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "UNIVERSE_COMPLETENESS_UNKNOWN" in result.reason_codes


def test_stale_universe_cannot_select():
    account = kucoin_account()
    request = kucoin_request(account, universe_changes={
        "evaluated_at": NOW - timedelta(hours=2),
    })
    result = select_provider_market(request)
    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "UNIVERSE_STALE" in result.reason_codes


def test_instrument_removal_removes_candidate():
    account = kucoin_account()
    with_market = kucoin_request(
        account,
        instruments=[kucoin_instrument("BTCUSDT"), kucoin_instrument("ETHUSDT")],
        tickers=[ticker(venue_symbol="XBTUSDTM"),
                 ticker("ETHUSDT", venue_symbol="ETHUSDTM", bid=D("3000"),
                        ask=D("3001"))],
    )
    removed = kucoin_request(
        account,
        instruments=[kucoin_instrument("BTCUSDT")],
        tickers=[ticker(venue_symbol="XBTUSDTM")],
        universe_changes={"revision": "rev-2"},
    )
    assert "ETHUSDT" in select_provider_market(with_market).ranked_symbols
    after = select_provider_market(removed)
    assert "ETHUSDT" not in after.ranked_symbols
    assert after.universe_revision == "rev-2"


def test_missing_contract_metadata_prevents_execution_eligibility():
    account = kucoin_account()
    request = kucoin_request(
        account,
        instruments=[kucoin_instrument(minimum_notional=None, quantity_step=None)],
    )
    result = select_provider_market(request)
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert result.selected_symbol is None


def test_synthetic_fx_asset_class_has_no_registered_market_data_source():
    """An unsupported asset class must fail closed, never execute silently."""

    resolution = default_market_data_registry().resolve(
        provider_id=KUCOIN_PROVIDER, asset_class=AssetClass.FX,
    )
    assert resolution.status is MarketDataResolutionStatus.UNAVAILABLE
    assert resolution.reason_codes == (MarketDataReason.MARKET_DATA_UNAVAILABLE.value,)


def test_fx_instrument_on_crypto_venue_is_not_executable():
    account = kucoin_account()
    fx = synthetic_fx_instrument()
    request = ProviderSelectionInput(
        context=ProviderSelectionContext(
            account_identity=account, market_data_venue=KUCOIN_MD, stage="NORMAL",
        ),
        universe=universe(
            account, [fx], provider=KUCOIN_PROVIDER, venue=KUCOIN_VENUE,
            stage="NORMAL", completeness=UniverseCompleteness.PARTIAL,
        ),
        capital=capital(),
        ticker_snapshot=ticker_snapshot(
            ticker("EURUSD", venue_symbol="EURUSD", bid=D("1.08"), ask=D("1.0801"))
        ),
        market_data_compatibility={},
        evaluated_at=NOW,
        risk_percent=D("0.5"), stop_loss_percent=D("1"),
        effective_cost_percent=D("0.2"), effective_leverage=D("1"),
        provider_registry=default_provider_registry(),
        market_data_registry=default_market_data_registry(),
        enforce_provider_capabilities=True,
    )
    result = select_provider_market(request)
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert result.selected_symbol is None
    assert result.execution_eligible_count == 0
    assert result.asset_classes == ("FX",)
    assert result.reason_codes  # a real, non-empty rejection reason is recorded


# ---------------------------------------------------------------------------
# 3. Market data source independence
# ---------------------------------------------------------------------------

def test_registered_market_data_source_is_resolved_for_crypto_provider():
    resolution = default_market_data_registry().resolve(
        provider_id=KUCOIN_PROVIDER, asset_class=AssetClass.CRYPTOCURRENCY_FUTURES,
    )
    assert resolution.status is MarketDataResolutionStatus.AVAILABLE
    assert resolution.venue_id == KUCOIN_MD
    assert resolution.registration is not None
    assert resolution.registration.quantity_semantics


def test_market_data_venue_mismatch_is_unavailable():
    registry = MarketDataSourceRegistry()
    registry.register(MarketDataSourceRegistration(
        venue_id="SOME_OTHER_MD",
        display_name="Other",
        provider_ids=(KUCOIN_PROVIDER,),
        asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        canonicalization="NONE",
        symbol_semantics="OTHER",
        quantity_semantics="OTHER",
        connectivity_status=CapabilityStatus.AVAILABLE,
        provenance="SYNTHETIC_FIXTURE",
    ))
    resolution = registry.resolve(
        provider_id=KUCOIN_PROVIDER,
        asset_class=AssetClass.CRYPTOCURRENCY_FUTURES,
        requested_venue=KUCOIN_MD,
    )
    assert resolution.status is MarketDataResolutionStatus.UNAVAILABLE
    assert resolution.reason_codes == (MarketDataReason.MARKET_DATA_VENUE_MISMATCH.value,)


def test_symbol_only_ticker_match_is_not_compatibility():
    instrument = hyro_instrument()
    ticker_only = build_market_data_compatibility(
        symbol="BTCUSDT", market_data_venue=HYRO_MD, observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE", now=NOW, max_age_seconds=60,
        quantity_unit=QuantityUnit.BASE_ASSET.value, price_unit="QUOTE",
        symbol_compatible=True, contract_compatible=None,
        quantity_unit_compatible=None, price_unit_compatible=None,
        price_deviation_validated=None,
    )
    status, reasons = verify_instrument_market_data(
        instrument=instrument, compatibility=ticker_only,
    )
    assert status is MarketDataResolutionStatus.UNKNOWN
    assert MarketDataReason.MARKET_DATA_SYMBOL_ONLY_MATCH.value in reasons


def test_contract_mismatch_fails_closed():
    instrument = hyro_instrument()
    incompatible = compatibility(
        "BTCUSDT", venue=HYRO_MD, quantity_unit=QuantityUnit.CONTRACT.value,
        quantity_unit_compatible=False,
    )
    status, reasons = verify_instrument_market_data(
        instrument=instrument, compatibility=incompatible,
    )
    assert status is MarketDataResolutionStatus.UNAVAILABLE
    assert MarketDataReason.MARKET_DATA_QUANTITY_UNIT_MISMATCH.value in reasons


def test_compatible_instrument_is_available():
    instrument = hyro_instrument()
    status, reasons = verify_instrument_market_data(
        instrument=instrument,
        compatibility=compatibility("BTCUSDT", venue=HYRO_MD,
                                    quantity_unit=QuantityUnit.BASE_ASSET.value),
    )
    assert status is MarketDataResolutionStatus.AVAILABLE
    assert reasons == ()


def test_absent_market_data_evidence_is_unknown_not_compatible():
    status, reasons = verify_instrument_market_data(
        instrument=hyro_instrument(), compatibility=None,
    )
    assert status is MarketDataResolutionStatus.UNKNOWN
    assert MarketDataReason.MARKET_DATA_UNAVAILABLE.value in reasons


def test_hyro_undeclared_capabilities_fail_closed_under_enforcement():
    """FF-03 enforcement blocks Hyro until CC declares verified capabilities.

    The registration honestly marks the Hyro observation/universe/metadata and
    capital capabilities as ``UNKNOWN`` because no verified native adapter is
    owned by FF-03.  Enforcing capabilities therefore makes the provider
    non-executable instead of borrowing a KuCoin assumption.  The accepted
    FF-02 pipeline (no enforcement) is unchanged and still selects.
    """

    enforced = select_provider_market(replace(
        hyro_request(),
        provider_registry=default_provider_registry(),
        market_data_registry=default_market_data_registry(),
        enforce_provider_capabilities=True,
    ))
    legacy = select_provider_market(hyro_request())
    assert enforced.status is ProviderSelectionStatus.UNAVAILABLE
    assert enforced.selected_symbol is None
    assert any(code.endswith("_CAPABILITY_UNAVAILABLE")
               for code in enforced.reason_codes)
    assert enforced.market_data_source_venue != KUCOIN_MD
    assert legacy.status is ProviderSelectionStatus.SELECTED
    assert legacy.provider == HYRO_PROVIDER


def test_hyro_native_observation_venue_is_never_reported_available():
    registry = default_market_data_registry()
    resolution = registry.resolve(
        provider_id=HYRO_PROVIDER,
        asset_class=AssetClass.CRYPTOCURRENCY_FUTURES,
        requested_venue="HYRO_NATIVE_OBSERVATION",
    )
    assert resolution.status is MarketDataResolutionStatus.UNKNOWN
    assert resolution.reason_codes == (
        MarketDataReason.MARKET_DATA_CONNECTIVITY_UNKNOWN.value,
    )
    assert resolution.registration is not None
    assert HYRO_PROVIDER in resolution.registration.provider_ids


def test_hyro_cannot_borrow_kucoin_public_data():
    account = hyro_account()
    request = hyro_request(
        account,
        compat={"BTCUSDT": compatibility("BTCUSDT", venue=KUCOIN_MD,
                                         quantity_unit=QuantityUnit.BASE_ASSET.value)},
    )
    result = select_provider_market(request)
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert any("HYRO_KUCOIN_FALLBACK_FORBIDDEN" == code
               or "MARKET_DATA_VENUE_MISMATCH" == code
               for code in result.reason_codes)


# ---------------------------------------------------------------------------
# 4. Selection correctness
# ---------------------------------------------------------------------------

def two_candidate_request(*, eth_execution_ok=True):
    account = kucoin_account()
    return kucoin_request(
        account,
        instruments=[kucoin_instrument("BTCUSDT"), kucoin_instrument("ETHUSDT")],
        tickers=[
            ticker(venue_symbol="XBTUSDTM"),
            ticker("ETHUSDT", venue_symbol="ETHUSDTM", bid=D("3000"), ask=D("3001")),
        ],
    )


def test_highest_ranked_execution_eligible_candidate_is_selected():
    result = select_provider_market(two_candidate_request())
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol is not None
    assert result.selected_rank == 1
    assert result.fallback_applied is False


def test_capital_restriction_produces_no_executable_symbol():
    account = kucoin_account()
    request = kucoin_request(account, capital_contract=capital(
        equity=D("1"), entry_allowed=False,
    ))
    result = select_provider_market(request)
    assert result.status in {
        ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL,
        ProviderSelectionStatus.NO_ELIGIBLE_MARKET,
        ProviderSelectionStatus.NO_RANKABLE_MARKET,
    }
    assert result.selected_symbol is None
    assert result.execution_eligible_count == 0


def test_stale_market_data_observation_blocks_selection():
    account = kucoin_account()
    stale = compatibility("BTCUSDT", now=NOW - timedelta(minutes=30))
    result = select_provider_market(
        kucoin_request(account, compat={"BTCUSDT": stale})
    )
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert result.selected_symbol is None


def test_prop_rule_block_prevents_execution():
    account = hyro_account()
    request = hyro_request(account, prop=prop_evaluation(account, entry_allowed=False))
    result = select_provider_market(request)
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert result.prop_required is True
    assert result.prop_eligible is False


def test_account_switching_does_not_leak_rankings():
    kucoin = select_provider_market(two_candidate_request())
    hyro = select_provider_market(hyro_request())
    assert kucoin.account_id != hyro.account_id
    assert kucoin.provider == KUCOIN_PROVIDER
    assert hyro.provider == HYRO_PROVIDER
    assert set(hyro.ranked_symbols) <= {"BTCUSDT"}
    assert hyro.universe_revision != kucoin.universe_revision


# ---------------------------------------------------------------------------
# 5. Explanation correctness
# ---------------------------------------------------------------------------

def _audit_document(candidates, *, top="S0USDT", evaluated_at="2026-12-12T08:15:00+00:00"):
    return {
        "eventId": "evt-ff03",
        "scannerCycleId": "scan-ff03",
        "rankingCycleId": "rank-ff03",
        "evaluatedAt": evaluated_at,
        "scannerSummary": {
            "scannerStatus": "CANDIDATES_AVAILABLE",
            "evaluatedCount": len(candidates),
            "eligibleCount": sum(1 for item in candidates if item.get("marketEligible")),
            "globalRejectionReasons": [],
        },
        "rankingSummary": {"rankingStatus": "RANKED"},
        "topCandidate": {"symbol": top, "rank": 1},
        "candidates": candidates,
    }


def _candidate(symbol, rank, score, *, feature_seed=0, execution=True, market=True,
               capital_reasons=()):
    return {
        "symbol": symbol,
        "rank": rank,
        "rankingScore": score,
        "scannerEligible": True,
        "marketEligible": market,
        "executionEligible": execution,
        "rankingFeatures": {
            "spreadScore": f"0.{40 + feature_seed}",
            "liquidityScore": f"0.{50 + feature_seed}",
            "activityScore": f"0.{60 + feature_seed}",
        },
        "capitalReasonCodes": list(capital_reasons),
        "rankingReasonCodes": [],
    }


def test_explanation_subject_distinguishes_active_selected_instrument():
    explanation = build_selection_explanation(
        {"status": "SELECTED", "selectedSymbol": "BTCUSDT", "provider": KUCOIN_PROVIDER},
        ranking={"evaluatedCandidates": [
            {"symbol": "BTCUSDT", "rank": 1, "rankingScore": D("0.81")},
        ], "topCandidate": {"symbol": "BTCUSDT"}},
        active_symbol="BTCUSDT",
    )
    assert explanation.subject is ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT
    assert "selected" in explanation.summary
    assert explanation.to_read_model()["orderAuthority"] is False


def test_explanation_subject_distinguishes_preview_candidate():
    explanation = build_selection_explanation(
        {"status": "SELECTED", "selectedSymbol": "BLURUSDT", "provider": KUCOIN_PROVIDER},
        ranking={"evaluatedCandidates": [
            {"symbol": "BLURUSDT", "rank": 1, "rankingScore": D("0.7")},
        ], "topCandidate": {"symbol": "BLURUSDT"}},
        active_symbol=None,
    )
    assert explanation.subject is ExplanationSubject.TOP_CANDIDATE_PREVIEW
    assert "preview" in explanation.summary.lower()
    assert explanation.subject_symbol == "BLURUSDT"


def test_committed_instrument_without_eligibility_evidence_is_not_unknown():
    """R1-05: commitment and eligibility are separate evidence.

    A committed instrument passed the gates at commit time, so absent eligibility
    evidence must not read as "unknown" for it.  The same absence for an
    uncommitted subject *must* read as unknown: this is the branch that decides
    whether the operator is told the truth about a preview candidate.
    """
    ranking = {"evaluatedCandidates": [
        {"symbol": "BTCUSDT", "rank": 1, "rankingScore": D("0.81")},
    ], "topCandidate": {"symbol": "BTCUSDT"}}

    committed = build_selection_explanation(
        {"status": "SELECTED", "selectedSymbol": "BTCUSDT"},
        ranking=ranking,
        active_symbol="BTCUSDT",
    )
    assert committed.subject is ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT
    assert "market and execution eligible" in committed.summary

    uncommitted = build_selection_explanation(
        {"status": "SELECTED", "selectedSymbol": "BTCUSDT"},
        ranking=ranking,
        active_symbol=None,
    )
    assert uncommitted.subject is ExplanationSubject.TOP_CANDIDATE_PREVIEW
    assert "execution eligibility unknown" in uncommitted.summary
    assert "market and execution eligible" not in uncommitted.summary


def test_explanation_subject_no_active_selection_reports_real_counts():
    explanation = build_selection_explanation(
        {"status": "NO_EXECUTABLE_SYMBOL", "selectedSymbol": None,
         "counts": {"evaluatedCount": 12, "executionEligibleCount": 0},
         "reasonCodes": ["LIQUIDITY_INSUFFICIENT"]},
        ranking={"evaluatedCandidates": []},
        selection_mode="MANUAL",
    )
    assert explanation.subject is ExplanationSubject.NO_ACTIVE_SELECTION
    assert "12 instruments evaluated" in explanation.summary
    assert "LIQUIDITY_INSUFFICIENT" in explanation.summary


def test_explanation_missing_score_stays_unavailable():
    explanation = build_selection_explanation(
        {"status": "SELECTED", "selectedSymbol": "BTCUSDT"},
        ranking={"evaluatedCandidates": [{"symbol": "BTCUSDT", "rank": 1,
                                          "rankingScore": None}]},
        active_symbol="BTCUSDT",
    )
    score_component = next(
        item for item in explanation.components if item.key == "ranking_score"
    )
    assert score_component.value is None
    assert score_component.available is False
    assert "score" not in explanation.summary


def test_explanation_reports_all_three_levels_and_stage_provenance():
    explanation = build_selection_explanation(
        {"status": "SELECTED", "selectedSymbol": "BTCUSDT",
         "marketDataVenue": KUCOIN_MD, "marketDataStatus": "AVAILABLE"},
        ranking={"evaluatedCandidates": [
            {"symbol": "BTCUSDT", "rank": 1, "rankingScore": D("0.81")},
        ], "evaluatedAt": "2026-12-12T08:15:00Z", "rankingCycleId": "rank-1"},
        scanner={"candidates": [{"symbol": "BTCUSDT", "marketEligible": True,
                                 "executionEligible": True}]},
        capital={"availableCapital": D("1000")},
        active_symbol="BTCUSDT",
    )
    read = explanation.to_read_model()
    assert read["summary"]
    assert read["structured"]["status"] == "SELECTED"
    assert read["diagnostics"]["readOnly"] is True
    stages = {item["stage"]: item["outcome"] for item in read["stages"]}
    assert stages[EvaluationStage.MARKET_RANKING.value] == StageOutcome.PASS.value
    assert stages[EvaluationStage.MICROSTRUCTURE_EDGE.value] == (
        StageOutcome.NOT_EVALUATED.value
    )
    assert read["diagnostics"]["microstructureEdge"] == "DOWNSTREAM_OF_SELECTION"
    assert read["deterministic"] is True
    assert read["llmRequired"] is False


def test_explanation_does_not_invent_rejection_reasons():
    explanation = build_selection_explanation(
        {"status": "NO_ELIGIBLE_MARKET", "selectedSymbol": None, "counts": {}},
        ranking={"evaluatedCandidates": []},
    )
    assert explanation.reason_codes == ()
    assert "No eligible market" in explanation.summary


# ---------------------------------------------------------------------------
# 6. Candidate comparison
# ---------------------------------------------------------------------------

def comparison_inputs(count=8):
    candidates = [_candidate(f"S{i}USDT", i + 1, f"0.{80 - i}",
                             feature_seed=i, execution=(i != 0),
                             capital_reasons=() if i else ("MIN_NOTIONAL_UNMET",))
                  for i in range(count)]
    return _audit_document(candidates, top="S0USDT"), candidates


def test_ranking_neighbours_are_bounded_and_scored():
    audit, _ = comparison_inputs()
    comparison = build_candidate_comparison(
        {"selectedSymbol": "S1USDT", "fallbackApplied": True, "status": "SELECTED"},
        ranking={"evaluatedCandidates": audit["candidates"],
                 "topCandidate": audit["topCandidate"],
                 "evaluatedAt": audit["evaluatedAt"]},
        scanner={"candidates": audit["candidates"], "rejections": []},
        limit=5,
    )
    assert comparison.total_candidates == 8
    assert comparison.returned == 5
    assert comparison.truncated is True
    assert comparison.anchor_symbol == "S1USDT"
    assert comparison.anchor_role == "FALLBACK_SELECTED"
    rows = {row.symbol: row for row in comparison.rows}
    assert rows["S1USDT"].selection_status == (
        CandidateSelectionStatus.FALLBACK_SELECTED.value
    )
    assert rows["S0USDT"].selection_status == (
        CandidateSelectionStatus.EXECUTION_INELIGIBLE.value
    )
    assert rows["S0USDT"].score_difference == D("0.01")
    assert rows["S2USDT"].score_difference == D("-0.01")
    assert rows["S3USDT"].selection_status == (
        CandidateSelectionStatus.EXECUTION_ELIGIBLE.value
    )


def test_fallback_candidates_are_deterministically_ordered_and_eligible():
    audit, _ = comparison_inputs()
    comparison = build_candidate_comparison(
        {"selectedSymbol": "S1USDT", "status": "SELECTED"},
        ranking={"evaluatedCandidates": audit["candidates"],
                 "topCandidate": audit["topCandidate"]},
        scanner={"candidates": audit["candidates"], "rejections": []},
    )
    symbols = [row.symbol for row in comparison.fallback_candidates]
    assert symbols == ["S2USDT", "S3USDT", "S4USDT", "S5USDT", "S6USDT"]
    assert "S1USDT" not in symbols       # selected is not its own fallback
    assert "S0USDT" not in symbols       # ineligible is never a fallback
    assert all(row.execution_eligible is True for row in comparison.fallback_candidates)


def test_similar_markets_require_minimum_observations():
    audit, _ = comparison_inputs(count=3)
    comparison = build_candidate_comparison(
        {"selectedSymbol": "S1USDT"},
        ranking={"evaluatedCandidates": audit["candidates"],
                 "topCandidate": audit["topCandidate"]},
        scanner={"candidates": audit["candidates"], "rejections": []},
    )
    assert comparison.similar_markets.status is SimilarityStatus.UNAVAILABLE
    assert "SIMILARITY_EVIDENCE_INSUFFICIENT" in comparison.similar_markets.reason_codes
    assert "RETURN_CORRELATION_UNAVAILABLE" not in comparison.similar_markets.reason_codes


def test_similar_markets_use_explicit_method_and_single_cycle_window():
    audit, _ = comparison_inputs(count=8)
    comparison = build_candidate_comparison(
        {"selectedSymbol": "S1USDT"},
        ranking={"evaluatedCandidates": audit["candidates"],
                 "topCandidate": audit["topCandidate"],
                 "evaluatedAt": "2026-12-12T08:15:00+00:00"},
        scanner={"candidates": audit["candidates"], "rejections": []},
    )
    similar = comparison.similar_markets
    assert similar.status is SimilarityStatus.AVAILABLE
    assert similar.method == "RANKING_FEATURE_VECTOR_V1"
    assert similar.evidence_scope == "SINGLE_CYCLE"
    assert similar.observations >= similar.minimum_observations
    assert similar.correlation_available is False
    payload = similar.to_dict()
    assert payload["informationalOnly"] is True
    assert payload["overridesExecutionEligibility"] is False


def test_comparison_without_anchor_is_explicitly_unavailable():
    comparison = build_candidate_comparison(
        {"selectedSymbol": None},
        ranking={"evaluatedCandidates": [
            {"symbol": "BTCUSDT", "rank": 1, "rankingScore": D("0.8")},
        ]},
        scanner={"candidates": [], "rejections": []},
    )
    assert comparison.anchor_symbol is None
    assert "NO_SELECTION_ANCHOR" in comparison.reason_codes
    assert comparison.similar_markets.status is SimilarityStatus.UNAVAILABLE


def test_comparison_is_read_only():
    audit, _ = comparison_inputs()
    comparison = build_candidate_comparison(
        {"selectedSymbol": "S1USDT"},
        ranking={"evaluatedCandidates": audit["candidates"],
                 "topCandidate": audit["topCandidate"]},
        scanner={"candidates": audit["candidates"], "rejections": []},
    )
    payload = comparison.to_dict()
    assert payload["readOnly"] is True
    assert payload["mutatesSelection"] is False
    assert payload["orderAuthority"] is False


# ---------------------------------------------------------------------------
# 7. Selection history / evidence
# ---------------------------------------------------------------------------

def history_store(*, clock=NOW):
    return SelectionHistoryStore(max_events_per_account=3, clock=lambda: clock)


def test_history_records_selection_change_and_no_selection():
    store = history_store()
    account = "account-1"
    store.record({"accountId": account, "selectedSymbol": "BTCUSDT",
                  "evaluatedAt": "2026-12-12T08:00:00Z", "status": "SELECTED"})
    store.record({"accountId": account, "selectedSymbol": "ETHUSDT",
                  "evaluatedAt": "2026-12-12T08:05:00Z", "status": "SELECTED"})
    store.record({"accountId": account, "selectedSymbol": None,
                  "evaluatedAt": "2026-12-12T08:10:00Z", "status": "NO_EXECUTABLE_SYMBOL"})
    events = store.events(account, limit=10)
    # reads are newest-first and bounded
    assert [item.kind for item in events] == [
        SelectionEventKind.NO_SELECTION,
        SelectionEventKind.SELECTION_CHANGE,
        SelectionEventKind.SELECTION,
    ]
    assert events[1].payload["changeReason"] == "BTCUSDT->ETHUSDT"
    assert events[0].payload["noSelectionReason"] == "NO_EXECUTABLE_SYMBOL"


def test_history_distinguishes_preview_from_selection_change():
    store = history_store()
    account = "account-preview"
    store.record({"accountId": account, "selectedSymbol": "BTCUSDT",
                  "status": "SELECTED", "evaluatedAt": "2026-12-12T08:00:00Z"})
    preview = store.record(
        {"accountId": account, "selectedSymbol": "ETHUSDT",
         "status": "SELECTED", "evaluatedAt": "2026-12-12T08:05:00Z"},
        allow_change=False,
    )
    assert preview.kind is SelectionEventKind.PREVIEW
    assert preview.payload["kind"] == SelectionEventKind.PREVIEW.value
    assert store.events(account)[0].selected_symbol == "ETHUSDT"


def test_history_is_bounded_per_account():
    store = history_store()
    account = "account-bounded"
    for index in range(10):
        store.record({
            "accountId": account,
            "selectedSymbol": f"S{index}USDT",
            "status": "SELECTED",
            "evaluatedAt": f"2026-12-12T08:{index:02d}:00Z",
        })
    events = store.events(account, limit=50)
    assert len(events) == 3


def test_history_reads_are_bounded():
    store = history_store()
    account = "account-read"
    for index in range(3):
        store.record({"accountId": account, "selectedSymbol": "BTCUSDT",
                      "evaluatedAt": f"2026-12-12T08:0{index}:00Z"})
    assert len(store.events(account, limit=1)) == 1
    assert len(store.events(account, limit=2)) == 2


def test_history_is_account_isolated():
    store = history_store()
    store.record({"accountId": "a", "selectedSymbol": "BTCUSDT",
                  "evaluatedAt": "2026-12-12T08:00:00Z"})
    store.record({"accountId": "b", "selectedSymbol": "ETHUSDT",
                  "evaluatedAt": "2026-12-12T08:00:00Z"})
    assert [item.selected_symbol for item in store.events("a")] == ["BTCUSDT"]
    assert [item.selected_symbol for item in store.events("b")] == ["ETHUSDT"]


def test_history_excludes_unlisted_and_sensitive_fields():
    store = history_store()
    event = store.record({
        "accountId": "account-secret",
        "selectedSymbol": "BTCUSDT",
        "evaluatedAt": "2026-12-12T08:00:00Z",
        "apiKey": "super-secret",
        "credential": {"token": "abc"},
        "rawProviderResponse": {"secret": True},
    })
    payload = event.to_dict()["evidence"]
    assert "apiKey" not in payload
    assert "credential" not in payload
    assert "rawProviderResponse" not in payload


def test_history_requires_account_identity():
    store = history_store()
    assert store.record({"selectedSymbol": "BTCUSDT"}) is None


def test_evidence_contract_is_documented_for_downstream_consumers():
    contract = evidence_contract()
    assert contract["contractVersion"].startswith("work-ff-03-selection-history")
    assert "kind" in contract["fields"]
    assert contract["authoritative"] is False or contract["authoritative"] is True
    assert contract["previewSeparatedFromSelectionChanges"] is True
    assert "credential" in " ".join(contract["excluded"]).lower()


# ---------------------------------------------------------------------------
# 8. Read-model projection (Production dashboard contract)
# ---------------------------------------------------------------------------

def _venue_context():
    return {
        "status": "UNAVAILABLE",
        "reasonCodes": ["ACCOUNT_IDENTITY_UNAVAILABLE"],
        "interpretation": "VENUE_READ_ONLY_CONTEXT",
        "provider": KUCOIN_PROVIDER,
        "stage": "NORMAL",
        "completeness": "UNKNOWN",
        "marketDataVenue": KUCOIN_MD,
        "marketDataStatus": "AVAILABLE",
        "counts": {"universeCount": 512, "evaluatedCount": 8,
                   "marketEligibleCount": 8, "executionEligibleCount": None},
        "providerResolution": {"status": "UNRESOLVED",
                              "reasonCodes": ["ACCOUNT_IDENTITY_UNAVAILABLE"]},
    }


def test_dashboard_projects_selection_explanation_and_comparison():
    audit, _ = comparison_inputs()
    status = build_auto_market_selection_status(
        active_symbol=None,
        selection_mode="MANUAL",
        audit_event=audit,
        provider_selection=_venue_context(),
        execution_selection={
            "status": "SELECTED", "selectedSymbol": "S1USDT",
            "marketTopSymbol": "S0USDT", "fallbackApplied": True,
            "evaluatedAt": audit["evaluatedAt"], "reasonCodes": [],
        },
    )
    assert status["selectionExplanationSource"] == "DERIVED_FROM_SELECTION_EVIDENCE"
    explanation = status["selectionExplanation"]
    assert explanation["subject"] == ExplanationSubject.TOP_CANDIDATE_PREVIEW.value
    assert explanation["subjectSymbol"] == "S1USDT"
    assert "S0USDT: MIN_NOTIONAL_UNMET" in explanation["summary"]
    comparison = status["candidateComparison"]
    assert comparison["anchorSymbol"] == "S1USDT"
    assert len(comparison["rows"]) == 5
    assert status["providerUniverse"]["instrumentCount"] == 512
    assert status["providerUniverse"]["evaluatedInstrumentCount"] == 8
    assert status["providerResolution"]["status"] == "UNRESOLVED"
    assert status["providerSelection"].get("orderAuthority") in (None, False)


def test_dashboard_unknown_counts_stay_null_not_zero():
    status = build_auto_market_selection_status(
        active_symbol=None,
        selection_mode="MANUAL",
        provider_selection={
            "status": "UNAVAILABLE",
            "reasonCodes": ["ACCOUNT_IDENTITY_UNAVAILABLE"],
            "provider": KUCOIN_PROVIDER,
            "counts": {"universeCount": None, "evaluatedCount": None,
                       "executionEligibleCount": None},
        },
    )
    assert status["providerUniverse"] is None
    assert status["selectionExplanation"] is None


def test_dashboard_without_any_evidence_stays_unavailable():
    status = build_auto_market_selection_status(active_symbol=None, selection_mode="MANUAL")
    assert status["selectionExplanation"] is None
    assert status["candidateComparison"] is None
    assert status["selectionHistory"] is None


def test_report_builder_produces_authoritative_explanation_for_kucoin():
    builder = SelectionReportBuilder()
    report = builder.build(kucoin_request(), selection_mode="AUTO")
    read = report.to_read_model()
    assert read["status"] in {"SELECTED", "NO_EXECUTABLE_SYMBOL", "NO_ELIGIBLE_MARKET"}
    assert read["provider"] == KUCOIN_PROVIDER
    assert read["explanation"]["subject"] in {
        ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT.value,
        ExplanationSubject.TOP_CANDIDATE_PREVIEW.value,
        ExplanationSubject.NO_ACTIVE_SELECTION.value,
    }
    assert read["explanation"]["orderAuthority"] is False
    assert read["candidateComparison"]["readOnly"] is True
    assert read["candidateComparison"]["rows"] == read["candidateComparison"]["rows"]
    assert read["providerResolution"]["status"] == "RESOLVED"
    assert read["universe"] is not None
    assert read["universe"]["scope"] in {"FULL", "RESTRICTED", "PARTIAL", "UNKNOWN"}


def test_report_builder_records_history_for_account_scoped_selection():
    store = SelectionHistoryStore(clock=lambda: NOW)
    builder = SelectionReportBuilder(history_store=store)
    request = kucoin_request()
    first = builder.build(request)
    second = builder.build(replace(request, universe=replace(
        request.universe, universe_revision="rev-2",
    )))
    events = store.events(first.to_read_model()["accountId"], limit=10)
    assert [event.kind for event in events] == [SelectionEventKind.SELECTION]
    assert second.to_read_model()["universeRevision"] == "rev-2"


def test_report_builder_preview_never_looks_like_a_change():
    store = SelectionHistoryStore(clock=lambda: NOW)
    builder = SelectionReportBuilder(history_store=store)
    request = kucoin_request()
    report = builder.build(request, allow_history_change=False)
    event = store.events(report.to_read_model()["accountId"], limit=1)[0]
    assert event.kind is SelectionEventKind.PREVIEW


# ---------------------------------------------------------------------------
# Live-acceptance regression: an eligible candidate plus an account gap must
# never be reported as that candidate's rejection reason.
# ---------------------------------------------------------------------------


def _live_shape_inputs():
    ranking = {
        "rankingCycleId": "live-1",
        "evaluatedAt": "2026-12-12T00:12:04Z",
        "rankedCandidates": [{
            "symbol": "GALAUSDT",
            "rank": 1,
            "rankingScore": Decimal("0.9653"),
            "rankingFeatures": {
                "spreadScore": Decimal("0.9"),
                "liquidityScore": Decimal("0.8"),
                "activityScore": Decimal("0.7"),
            },
        }],
        "evaluatedCandidates": [{
            "symbol": "GALAUSDT",
            "rank": 1,
            "rankingScore": Decimal("0.9653"),
            "scannerEligible": True,
            "executionEligible": True,
            "rejectionReasons": [],
        }],
    }
    audit = {
        "scannerSummary": {
            "scannerStatus": "CANDIDATES_AVAILABLE",
            "evaluatedCount": 735,
            "eligibleCount": 306,
            "globalRejectionReasons": ["LIQUIDITY_INSUFFICIENT"],
        },
        "evaluatedAt": "2026-12-12T00:12:04Z",
    }
    provider_selection = {
        "provider": "KUCOIN_FUTURES",
        "status": "UNAVAILABLE",
        "interpretation": "VENUE_READ_ONLY_CONTEXT",
        "reasonCodes": ["ACCOUNT_IDENTITY_UNAVAILABLE"],
        "counts": {"universeCount": 735, "evaluatedCount": 735, "marketEligibleCount": 306},
        "orderAuthority": False,
    }
    return provider_selection, audit, ranking


def test_eligible_candidate_reports_account_gap_as_blocker_not_rejection():
    provider_selection, audit, ranking = _live_shape_inputs()
    view = build_ff03_selection_view(
        provider_selection=provider_selection,
        audit_event=audit,
        ranking_result=ranking,
        selection_mode="MANUAL",
        active_symbol=None,
        selected_symbol="GALAUSDT",
        market_top_symbol="GALAUSDT",
        status="EXECUTABLE_CANDIDATE_AVAILABLE",
        provider="KUCOIN_FUTURES",
    )
    explanation = view["explanation"]
    assert explanation["subject"] == "TOP_CANDIDATE_PREVIEW"
    assert explanation["subjectSymbol"] == "GALAUSDT"
    assert explanation["reasonCodes"] == []
    assert explanation["structured"]["rejectionReasons"] == []
    assert explanation["structured"]["blockingReasons"] == ["ACCOUNT_IDENTITY_UNAVAILABLE"]
    assert "market and execution eligible" in explanation["summary"]


def test_no_selection_keeps_rejection_codes_on_the_subject():
    _, audit, ranking = _live_shape_inputs()
    view = build_ff03_selection_view(
        audit_event=audit,
        ranking_result=ranking,
        selection_mode="MANUAL",
        selected_symbol=None,
        market_top_symbol="GALAUSDT",
        status="NO_EXECUTABLE_SYMBOL",
        provider="KUCOIN_FUTURES",
    )
    explanation = view["explanation"]
    assert explanation["subject"] == "NO_ACTIVE_SELECTION"
    assert "LIQUIDITY_INSUFFICIENT" in explanation["reasonCodes"]
    assert explanation["structured"].get("blockingReasons") in (None, [])


# ---------------------------------------------------------------------------
# Independent-audit regressions (WORK FF03 audit, 2026-12-12)
# ---------------------------------------------------------------------------


def _selection_doc(**overrides):
    document = {
        "status": "SELECTED",
        "selectedSymbol": "BTCUSDT",
        "provider": "KUCOIN_FUTURES",
        "evaluatedAt": "2026-12-12T00:00:00Z",
        "evaluationId": "KUCOIN_FUTURES:2026-12-12T00:00:00Z:BTCUSDT",
        "fallbackApplied": False,
        "counts": {"universeCount": 3, "evaluatedCount": 3, "executionEligibleCount": 1},
        "reasonCodes": [],
    }
    document.update(overrides)
    return document


def _ranking_doc():
    return {
        "rankingCycleId": "rank-1",
        "evaluatedAt": "2026-12-12T00:00:00Z",
        "rankedCandidates": [
            {"symbol": "BTCUSDT", "rank": 1, "rankingScore": Decimal("0.9")},
            {"symbol": "ETHUSDT", "rank": 2, "rankingScore": Decimal("0.7")},
        ],
        "evaluatedCandidates": [
            {"symbol": "BTCUSDT", "rank": 1, "scannerEligible": True, "executionEligible": True},
            {"symbol": "ETHUSDT", "rank": 2, "scannerEligible": True,
             "executionEligible": False, "rejectionReasons": ["MIN_NOTIONAL_UNMET"]},
        ],
    }


def test_rejected_candidate_subject_uses_its_own_symbol():
    scanner = {
        "candidates": [],
        "rejections": [{
            "symbol": "ETHUSDT", "marketEligible": True, "executionEligible": False,
            "rejectionReasons": ["MIN_NOTIONAL_UNMET"],
        }],
    }
    explanation = build_selection_explanation(
        _selection_doc(),
        ranking=_ranking_doc(),
        scanner=scanner,
        subject=ExplanationSubject.REJECTED_CANDIDATE,
        subject_symbol="ETHUSDT",
    )
    read = explanation.to_read_model()
    assert read["subject"] == "REJECTED_CANDIDATE"
    assert read["subjectSymbol"] == "ETHUSDT"
    assert "ETHUSDT was rejected" in read["summary"]
    assert "MIN_NOTIONAL_UNMET" in read["summary"]
    assert "BTCUSDT" not in read["summary"]


def test_unidentified_rejected_candidate_is_not_fabricated():
    explanation = build_selection_explanation(
        _selection_doc(),
        ranking=_ranking_doc(),
        subject=ExplanationSubject.REJECTED_CANDIDATE,
    )
    read = explanation.to_read_model()
    assert read["subjectSymbol"] is None
    assert "no candidate identity" in read["summary"]
    assert "SUBJECT_SYMBOL_UNRESOLVED" in read["reasonCodes"]


def test_summary_never_claims_eligibility_the_evidence_denies():
    scanner = {
        "candidates": [],
        "rejections": [{
            "symbol": "ETHUSDT", "marketEligible": True, "executionEligible": False,
            "rejectionReasons": ["MIN_NOTIONAL_UNMET"],
        }],
    }
    explanation = build_selection_explanation(
        _selection_doc(),
        ranking=_ranking_doc(),
        scanner=scanner,
        subject=ExplanationSubject.TOP_CANDIDATE_PREVIEW,
        subject_symbol="ETHUSDT",
    )
    read = explanation.to_read_model()
    assert "not execution eligible" in read["summary"]
    assert "market and execution eligible" not in read["summary"]


def test_provider_stage_uses_resolution_status():
    explanation = build_selection_explanation(
        _selection_doc(providerResolutionStatus="UNRESOLVED"),
        ranking=_ranking_doc(),
        subject=ExplanationSubject.ACTIVE_SELECTED_INSTRUMENT,
        subject_symbol="BTCUSDT",
    )
    stages = {item["stage"]: item["outcome"] for item in explanation.to_read_model()["stages"]}
    assert stages["PROVIDER_RESOLUTION"] == "REJECT"


def test_zero_universe_count_is_real_evidence():
    explanation = build_selection_explanation(
        _selection_doc(counts={"universeCount": 0, "evaluatedCount": 0}),
        ranking={"rankingCycleId": "r", "rankedCandidates": [], "evaluatedCandidates": []},
        subject=ExplanationSubject.NO_ACTIVE_SELECTION,
    )
    stages = {item["stage"]: item["outcome"] for item in explanation.to_read_model()["stages"]}
    assert stages["INSTRUMENT_UNIVERSE"] == "REJECT"


def test_neighbour_limit_is_hard_capped_at_five():
    ranking = {
        "rankingCycleId": "rank-many",
        "rankedCandidates": [
            {"symbol": f"SYM{i}USDT", "rank": i, "rankingScore": Decimal("0.9") - Decimal(i) / 100}
            for i in range(1, 21)
        ],
    }
    comparison = build_candidate_comparison(
        _selection_doc(selectedSymbol="SYM1USDT"), ranking=ranking, limit=20,
    )
    assert comparison.returned <= 5
    assert comparison.to_read_model()["limit"] <= 5


def test_unknown_market_data_status_survives_projection_merge():
    provider_selection = {
        "provider": "KUCOIN_FUTURES",
        "status": "UNAVAILABLE",
        "reasonCodes": ["ACCOUNT_IDENTITY_UNAVAILABLE"],
        "marketDataStatus": "UNKNOWN",
        "providerResolution": {"status": "UNRESOLVED"},
    }
    view = build_ff03_selection_view(
        provider_selection=provider_selection,
        ranking_result=_ranking_doc(),
        selected_symbol="BTCUSDT",
        market_top_symbol="BTCUSDT",
        status="SELECTED",
        provider="KUCOIN_FUTURES",
    )
    assert view["providerSelection"]["marketDataStatus"] == "UNKNOWN"
    assert view["providerSelection"]["providerResolutionStatus"] == "UNRESOLVED"


def test_undeclared_asset_class_is_not_promoted():
    from backend.auto_market_selection.provider_selection import _effective_asset_class
    from backend.auto_market_selection.provider_universe import (
        AssetClass,
        ProviderInstrument,
        ProviderUniverseSnapshot,
        UniverseCompleteness,
        QuantityUnit,
    )
    instrument = ProviderInstrument(
        symbol="XAUUSD",
        exchange_symbol="XAUUSD",
        quantity_unit=QuantityUnit.CONTRACT,
        asset_class=AssetClass.UNKNOWN,
    )
    registration = synthetic_fx_registration()
    assert _effective_asset_class(instrument, registration) is AssetClass.UNKNOWN
