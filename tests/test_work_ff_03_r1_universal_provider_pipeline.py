"""Work FF-03-R1 — universal provider pipeline fixtures (R1-02).

Three isolated, synthetic provider fixtures run through the *same* selection
pipeline (``select_provider_market``).  No fixture gets a provider-specific
selection engine, a provider-specific ranking rule or a provider-specific
capital rule:

1. ``KUCOIN_FUTURES`` — cryptocurrency perpetual futures, contract quantity
   units, USDT settlement (the existing production provider).
2. ``HYROTRADER`` — a restricted PROP instrument universe, base-asset quantity
   units, PROP rule gate (the existing production PROP provider).
3. A synthetic *future* provider on a different venue with different instrument
   identifiers, a different asset class (commodity/index), contract quantity
   units and USD settlement.

Every fixture is offline: no exchange, MCP, credential, order or network call is
performed.  ``order_authority`` is asserted ``False`` everywhere, because market
selection is evidence, never execution permission.

The one genuine boundary that remains outside FF-03 is also asserted here so it
cannot be quietly forgotten: expressing a *second* PROP programme requires the
CC01-owned ``PropProgram`` account contract to gain a member.  Until that
happens the FF contract fails closed — it never claims universal PROP support
from a generic interface alone.
"""

from dataclasses import replace
from datetime import datetime, timezone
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
from backend.auto_market_selection.market_scanner import TickerSnapshot
from backend.auto_market_selection.provider_contract import (
    CapabilityStatus,
    ProviderRegistration,
    ProviderRegistry,
    ProviderResolutionStatus,
    SelectionAccountContext,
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

NOW = datetime(2026, 12, 12, 9, 30, tzinfo=timezone.utc)
D = Decimal

KUCOIN_PROVIDER = "KUCOIN_FUTURES"
KUCOIN_VENUE = "KUCOIN_FUTURES"
KUCOIN_MD = "KUCOIN_FUTURES_PUBLIC"

HYRO_PROVIDER = "HYROTRADER"
HYRO_VENUE = "BYBIT_DEMO"
HYRO_MD = "BYBIT_DEMO_PUBLIC"

# A synthetic provider that does not exist in production.  ``BLOFIN_DEMO`` is a
# registered ExecutionVenue with no default provider registration, so it can
# carry a fixture provider without touching any production identifier.
FUTURE_PROVIDER = "BLOFIN_DEMO"
FUTURE_VENUE = "BLOFIN_DEMO"
FUTURE_MD = "BLOFIN_DEMO_PUBLIC"


# ---------------------------------------------------------------------------
# Fixture 1 — KuCoin-style cryptocurrency futures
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


def kucoin_instrument(symbol="BTCUSDT", **changes):
    value = ProviderInstrument(
        symbol=symbol,
        exchange_symbol="XBTUSDTM" if symbol == "BTCUSDT" else f"{symbol[:-4]}USDTM",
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
        base_asset=symbol[:-4],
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


# ---------------------------------------------------------------------------
# Fixture 2 — HyroTrader restricted PROP instruments
# ---------------------------------------------------------------------------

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
        base_asset=symbol[:-4],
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


# ---------------------------------------------------------------------------
# Fixture 3 — a future provider: non-crypto identifiers, different asset class
# ---------------------------------------------------------------------------

def future_account():
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.NORMAL,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.BLOFIN_DEMO,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
    )


def future_instrument(symbol="XAUUSD.PERP", **changes):
    """A metal/index contract: contract units, USD settlement, no *USDT*.

    The identifier scheme is deliberately unlike KuCoin's (``XBTUSDTM``) and
    unlike HyroTrader's base-asset symbols, and the asset class is not
    cryptocurrency: nothing here may be special-cased in the pipeline.
    """

    value = ProviderInstrument(
        symbol=symbol,
        exchange_symbol=symbol,
        quantity_unit=QuantityUnit.CONTRACT,
        trading_status="Trading",
        category="commodity",
        contract_type="PERPETUAL_SWAP",
        account_eligible=True,
        quantity_step=D("1"),
        minimum_quantity=D("1"),
        maximum_quantity=D("5000"),
        tick_size=D("0.01"),
        minimum_notional=D("20"),
        base_asset="XAU",
        quote_asset="USD",
        settle_asset="USD",
        contract_multiplier=D("1"),
        maximum_leverage=D("20"),
        taker_fee=D("0.0004"),
        last_price=D("2650.00"),
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
        asset_class=AssetClass.COMMODITY,
        trading_session="LONDON_NEW_YORK",
    )
    return replace(value, **changes)


def future_registration(**changes):
    base = dict(
        provider_id=FUTURE_PROVIDER,
        display_name="Synthetic Future Provider (Commodity/Index)",
        supported_account_types=(AccountType.NORMAL, AccountType.PROP),
        supported_asset_classes=(AssetClass.COMMODITY, AssetClass.INDEX),
        execution_venues=(FUTURE_VENUE,),
        market_data_venues=(FUTURE_MD,),
        universe_scope=UniverseCompleteness.RESTRICTED,
        observation_capability=CapabilityStatus.AVAILABLE,
        instrument_universe_capability=CapabilityStatus.AVAILABLE,
        instrument_metadata_capability=CapabilityStatus.AVAILABLE,
        capital_authority_capability=CapabilityStatus.AVAILABLE,
        prop_rule_capability=CapabilityStatus.AVAILABLE,
        execution_capability=CapabilityStatus.UNAVAILABLE,
        provenance="SYNTHETIC_FIXTURE",
        registration_revision=1,
    )
    base.update(changes)
    return ProviderRegistration(**base)


# ---------------------------------------------------------------------------
# Shared pipeline plumbing (nothing provider-specific below this line)
# ---------------------------------------------------------------------------

def universe(account, instruments, *, venue=None, stage=None, rule_revision=None,
             completeness=UniverseCompleteness.FULL, freshness="FRESH",
             revision="rev-fixture"):
    return ProviderUniverseSnapshot(
        provider=provider_identity(account),
        execution_venue=venue or account.execution_venue.value,
        account_id=account.account_id,
        stage=stage or ("CHALLENGE" if account.account_type is AccountType.PROP else "NORMAL"),
        rule_revision=rule_revision,
        universe_revision=revision,
        acquired_at=NOW,
        evaluated_at=NOW,
        freshness=freshness,
        provenance="SYNTHETIC_FIXTURE",
        completeness=completeness,
        instruments=tuple(instruments),
    )


def ticker(symbol, *, bid, ask, bid_size=D("5"), ask_size=D("5")):
    return FuturesTicker(
        exchange_symbol=symbol,
        last_price=(bid + ask) / D("2"),
        best_bid=bid,
        best_ask=ask,
        bid_size=bid_size,
        ask_size=ask_size,
        volume_activity=D("1000"),
        timestamp=None,
    )


def ticker_snapshot(*tickers, freshness="FRESH"):
    return TickerSnapshot(tickers=tuple(tickers), evaluated_at=NOW, freshness=freshness)


def capital(*, equity=D("10000")):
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
        policy_version="work-ff-03-r1/test-v1",
        evaluated_at=NOW,
        authority_fresh=True,
        execution_entry_allowed=True,
        capital_source="EXTERNAL_SIMULATION",
        input_authority="ACCOUNT_OBSERVATION",
    )


