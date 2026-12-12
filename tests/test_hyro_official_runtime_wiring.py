"""Work CC official Hyro/Bybit runtime wiring and offline acceptance.

All official responses, Bybit Demo snapshots and account/PROP inputs are
deterministic fixtures.  No network, credential, MCP call or order is made.
"""

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import importlib.util
from pathlib import Path
from types import SimpleNamespace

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
from backend.auto_market_selection.hyro_official_data import (
    BYBIT_DEMO_DATA_VENUE,
    BybitDemoMarketDataProducer,
    HyroOfficialUniverseProducer,
    OfficialInstrumentAuthority,
    OfficialInstrumentEvidence,
    OfficialUniverseResult,
    market_data_compatibility_from_bybit_observation,
)
from backend.auto_market_selection.provider_selection import (
    MarketDataCompatibilityStatus,
    ProviderSelectionStatus,
)
from backend.auto_market_selection.provider_universe import (
    ProviderInstrument,
    ProviderUniverseSnapshot,
    QuantityUnit,
    UniverseCompleteness,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    AccountView,
    DECISION_ENTER,
    InstrumentContract,
    MarketObservation,
    UNIVERSE_FULL,
    UNIVERSE_PARTIAL,
    UNIVERSE_RESTRICTED,
    UNIVERSE_UNKNOWN,
    UniverseSnapshot,
    instrument_contract_from_row,
    plan_entry_decision,
)
from backend.prop_trading.hyro_provider_runtime import (
    HyroProviderSelectionRuntime,
    OfficialAccountDetail,
    blocked_provider_selection,
    official_account_inputs,
    prop_evaluation_from_authority,
    unknown_prop_evaluation,
)
from backend.prop_trading.hyro_strategy_session import (
    SESSION_MODE_OBSERVATION,
    StrategySessionPolicy,
)
from backend.prop_trading.hyro_session_runner import MODE_NEW, MODE_RESUME, SessionStore
from scripts.cc_hyro_strategy_session_runner import (
    FixtureTransport,
    build_dependencies_from_fixture,
    main,
)


NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
BINDING = "697e0f4443472051103b2d11a739ed63"
D = Decimal
TRIAL = "fixture-trial"
STAGE = "fixture-stage"

_HERE = Path(__file__).parent