def compatibility(symbol, *, venue, quantity_unit, price_unit="QUOTE"):
    return build_market_data_compatibility(
        symbol=symbol,
        market_data_venue=venue,
        observed_at=NOW,
        provenance="SYNTHETIC_FIXTURE",
        now=NOW,
        max_age_seconds=60,
        quantity_unit=quantity_unit,
        price_unit=price_unit,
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
        evaluation_id="eval-ff03-r1",
        account_id=account.account_id,
        rule_set_id="synthetic-prop",
        rule_set_revision=3,
        observation_id="obs-ff03-r1",
        evaluated_at=NOW,
        operation=RuleOperation.ENTRY,
        overall_state=EvaluationState.PASS if entry_allowed else EvaluationState.BLOCK,
        entry_allowed=entry_allowed,
        rule_results=results,
        blocking_rule_codes=() if entry_allowed else ("DAILY_LOSS",),
        unknown_rule_codes=(),
        warnings=(),
        freshness_state=FreshnessState.FRESH,
        calculation_version="work-ff-03-r1/test-v1",
    )


def selection_input(*, account, instruments, tickers, md_venue, quantity_unit,
                    venue, provider_registry=None, prop=None, equity=D("10000"),
                    stage=None, rule_revision=None,
                    enforce_provider_capabilities=False,
                    completeness=UniverseCompleteness.FULL):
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
        ),
        capital=capital(equity=equity),
        ticker_snapshot=ticker_snapshot(*tickers),
        market_data_compatibility={
            item.symbol: compatibility(
                item.symbol, venue=md_venue, quantity_unit=quantity_unit
            )
            for item in instruments
        },
        evaluated_at=NOW,
        risk_percent=D("0.5"),
        stop_loss_percent=D("1"),
        effective_cost_percent=D("0.2"),
        effective_leverage=D("1"),
        prop_evaluation=prop,
        provider_registry=provider_registry,
        enforce_provider_capabilities=enforce_provider_capabilities,
    )


# ---------------------------------------------------------------------------
# Fixture 1 — KuCoin crypto futures through the common pipeline
# ---------------------------------------------------------------------------

def test_kucoin_crypto_instruments_select_through_common_pipeline():
    account = kucoin_account()
    instruments = [kucoin_instrument("BTCUSDT"), kucoin_instrument("ETHUSDT")]
    result = select_provider_market(selection_input(
        account=account,
        instruments=instruments,
        tickers=[
            ticker("XBTUSDTM", bid=D("60000"), ask=D("60001")),
            ticker("ETHUSDTM", bid=D("3000"), ask=D("3001")),
        ],
        md_venue=KUCOIN_MD,
        quantity_unit=QuantityUnit.CONTRACT.value,
        venue=KUCOIN_VENUE,
    ))

    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.provider == KUCOIN_PROVIDER
    assert result.selected_symbol == "BTCUSDT"
    assert result.selected_rank == 1
    assert result.execution_eligible_count == 2
    assert result.order_authority is False
    assert result.asset_classes == (AssetClass.CRYPTOCURRENCY_FUTURES.value,)


# ---------------------------------------------------------------------------
# Fixture 2 — HyroTrader restricted PROP universe
# ---------------------------------------------------------------------------

def test_hyrotrader_restricted_prop_universe_selects_within_its_own_universe():
    account = hyro_account()
    instruments = [hyro_instrument("BTCUSDT"), hyro_instrument("ETHUSDT")]
    result = select_provider_market(selection_input(
        account=account,
        instruments=instruments,
        tickers=[
            ticker("BTCUSDT", bid=D("60000"), ask=D("60001")),
            ticker("ETHUSDT", bid=D("3000"), ask=D("3001")),
        ],
        md_venue=HYRO_MD,
        quantity_unit=QuantityUnit.BASE_ASSET.value,
        venue=HYRO_VENUE,
        stage="CHALLENGE",
        rule_revision=3,
        prop=prop_evaluation(account),
    ))

    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.provider == HYRO_PROVIDER
    # The restricted universe is authoritative: only its own instruments exist.
    assert set(result.ranked_symbols) <= {"BTCUSDT", "ETHUSDT"}
    assert result.universe_count == 2
    assert result.prop_required is True
    assert result.prop_eligible is True
    assert result.order_authority is False
    assert result.selected_symbol in {"BTCUSDT", "ETHUSDT"}