def _load(name, filename):
    spec = importlib.util.spec_from_file_location(name, _HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cycle_fixtures = _load(
    "hyro_cycle_runtime_fixtures", "test_hyro_market_strategy_cycle.py"
)


def features_long():
    return {
        "imbalanceStrength": 1.0, "momentumPersistence": 1.0,
        "spreadQuality": 1.0, "liquidityQuality": 1.0,
        "spread": 0.0001, "spreadVolatility": 0.1,
        "buyPressure": 0.8, "sellPressure": 0.2,
        "absorptionDetected": False, "stagnantHeavyFlow": False,
        "fakePressureDetected": False,
        "liquidityInstabilityDebug": {"totalVolume": 100000},
    }


def identity(*, phase=PropPhase.FREE_TRIAL, venue=ExecutionVenue.HYRO_MCP):
    return AccountIdentity(
        schema_version=ACCOUNT_IDENTITY_SCHEMA_VERSION,
        account_id=AccountId.new(),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=venue,
        lifecycle_state=AccountLifecycleState.REGISTERED,
        revision=1,
        created_at=NOW,
        updated_at=NOW,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=phase,
    )


def kucoin_identity():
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


def instrument_row(
    symbol="BTCUSDT", *, qty_step="0.001", min_qty="0.001",
    max_qty="10", min_notional="5", tick="0.1", status="Trading",
    contract_type="LinearPerpetual", include_constraints=True,
):
    row = {
        "symbol": symbol,
        "contractType": contract_type,
        "status": status,
        "contractMultiplier": "1",
    }
    if include_constraints:
        row["lotSizeFilter"] = {
            "qtyStep": qty_step, "minOrderQty": min_qty,
            "maxOrderQty": max_qty, "maxMktOrderQty": max_qty,
            "minNotionalValue": min_notional,
        }
        row["priceFilter"] = {"tickSize": tick}
    return row


def market_row(symbol="BTCUSDT", *, price="40000", activity="1000",
               observed_at=NOW, data_venue=BYBIT_DEMO_DATA_VENUE,
               bid_size="100", ask_size="100"):
    return {
        "instrument": instrument_row(symbol),
        "observedAt": observed_at.isoformat(),
        "lastPrice": price,
        "bestBid": str(D(price) - D("0.05")),
        "bestAsk": str(D(price) + D("0.05")),
        "bidSize": bid_size,
        "askSize": ask_size,
        "activity": activity,
        "features": features_long(),
        "dataVenue": data_venue,
        "category": "linear",
        "contractType": "LinearPerpetual",
        "baseAsset": symbol[:-4] if symbol.endswith("USDT") else symbol,
        "quoteAsset": "USDT",
        "settleAsset": "USDT",
        "maxLeverage": "10",
    }


def evidence(symbol="BTCUSDT", **changes):
    base = OfficialInstrumentEvidence(
        symbol=symbol,
        account_eligible=True,
        account_eligibility_verified=True,
        quantity_unit=QuantityUnit.BASE_ASSET,
        category="linear",
        contract_type="LinearPerpetual",
        base_asset=symbol[:-4] if symbol.endswith("USDT") else symbol,
        quote_asset="USDT",
        settle_asset="USDT",
        trading_status="Trading",
        maximum_leverage=D("10"),
        taker_fee=D("0.0006"),
        last_price=D("40000"),
        observed_at=NOW,
        provenance="FIXTURE_ACCOUNT_RESTRICTIONS",
    )
    return replace(base, **changes)


def authority(ident, items=None, *, revision="fixture-1"):
    items = items if items is not None else [evidence()]
    return OfficialInstrumentAuthority(
        account_id=ident.account_id,
        observed_at=NOW,
        instruments={item.symbol: item for item in items},
        revision=revision,
    )


class FakeReader:
    def __init__(self, snapshot):
        self.snapshot = snapshot

    def fetch(self, *, now=None):
        return self.snapshot


def legacy_snapshot(
    symbol="BTCUSDT", *, status=UNIVERSE_RESTRICTED, provider_complete=False,
    complete=True, observed_at=NOW, rows=None, notes=(),
):
    rows = rows if rows is not None else [instrument_row(symbol)]
    contracts = tuple(
        instrument_contract_from_row(row, observed_at=observed_at, leverage=D("1"))
        for row in rows
    )
    return UniverseSnapshot(
        status=status,
        scope="REGISTERED_ALLOWLIST",
        source="HYRO_MCP:get_instruments",
        account_scope="ACCOUNT_TRIAL_SCOPED",
        observed_at=observed_at,
        complete=complete,
        provider_complete=provider_complete,
        instruments=contracts,
        rejections={},
        pages=1,
        notes=tuple(notes),
    )


def official_producer(
    ident, *, rows=None, status=UNIVERSE_RESTRICTED, provider_complete=False,
    complete=True, observed_at=NOW, items=None, auth=None, rule_revision=3,
    revision="universe-1", reader=None,
):
    reader = reader or FakeReader(
        legacy_snapshot(
            status=status, provider_complete=provider_complete,
            complete=complete, observed_at=observed_at, rows=rows,
        )
    )
    return HyroOfficialUniverseProducer(
        account_identity=ident,
        universe_reader=reader,
        clock=lambda: NOW,
        universe_revision=revision,
        rule_revision=rule_revision,
        instrument_authority=(
            auth if auth is not None else authority(ident, items)
        ),
    )


def policy():
    return StrategySessionPolicy(
        max_cycles=1, session_mode=SESSION_MODE_OBSERVATION,
        symbol_allowlist=("BTCUSDT",),
    )


def account(*, equity="10000", active=True, complete=True, positions=(),
            open_orders=0, violations=0):
    return AccountView(
        complete=complete,
        observed_at=NOW,
        equity=D(equity) if equity is not None else None,
        current_loss=D("0"),
        violation_count=violations,
        target_active=active,
        positions=tuple(positions),
        open_order_count=open_orders,
    )


def detail(**changes):
    base = OfficialAccountDetail(
        available_margin=D("10000"),
        open_exposure=D("0"),
        position_capacity=1,
        pending_orders=0,
        challenge_eligible=True,
        daily_loss_limit=D("500"),
        maximum_drawdown=D("1000"),
        maximum_leverage=D("10"),
        observed_at=NOW,
        freshness="FRESH",
    )
    return replace(base, **changes)


def runtime(
    ident, producer, *, prop_entry=True, prop_freshness="FRESH",
    policy_obj=None, market_venue=BYBIT_DEMO_DATA_VENUE,
    account_detail=None, rule_revision=3, maximum_selection_age_seconds=90,
):
    policy_obj = policy_obj or policy()
    account_detail = account_detail or detail()

    def inputs_provider(*, identity, account, now):
        return official_account_inputs(
            account_identity=identity, account=account,
            detail=account_detail, rule_revision=rule_revision, now=now,
        )

    def prop_provider(*, identity, inputs, now):
        return prop_evaluation_from_authority(
            identity, rule_revision=rule_revision, now=now,
            entry_allowed=prop_entry, freshness=prop_freshness,
        )

    return HyroProviderSelectionRuntime(
        account_identity=ident,
        universe_producer=producer,
        market_data_venue=market_venue,
        account_inputs_provider=inputs_provider,
        prop_evaluation_provider=prop_provider,
        policy=policy_obj,
        clock=lambda: NOW,
        maximum_selection_age_seconds=maximum_selection_age_seconds,
    )


def bybit_producer(rows, *, data_venue=BYBIT_DEMO_DATA_VENUE,
                   execution_venue="HYRO_MCP"):
    source = SimpleNamespace(
        data_venue=data_venue,
        snapshot=lambda symbols, *, now: {
            symbol.upper(): _snapshot(symbol, rows[symbol.upper()], data_venue, now)
            for symbol in symbols if symbol.upper() in rows
        },
    )
    return BybitDemoMarketDataProducer(
        source,
        execution_venue=execution_venue,
        # PHASE C: execution eligibility is opt-in.  This fixture declares a
        # confirmed available-margin basis (``providerSelection.account
        # .availableMargin``), which is the only thing that may authorize an
        # executable size.
        capital_authority=lambda _symbol: True,
    )


def _snapshot(symbol, row, data_venue, now):
    from backend.auto_market_selection.hyro_official_data import (
        BybitDemoMarketSnapshot,
    )

    at = datetime.fromisoformat(
        str(row.get("observedAt") or now.isoformat()).replace("Z", "+00:00")
    )
    return BybitDemoMarketSnapshot(
        symbol=symbol,
        exchange_symbol=symbol,
        observed_at=at,
        best_bid=D(str(row["bestBid"])),
        best_ask=D(str(row["bestAsk"])),
        bid_size=D(str(row["bidSize"])),
        ask_size=D(str(row["askSize"])),
        last_price=D(str(row["lastPrice"])),
        activity_metric=D(str(row.get("activity") or "1000")),
        sequence=int(row.get("sequence") or 1),
        data_venue=data_venue,
        category="linear",
        contract_type="LinearPerpetual",
        base_asset=symbol[:-4],
        quote_asset="USDT",
        settle_asset="USDT",
        quantity_unit=QuantityUnit.BASE_ASSET,
        quantity_step=D("0.001"),
        minimum_quantity=D("0.001"),
        maximum_quantity=D("10"),
        tick_size=D("0.1"),
        minimum_notional=D("5"),
        contract_multiplier=D("1"),
        maximum_leverage=D("10"),
        taker_fee=D("0.0006"),
        trading_status="Trading",
        strategy_features=features_long(),
        runtime_context={"symbol": symbol, "contextKey": f"HYRO:{symbol}"},
        provenance="FIXTURE_BYBIT_DEMO_PUBLIC",
    )


def observations(rows):
    producer = bybit_producer(rows)
    return producer.produce(tuple(rows), now=NOW)


def fixture(overrides=None):
    base = {
        "trialPublicId": TRIAL,
        "stagePublicId": STAGE,
        "targetBindingKey": BINDING,
        "instruments": [instrument_row()],
        "market": {"BTCUSDT": market_row()},
        "positions": [],
        "openOrders": [],
        "metrics": {
            "equityMetrics": {"equity": "10000", "currentLoss": "0"},
            "violations": [],
        },
        "maxObservations": 1,
        "providerSelection": {
            "enabled": True,
            "marketDataVenue": BYBIT_DEMO_DATA_VENUE,
            "universeRevision": "universe-1",
            "ruleRevision": 3,
            "observedAt": NOW.isoformat(),
            "instruments": [{
                "symbol": "BTCUSDT",
                "accountEligible": True,
                "accountEligibilityVerified": True,
                "quantityUnit": "BASE_ASSET",
                "category": "linear",
                "contractType": "LinearPerpetual",
                "baseAsset": "BTC",
                "quoteAsset": "USDT",
                "settleAsset": "USDT",
                "tradingStatus": "Trading",
                "maxLeverage": "10",
                "lastPrice": "40000",
            }],
            "account": {
                "availableMargin": "10000",
                "openExposure": "0",
                "positionCapacity": 1,
                "pendingOrders": 0,
                "challengeEligible": True,
                "freshness": "FRESH",
            },
            "prop": {"entryAllowed": True, "freshness": "FRESH"},
        },
    }
    for key, value in dict(overrides or {}).items():
        base[key] = value
    return base


# ---------------------------------------------------------------------------
# Phase B: official universe producer
# ---------------------------------------------------------------------------

def test_official_universe_normalizes_to_provider_contract():
    ident = identity()
    result = official_producer(ident).fetch(now=NOW)
    snapshot = result.provider_snapshot
    assert snapshot.provider == "HYROTRADER"
    assert snapshot.execution_venue == "HYRO_MCP"
    assert snapshot.stage == "FREE_TRIAL"
    assert snapshot.rule_revision == 3
    assert snapshot.universe_revision == "universe-1"
    assert snapshot.freshness == "FRESH"
    assert snapshot.completeness is UniverseCompleteness.RESTRICTED
    assert result.account_environment == "EXTERNAL_SIMULATION/HYRO_MCP"
    assert result.account_verified is True
    instrument = snapshot.instruments[0]
    assert instrument.symbol == "BTCUSDT"
    assert instrument.quantity_unit is QuantityUnit.BASE_ASSET
    assert instrument.effective_multiplier == D("1")
    assert instrument.account_eligible is True
    assert instrument.quantity_step == D("0.001")
    assert instrument.base_asset == "BTC"
    assert "HYRO_MCP:get_instruments" in instrument.provenance
    assert instrument.structurally_usable is True


def test_full_requires_provider_completeness_and_verified_eligibility():
    ident = identity()
    full = official_producer(
        ident, status=UNIVERSE_FULL, provider_complete=True, complete=True,
    ).fetch(now=NOW)
    assert full.provider_snapshot.completeness is UniverseCompleteness.FULL
    # Same provider-wide list without any verified account eligibility source
    # must never be classified FULL.
    no_authority = HyroOfficialUniverseProducer(
        account_identity=ident,
        universe_reader=FakeReader(legacy_snapshot(
            status=UNIVERSE_FULL, provider_complete=True, complete=True,
        )),
        clock=lambda: NOW,
        universe_revision="universe-1",
        rule_revision=3,
        instrument_authority=None,
    ).fetch(now=NOW)
    assert no_authority.provider_snapshot.completeness is UniverseCompleteness.UNKNOWN


def test_partial_and_unknown_universe_fail_closed():
    ident = identity()
    partial = official_producer(
        ident, status=UNIVERSE_PARTIAL, complete=False,
    ).fetch(now=NOW)
    assert partial.provider_snapshot.completeness is UniverseCompleteness.UNKNOWN
    unknown = official_producer(
        ident, status=UNIVERSE_UNKNOWN, complete=False, rows=[],
        items=[],
    ).fetch(now=NOW)
    assert unknown.provider_snapshot.completeness is UniverseCompleteness.UNKNOWN
    assert unknown.provider_snapshot.instruments == ()


def test_missing_instrument_restrictions_and_cross_account_fail_closed():
    ident = identity()
    no_restrictions = HyroOfficialUniverseProducer(
        account_identity=ident,
        universe_reader=FakeReader(legacy_snapshot()),
        clock=lambda: NOW,
        universe_revision="universe-1",
        rule_revision=3,
        instrument_authority=None,
    ).fetch(now=NOW)
    instrument = no_restrictions.provider_snapshot.instruments[0]
    assert instrument.account_eligible is None
    assert "ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN" in instrument.validation_reason_codes()
    assert no_restrictions.provider_snapshot.completeness is UniverseCompleteness.UNKNOWN

    other = identity()
    cross = official_producer(ident, auth=authority(other)).fetch(now=NOW)
    assert cross.account_verified is False
    assert cross.provider_snapshot.completeness is UniverseCompleteness.UNKNOWN
    assert cross.provider_snapshot.instruments[0].account_eligible is None
    assert "ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE" in cross.reason_codes


def test_cross_provider_account_is_rejected():
    with pytest.raises(ValueError):
        HyroOfficialUniverseProducer(
            account_identity=kucoin_identity(),
            universe_reader=FakeReader(legacy_snapshot()),
            clock=lambda: NOW,
            universe_revision="universe-1",
        )


def test_missing_metadata_blocks_structural_usability():
    ident = identity()
    result = official_producer(
        ident,
        rows=[instrument_row(include_constraints=False)],
        items=[evidence(quantity_unit=QuantityUnit.BASE_ASSET)],
    ).fetch(now=NOW)
    instrument = result.provider_snapshot.instruments[0]
    assert instrument.structurally_usable is False
    selection = runtime(ident, official_producer(
        ident, rows=[instrument_row(include_constraints=False)],
    )).evaluate(
        account=account(),
        universe=result,
        observations=tuple(observations({"BTCUSDT": market_row()}).values()),
        now=NOW,
    )
    assert selection.status is not ProviderSelectionStatus.SELECTED
    assert selection.selected_symbol is None


# ---------------------------------------------------------------------------
# Phase C: Bybit Demo market data / compatibility
# ---------------------------------------------------------------------------

def test_bybit_base_asset_quantity_semantics_are_explicit():
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = observations({"BTCUSDT": market_row()})["BTCUSDT"]
    assert obs.data_venue == BYBIT_DEMO_DATA_VENUE
    assert obs.venue == "HYRO_MCP"
    assert obs.producer_kind == "LIVE_OBSERVATION"
    assert obs.contract.qty_unit == "coin"
    assert obs.contract.contract_multiplier == D("1")
    compatibility = market_data_compatibility_from_bybit_observation(
        universe.provider_snapshot.instruments[0], obs,
        market_data_venue=BYBIT_DEMO_DATA_VENUE, now=NOW,
    )
    assert compatibility.quantity_unit_compatible is True
    assert compatibility.evaluate(now=NOW, max_age_seconds=60)[0] is (
        MarketDataCompatibilityStatus.COMPATIBLE
    )


def test_bybit_observation_cannot_wear_a_kucoin_venue_label():
    """A Bybit book must never be relabelled as KuCoin market data.

    CC07-R3-02: the observation's actual ``data_venue`` must match the
    configured market-data venue.  A Bybit observation handed a
    ``KUCOIN_FUTURES_PUBLIC`` label is provenance spoofing and fails closed.
    """
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = observations({"BTCUSDT": market_row()})["BTCUSDT"]
    assert obs.data_venue == BYBIT_DEMO_DATA_VENUE

    compatibility = market_data_compatibility_from_bybit_observation(
        universe.provider_snapshot.instruments[0], obs,
        market_data_venue="KUCOIN_FUTURES_PUBLIC", now=NOW,
    )
    assert compatibility.source_venue_compatible is False
    assert "SOURCE_VENUE_MISMATCH" in compatibility.reason_codes
    assert compatibility.evaluate(now=NOW, max_age_seconds=60)[0] is (
        MarketDataCompatibilityStatus.INCOMPATIBLE
    )

    rt = runtime(ident, official_producer(ident), market_venue="KUCOIN_FUTURES_PUBLIC")
    selection = rt.evaluate(
        account=account(), universe=universe,
        observations=(obs,), now=NOW,
    )
    assert selection.status is not ProviderSelectionStatus.SELECTED


def test_kucoin_observation_is_compatible_with_kucoin_venue_label():
    """A genuine KuCoin observation is the only thing that may carry the label."""
    from backend.prop_trading.hyro_real_data_decision import kucoin_observations
    from backend.market.kucoin_futures_public import FuturesTicker

    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    kucoin_ticker = FuturesTicker(
        exchange_symbol="BTCUSDT",
        last_price=D("40000"),
        best_bid=D("39999.95"),
        best_ask=D("40000.05"),
        bid_size=D("100"),
        ask_size=D("100"),
        volume_activity=D("1000"),
        timestamp=None,
    )
    obs = kucoin_observations(
        [kucoin_ticker],
        execution_venue="HYRO_MCP",
        now=NOW,
        contracts={"BTCUSDT": universe.legacy.instruments[0]},
    )["BTCUSDT"]
    assert obs.data_venue == "KUCOIN_FUTURES_PUBLIC"

    compatibility = market_data_compatibility_from_bybit_observation(
        universe.provider_snapshot.instruments[0], obs,
        market_data_venue="KUCOIN_FUTURES_PUBLIC", now=NOW,
    )
    assert compatibility.source_venue_compatible is True
    assert compatibility.evaluate(now=NOW, max_age_seconds=60)[0] is (
        MarketDataCompatibilityStatus.COMPATIBLE
    )

    rt = runtime(ident, official_producer(ident), market_venue="KUCOIN_FUTURES_PUBLIC")
    selection = rt.evaluate(
        account=account(), universe=universe,
        observations=(obs,), now=NOW,
    )
    assert "SOURCE_VENUE_MISMATCH" not in {
        str(code) for code in selection.reason_codes
    }


def test_stale_or_invalid_market_data_blocks_selection():
    ident = identity()
    stale_row = market_row(observed_at=NOW - timedelta(seconds=300))
    stale_obs = observations({"BTCUSDT": stale_row})["BTCUSDT"]
    universe = official_producer(ident).fetch(now=NOW)
    stale_selection = runtime(ident, official_producer(ident)).evaluate(
        account=account(), universe=universe,
        observations=(stale_obs,), now=NOW,
    )
    assert stale_selection.status is not ProviderSelectionStatus.SELECTED

    invalid_row = market_row()
    invalid_row["bestBid"] = "40000.10"
    invalid_row["bestAsk"] = "40000.00"
    invalid_obs = observations({"BTCUSDT": invalid_row})["BTCUSDT"]
    invalid_selection = runtime(ident, official_producer(ident)).evaluate(
        account=account(), universe=universe,
        observations=(invalid_obs,), now=NOW,
    )
    assert invalid_selection.status is not ProviderSelectionStatus.SELECTED


# ---------------------------------------------------------------------------
# Phase D: MM / PROP authority
# ---------------------------------------------------------------------------

def test_selected_when_all_authorities_pass():
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    result = runtime(ident, official_producer(ident)).evaluate(
        account=account(), universe=universe, observations=obs, now=NOW,
    )
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "BTCUSDT"
    assert result.order_authority is False
    assert result.selected_evidence["orderAuthority"] is False


def test_mm_rejection_blocks_selection():
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    locked = runtime(
        ident, official_producer(ident),
        account_detail=detail(challenge_eligible=False),
    ).evaluate(account=account(active=False), universe=universe, observations=obs, now=NOW)
    assert locked.status is not ProviderSelectionStatus.SELECTED
    assert locked.selected_symbol is None


def test_stale_account_authority_blocks_selection():
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    stale = runtime(
        ident, official_producer(ident),
        account_detail=detail(freshness="STALE"),
    ).evaluate(account=account(), universe=universe, observations=obs, now=NOW)
    assert stale.status is not ProviderSelectionStatus.SELECTED


def test_prop_rejection_blocks_selection():
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    rejected = runtime(
        ident, official_producer(ident), prop_entry=False,
    ).evaluate(account=account(), universe=universe, observations=obs, now=NOW)
    assert rejected.status is not ProviderSelectionStatus.SELECTED
    assert rejected.selected_symbol is None

    unknown = runtime(
        ident, official_producer(ident), prop_freshness="UNKNOWN",
    ).evaluate(account=account(), universe=universe, observations=obs, now=NOW)
    assert unknown.status is not ProviderSelectionStatus.SELECTED


# ---------------------------------------------------------------------------
# Ranked fallback / NO_EXECUTABLE_SYMBOL
# ---------------------------------------------------------------------------

def test_ranked_fallback_skips_account_ineligible_top_candidate():
    ident = identity()
    rows = [
        instrument_row("BTCUSDT"), instrument_row("ETHUSDT"),
    ]
    items = [
        evidence("BTCUSDT", account_eligible=False),
        evidence("ETHUSDT", account_eligible=True, base_asset="ETH", last_price=D("2000")),
    ]
    universe = official_producer(
        ident, rows=rows, items=items,
    ).fetch(now=NOW)
    market = {
        "BTCUSDT": market_row("BTCUSDT", activity="100000"),
        "ETHUSDT": market_row("ETHUSDT", price="2000", activity="1000"),
    }
    obs = tuple(observations(market).values())
    result = runtime(
        ident, official_producer(ident, rows=rows, items=items),
    ).evaluate(account=account(), universe=universe, observations=obs, now=NOW)
    assert result.status is ProviderSelectionStatus.SELECTED
    assert result.selected_symbol == "ETHUSDT"
    assert result.fallback_applied is True
    assert any(
        item["symbol"] == "BTCUSDT" for item in result.skipped_candidates
    )


def test_no_executable_symbol_never_forces_a_symbol():
    ident = identity()
    universe = official_producer(
        ident, items=[evidence(account_eligible=False)],
    ).fetch(now=NOW)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    result = runtime(ident, official_producer(
        ident, items=[evidence(account_eligible=False)],
    )).evaluate(account=account(), universe=universe, observations=obs, now=NOW)
    assert result.status is not ProviderSelectionStatus.SELECTED
    assert result.selected_symbol is None
    decision = plan_entry_decision(
        obs, account=account(), now=NOW, policy=policy(),
        provider_selection=result,
    )
    assert decision.symbol is None


# ---------------------------------------------------------------------------
# Micro Edge / Trading Cycle connection
# ---------------------------------------------------------------------------

def _selected_runtime_result():
    ident = identity()
    universe = official_producer(ident).fetch(now=NOW)
    obs = tuple(observations({"BTCUSDT": market_row()}).values())
    result = runtime(ident, official_producer(ident)).evaluate(
        account=account(), universe=universe, observations=obs, now=NOW,
    )
    assert result.status is ProviderSelectionStatus.SELECTED
    return ident, universe, obs, result


def test_selected_market_reaches_existing_micro_edge():
    _ident, _universe, obs, result = _selected_runtime_result()
    decision = plan_entry_decision(
        obs, account=account(), now=NOW, policy=policy(),
        provider_selection=result,
    )
    assert decision.status == DECISION_ENTER
    assert decision.symbol == "BTCUSDT"
    assert decision.signal is not None
    assert decision.signal.side == "BUY"
    assert decision.quantity is not None and decision.quantity > 0


def test_selected_market_drives_existing_cycle_with_fake_execution():
    _ident, universe, obs, result = _selected_runtime_result()
    transport = cycle_fixtures.SyntheticTransport()
    btc = cycle_fixtures._observation("BTCUSDT", "40000")
    ports = cycle_fixtures.FixturePort(transport, {"BTCUSDT": btc})
    report = cycle_fixtures.run_strategy_cycle(
        ports=ports,
        observations=[btc],
        now=cycle_fixtures.NOW,
        policy=cycle_fixtures.POLICY,
        provider_selection=result,
    )
    assert report.status == cycle_fixtures.CYCLE_COMPLETED, report.to_dict()
    assert report.symbol == "BTCUSDT"
    assert report.mutations["place"] == 1
    assert len(transport.count("place_order")) == 1
    assert transport.count("place_order")[0][1]["symbol"] == "BTCUSDT"


# ---------------------------------------------------------------------------
# Execution-time revalidation / invalidation
# ---------------------------------------------------------------------------

def test_execution_time_revalidation_and_revision_invalidation():
    ident, universe, obs, result = _selected_runtime_result()
    rt = runtime(ident, official_producer(ident))
    gate = rt.revalidate(
        result, account=account(), observations=obs, universe=universe, now=NOW,
    )
    assert gate["actionable"] is True
    assert gate["orderAuthority"] is False

    changed = OfficialUniverseResult(
        provider_snapshot=replace(
            universe.provider_snapshot, universe_revision="universe-2",
        ),
        legacy=universe.legacy,
        account_environment=universe.account_environment,
        challenge_stage=universe.challenge_stage,
        account_verified=universe.account_verified,
        restriction_revision=universe.restriction_revision,
    )
    gate = rt.revalidate(
        result, account=account(), observations=obs, universe=changed, now=NOW,
    )
    assert gate["actionable"] is False
    assert "SELECTION_CONTEXT_CHANGED" in gate["reasons"]

    stale = runtime(
        ident, official_producer(ident), maximum_selection_age_seconds=-1,
    ).revalidate(
        result, account=account(), observations=obs, universe=universe, now=NOW,
    )
    assert stale["actionable"] is False
    assert "SELECTION_STALE" in stale["reasons"]


def test_blocked_provider_selection_keeps_no_symbol_or_authority():
    _ident, _universe, _obs, result = _selected_runtime_result()
    blocked = blocked_provider_selection(result, ("MM_ENTRY_LOCKED",))
    assert blocked.status is ProviderSelectionStatus.NO_EXECUTABLE_SYMBOL
    assert blocked.selected_symbol is None
    assert blocked.to_dict()["orderAuthority"] is False


# ---------------------------------------------------------------------------
# Phase E/F: session runner wiring, restart safety, no mutation escalation
# ---------------------------------------------------------------------------

def test_session_runner_uses_official_provider_and_is_restart_safe(tmp_path):
    deps = build_dependencies_from_fixture(
        fixture(), session_mode=SESSION_MODE_OBSERVATION,
        store=SessionStore(tmp_path / "sessions"), clock=lambda: NOW,
    )
    assert deps.provider_selection_runtime is not None
    code = main(
        ["--mode", MODE_NEW, "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=deps,
    )
    assert code == 0
    state = deps.store.load()
    assert state["status"] == "COMPLETE"
    cycle = state["cycles"][0]
    assert cycle["providerSelectionStatus"] == "SELECTED"
    assert cycle["providerSelectedSymbol"] == "BTCUSDT"
    assert cycle["providerSelectionGate"]["actionable"] is True
    assert cycle["providerSelectionGate"]["orderAuthority"] is False
    assert cycle["mutationCounts"] == {"place": 0, "cancel": 0, "close": 0}

    # Restart/resume must not duplicate the cycle or reopen order authority.
    resume = build_dependencies_from_fixture(
        fixture(), session_mode=SESSION_MODE_OBSERVATION,
        store=deps.store, clock=lambda: NOW,
    )
    code = main(
        ["--mode", MODE_RESUME, "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=resume,
    )
    assert code == 0
    state_after = deps.store.load()
    assert state_after["status"] == "COMPLETE"
    assert len(state_after["cycles"]) == 1
    assert state_after["cycles"][0]["mutationCounts"] == {
        "place": 0, "cancel": 0, "close": 0,
    }


def test_official_session_uses_only_read_tools_and_no_mutations(tmp_path):
    deps = build_dependencies_from_fixture(
        fixture(), session_mode=SESSION_MODE_OBSERVATION,
        store=SessionStore(tmp_path / "sessions"), clock=lambda: NOW,
    )
    transport = deps.ports.transport
    inner = getattr(transport, "_transport", transport)
    main(
        ["--mode", MODE_NEW, "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=deps,
    )
    tool_names = {name for name, _args in inner.calls}
    assert tool_names <= {
        "get_challenge", "get_stage_metrics", "get_instruments",
        "list_open_positions", "list_positions", "list_open_orders",
    }
    assert not {"place_order", "close_position", "preview_order",
                "cancel_order", "set_leverage"}.intersection(tool_names)
    assert getattr(transport, "rejected", []) == []


def test_session_stops_when_official_universe_has_no_execution_symbols(tmp_path):
    section = dict(fixture()["providerSelection"])
    section["instruments"] = []
    bad = fixture({"providerSelection": section})
    deps = build_dependencies_from_fixture(
        bad, session_mode=SESSION_MODE_OBSERVATION,
        store=SessionStore(tmp_path / "sessions"), clock=lambda: NOW,
    )
    code = main(
        ["--mode", MODE_NEW, "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=deps,
    )
    # Observation-only session completes with no forced symbol because account
    # eligibility is unverified for every instrument.
    state = deps.store.load()
    assert state["status"] in {"COMPLETE", "STOPPED"}
    if state["cycles"]:
        assert state["cycles"][0]["providerSelectedSymbol"] is None
    assert code in (0, 3)


def test_fixture_mode_without_provider_selection_remains_unchanged(tmp_path):
    plain = fixture()
    plain.pop("providerSelection")
    deps = build_dependencies_from_fixture(
        plain, session_mode=SESSION_MODE_OBSERVATION,
        store=SessionStore(tmp_path / "sessions"), clock=lambda: NOW,
    )
    assert deps.provider_selection_runtime is None
    assert main(
        ["--mode", MODE_NEW, "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=deps,
    ) == 0


def test_execution_revalidation_rejects_a_different_account():
    from backend.auto_market_selection.work_cc_provider_bridge import (
        revalidate_provider_selection_at_execution,
    )

    ident, _universe, _obs, result = _selected_runtime_result()
    other = identity()
    gate = revalidate_provider_selection_at_execution(
        result,
        account_identity=other,
        now=NOW,
        max_age_seconds=90,
        mm_entry_allowed=True,
        prop_eligible=True,
        liquidity_status="SUFFICIENT",
        market_data_venue=BYBIT_DEMO_DATA_VENUE,
        stage="FREE_TRIAL",
        rule_revision=3,
        universe_revision="universe-1",
    )
    assert gate["actionable"] is False
    assert "SELECTION_CONTEXT_CHANGED" in gate["reasons"]


def test_session_blocks_non_actionable_provider_selection_without_symbol(tmp_path):
    section = dict(fixture()["providerSelection"])
    section["prop"] = {"entryAllowed": False, "freshness": "FRESH"}
    blocked_fixture = fixture({"providerSelection": section})
    deps = build_dependencies_from_fixture(
        blocked_fixture, session_mode=SESSION_MODE_OBSERVATION,
        store=SessionStore(tmp_path / "sessions"), clock=lambda: NOW,
    )
    assert main(
        ["--mode", MODE_NEW, "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=deps,
    ) in (0, 3)
    state = deps.store.load()
    if state["cycles"]:
        cycle = state["cycles"][0]
        assert cycle["providerSelectedSymbol"] is None
        assert cycle["symbol"] is None
        assert cycle["providerSelectionGate"]["actionable"] is False
        assert cycle["mutationCounts"] == {"place": 0, "cancel": 0, "close": 0}