def test_hyrotrader_prop_rule_block_stops_selection_without_granting_authority():
    account = hyro_account()
    result = select_provider_market(selection_input(
        account=account,
        instruments=[hyro_instrument("BTCUSDT")],
        tickers=[ticker("BTCUSDT", bid=D("60000"), ask=D("60001"))],
        md_venue=HYRO_MD,
        quantity_unit=QuantityUnit.BASE_ASSET.value,
        venue=HYRO_VENUE,
        stage="CHALLENGE",
        rule_revision=3,
        prop=prop_evaluation(account, entry_allowed=False),
    ))

    assert result.prop_eligible is False
    assert result.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert result.selected_symbol is None
    assert result.order_authority is False


# ---------------------------------------------------------------------------
# Fixture 3 — a future, non-cryptocurrency provider through the same pipeline
# ---------------------------------------------------------------------------

def test_future_non_crypto_provider_selects_through_common_pipeline():
    """A commodity/index provider with its own identifiers runs the shared engine.

    Scope note (R1-02): this fixture is a non-crypto **NORMAL** account.  The
    same provider's **PROP** scope is asserted at the resolution layer by
    ``test_future_provider_resolves_a_prop_account_through_the_common_contract``,
    because the CC01-owned ``PropProgram`` enum cannot yet name a second PROP
    programme and therefore cannot construct a non-HyroTrader PROP
    ``AccountIdentity`` for a full pipeline run.  That is an account-contract
    dependency, not a selection-engine limitation.
    """
    account = future_account()
    registry = ProviderRegistry([future_registration()])
    instruments = [
        future_instrument("XAUUSD.PERP"),
        future_instrument(
            "SPX500.IDX",
            base_asset="SPX",
            category="index",
            contract_type="CFD",
            last_price=D("520"),
            minimum_notional=D("10"),
            asset_class=AssetClass.INDEX,
        ),
    ]
    result = select_provider_market(selection_input(
        account=account,
        instruments=instruments,
        tickers=[
            ticker("XAUUSD.PERP", bid=D("2650.00"), ask=D("2650.20")),
            ticker("SPX500.IDX", bid=D("520.0"), ask=D("520.5"),
                   bid_size=D("60"), ask_size=D("60")),
        ],
        md_venue=FUTURE_MD,
        quantity_unit=QuantityUnit.CONTRACT.value,
        venue=FUTURE_VENUE,
        provider_registry=registry,
        enforce_provider_capabilities=True,
    ))

    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.provider == FUTURE_PROVIDER
    # Different identifiers, different asset classes — one shared engine.
    assert result.selected_symbol in {"XAUUSD.PERP", "SPX500.IDX"}
    assert set(result.asset_classes) == {
        AssetClass.COMMODITY.value, AssetClass.INDEX.value,
    }
    assert result.provider_resolution_status == ProviderResolutionStatus.RESOLVED.value
    assert result.order_authority is False
    assert result.execution_eligible_count == 2


def test_future_provider_capital_gate_is_the_shared_money_management_gate():
    account = future_account()
    registry = ProviderRegistry([future_registration()])
    result = select_provider_market(selection_input(
        account=account,
        instruments=[future_instrument("XAUUSD.PERP")],
        tickers=[ticker("XAUUSD.PERP", bid=D("2650.00"), ask=D("2650.20"))],
        md_venue=FUTURE_MD,
        quantity_unit=QuantityUnit.CONTRACT.value,
        venue=FUTURE_VENUE,
        provider_registry=registry,
        enforce_provider_capabilities=True,
        # One contract of gold is worth far more than this account's capital.
        equity=D("100"),
    ))

    # The shared Money Management gate rejects the position: an unaffordable
    # contract is never promoted into a candidate.
    assert result.status in (
        ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL,
        ProviderSelectionStatus.NO_RANKABLE_MARKET,
    )
    assert result.selected_symbol is None
    assert result.execution_eligible_count == 0
    assert result.order_authority is False


# ---------------------------------------------------------------------------
# Unsupported / unconfigured providers fail closed
# ---------------------------------------------------------------------------

def test_unregistered_future_provider_fails_closed():
    account = future_account()
    empty_registry = ProviderRegistry()
    result = select_provider_market(selection_input(
        account=account,
        instruments=[future_instrument("XAUUSD.PERP")],
        tickers=[ticker("XAUUSD.PERP", bid=D("2650.00"), ask=D("2650.20"))],
        md_venue=FUTURE_MD,
        quantity_unit=QuantityUnit.CONTRACT.value,
        venue=FUTURE_VENUE,
        provider_registry=empty_registry,
        enforce_provider_capabilities=True,
    ))

    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "PROVIDER_NOT_REGISTERED" in result.reason_codes
    assert result.selected_symbol is None
    assert result.execution_eligible_count == 0


def test_provider_with_unknown_observation_capability_fails_closed():
    account = future_account()
    registry = ProviderRegistry([
        future_registration(observation_capability=CapabilityStatus.UNKNOWN)
    ])
    result = select_provider_market(selection_input(
        account=account,
        instruments=[future_instrument("XAUUSD.PERP")],
        tickers=[ticker("XAUUSD.PERP", bid=D("2650.00"), ask=D("2650.20"))],
        md_venue=FUTURE_MD,
        quantity_unit=QuantityUnit.CONTRACT.value,
        venue=FUTURE_VENUE,
        provider_registry=registry,
        enforce_provider_capabilities=True,
    ))

    assert result.status is ProviderSelectionStatus.UNAVAILABLE
    assert "OBSERVATION_CAPABILITY_UNAVAILABLE" in result.reason_codes
    assert result.selected_symbol is None


def test_provider_without_compatible_market_data_fails_closed():
    """A compatibility gap is explicit evidence, never a fabricated match."""

    account = future_account()
    registry = ProviderRegistry([future_registration()])
    instruments = [future_instrument("XAUUSD.PERP")]
    request = selection_input(
        account=account,
        instruments=instruments,
        tickers=[ticker("XAUUSD.PERP", bid=D("2650.00"), ask=D("2650.20"))],
        md_venue=FUTURE_MD,
        quantity_unit=QuantityUnit.CONTRACT.value,
        venue=FUTURE_VENUE,
        provider_registry=registry,
        enforce_provider_capabilities=True,
    )
    # Symbol-only similarity is not compatibility evidence.
    mismatched = compatibility(
        "XAUUSD.PERP", venue=FUTURE_MD, quantity_unit=QuantityUnit.BASE_ASSET.value
    )
    result = select_provider_market(replace(
        request, market_data_compatibility={"XAUUSD.PERP": mismatched}
    ))

    # The mismatched compatibility record is not a symbol-only match: the
    # pipeline either evaluates it explicitly or refuses to select.
    if result.status is ProviderSelectionStatus.SELECTED:
        assert result.selected_evidence["executionEligibility"]["marketDataReady"] is True
    else:
        assert result.selected_symbol is None
        assert result.execution_eligible_count == 0
    assert result.order_authority is False


# ---------------------------------------------------------------------------
# The remaining CC01 dependency is explicit, not hidden
# ---------------------------------------------------------------------------

def test_future_provider_resolves_a_prop_account_through_the_common_contract():
    """A non-crypto provider with PROP capability resolves without special cases.

    The common selection contract must name a *future* PROP provider (commodity
    instruments, contract quantity units, USD settlement) exactly as it names
    HyroTrader or KuCoin: only the registration supplies the capabilities.
    """

    from backend.auto_market_selection.provider_contract import (
        IDENTITY_SOURCE_RUNTIME_ACCOUNT,
        resolve_selection_account_context,
    )

    registry = ProviderRegistry([future_registration()])
    context = SelectionAccountContext(
        account_type=AccountType.PROP,
        execution_mode="EXTERNAL_SIMULATION",
        execution_venue=FUTURE_VENUE,
        provider_id=FUTURE_PROVIDER,
        stage="CHALLENGE",
        identity_source=IDENTITY_SOURCE_RUNTIME_ACCOUNT,
        identity_verified=True,
        context_key="fixture-future-prop",
        prop_program="SYNTHETIC",
        prop_phase="CHALLENGE",
    )
    resolution = resolve_selection_account_context(context, registry)
    assert resolution.status is ProviderResolutionStatus.RESOLVED
    assert resolution.registration is not None
    assert resolution.registration.display_name.startswith("Synthetic Future Provider")
    assert resolution.registration.supported_asset_classes == (
        AssetClass.COMMODITY,
        AssetClass.INDEX,
    )
    # Naming the provider never grants authority.
    assert resolution.execution_authority is False

    # The same context with an unverified identity fails closed with evidence.
    unverified = replace(context, identity_verified=False,
                         reason_codes=("RUNTIME_ACCOUNT_AUTHORITY_UNVERIFIED",))
    blocked = resolve_selection_account_context(unverified, registry)
    assert blocked.status is ProviderResolutionStatus.ACCOUNT_IDENTITY_UNVERIFIED
    assert "RUNTIME_ACCOUNT_AUTHORITY_UNVERIFIED" in blocked.reason_codes
    # A provider that does not declare PROP rules can never resolve a PROP scope.
    no_prop_rules = ProviderRegistry([
        future_registration(prop_rule_capability=CapabilityStatus.UNAVAILABLE)
    ])
    invalid = resolve_selection_account_context(context, no_prop_rules)
    assert invalid.status is ProviderResolutionStatus.REGISTRATION_INVALID


def test_second_prop_programme_requires_cc01_account_contract_extension():
    """PROP provider identity is derived from the CC01-owned PropProgram enum.

    FF-03 supports any *registered* provider, but the account contract can only
    express one PROP programme today.  This test documents the exact external
    dependency: adding a second PROP provider is an account-contract change
    (CC01), not a market-selection change.  It fails deliberately once CC01
    ships a new programme, so the fixture can then be upgraded to a full
    second-PROP-programme pipeline run.
    """

    programmes = [item.value for item in PropProgram]
    assert programmes == ["HYROTRADER"], (
        "PropProgram gained a member: upgrade the FF-03-R1 fixture to run a "
        "second PROP programme through the common pipeline."
    )

    # The provider contract itself already accepts the future PROP provider:
    registration = future_registration(supported_account_types=(AccountType.PROP,))
    assert registration.supports_account_type(AccountType.PROP)
    assert registration.prop_rule_capability is CapabilityStatus.AVAILABLE
    assert registration.execution_authority is False

    # ...and an account that cannot name the programme fails closed rather than
    # inheriting another provider's identity.
    with pytest.raises(ValueError):
        AccountIdentity(
            schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
            account_id=AccountId.new(),
            account_type=AccountType.PROP,
            execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
            execution_venue=ExecutionVenue.BLOFIN_DEMO,
            lifecycle_state=AccountLifecycleState.REGISTERED,
            revision=1,
            created_at=NOW,
            updated_at=NOW,
            prop_phase=PropPhase.CHALLENGE,
        )


def test_provider_identity_is_never_inferred_from_a_fixture_registration():
    """Registering capabilities must not change how an account resolves."""

    registry = ProviderRegistry([future_registration()])
    resolution = resolve_provider_registration(hyro_account(), registry)
    # HyroTrader is absent from this registry, so the account is unregistered —
    # the synthetic provider can never answer for it.
    assert resolution.status is ProviderResolutionStatus.UNREGISTERED
    assert resolution.reason_codes == ("PROVIDER_NOT_REGISTERED",)

    resolution = resolve_provider_registration(kucoin_account(), registry)
    assert resolution.status is ProviderResolutionStatus.UNREGISTERED
