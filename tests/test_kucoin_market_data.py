"""KuCoin common market-data producer — offline acceptance.

Deterministic fixtures only.  No exchange, MCP, credential, order or network
call is performed.  Verifies the Work CC correction: the common market-analysis
feed is KuCoin while the execution provider stays HYRO_MCP, and KuCoin contract
terms are never copied into the Hyro execution contract.
"""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from backend.auto_market_selection.kucoin_market_data import (
    KUCOIN_MARKET_DATA_VENUE,
    KucoinMarketDataProducer,
    KucoinMarketSnapshot,
    kucoin_snapshot_from_ticker,
    market_data_compatibility_from_kucoin_observation,
)
from backend.auto_market_selection.provider_selection import (
    MarketDataCompatibilityStatus,
)
from backend.auto_market_selection.provider_universe import (
    ProviderInstrument,
    QuantityUnit,
)
from backend.market.kucoin_futures_public import FuturesTicker
from backend.prop_trading.hyro_market_strategy_cycle import (
    InstrumentContract,
    MarketObservation,
    PRODUCER_LIVE_OBSERVATION,
)


NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
D = Decimal


def hyro_contract(symbol="BTCUSDT"):
    """Official Hyro execution contract (from the Hyro universe)."""
    return InstrumentContract(
        symbol=symbol,
        exchange_symbol=symbol,
        venue="HYRO_MCP",
        category="linear",
        contract_type="LinearPerpetual",
        qty_unit="coin",
        qty_step=D("0.001"),
        min_qty=D("0.001"),
        max_qty=D("10"),
        tick_size=D("0.1"),
        min_notional=D("5"),
        contract_multiplier=D("1"),
        max_leverage=D("10"),
        taker_fee=D("0.0006"),
        observed_at=NOW,
        source="HYRO_MCP:get_instruments",
    )


def ticker(symbol="BTCUSDT", *, bid="60000", ask="60001"):
    return FuturesTicker(
        exchange_symbol=symbol,
        last_price=(D(bid) + D(ask)) / D("2"),
        best_bid=D(bid),
        best_ask=D(ask),
        bid_size=D("2"),
        ask_size=D("2"),
        volume_activity=D("1000"),
        timestamp=None,
    )


def source(*snapshots):
    by_symbol = {snap.symbol: snap for snap in snapshots}
    return SimpleNamespace(
        data_venue=KUCOIN_MARKET_DATA_VENUE,
        snapshot=lambda symbols, *, now: {
            s: by_symbol[s] for s in symbols if s in by_symbol
        },
    )


def provider_instrument(symbol="BTCUSDT"):
    return ProviderInstrument(
        symbol=symbol,
        exchange_symbol=symbol,
        quantity_unit=QuantityUnit.BASE_ASSET,
        trading_status="Trading",
        category="linear",
        contract_type="LinearPerpetual",
        account_eligible=True,
        quantity_step=D("0.001"),
        minimum_quantity=D("0.001"),
        maximum_quantity=D("10"),
        tick_size=D("0.1"),
        minimum_notional=D("5"),
        base_asset="BTC",
        quote_asset="USDT",
        settle_asset="USDT",
        contract_multiplier=D("1"),
        maximum_leverage=D("10"),
        taker_fee=D("0.0006"),
        last_price=D("60000"),
        observed_at=NOW,
        provenance="HYRO_MCP:get_instruments",
    )


def test_kucoin_snapshot_from_ticker_reuses_common_ticker_type():
    snap = kucoin_snapshot_from_ticker(ticker(), observed_at=NOW)
    assert snap.symbol == "BTCUSDT"
    assert snap.data_venue == KUCOIN_MARKET_DATA_VENUE
    assert snap.best_bid == D("60000")
    assert snap.best_ask == D("60001")
    assert snap.last_price == D("60000.5")


def test_producer_separates_kucoin_data_from_hyro_execution_contract():
    producer = KucoinMarketDataProducer(
        source(kucoin_snapshot_from_ticker(ticker(), observed_at=NOW)),
        contracts={"BTCUSDT": hyro_contract()},
    )
    observations = producer.produce(["BTCUSDT"], now=NOW)
    obs = observations["BTCUSDT"]

    # Market-data venue is KuCoin; execution venue is HYRO_MCP.
    assert obs.data_venue == KUCOIN_MARKET_DATA_VENUE
    assert obs.venue == "HYRO_MCP"
    assert obs.producer_kind == PRODUCER_LIVE_OBSERVATION
    assert obs.best_bid == D("60000")
    assert obs.best_ask == D("60001")

    # The execution contract is the injected Hyro contract, not KuCoin terms.
    assert obs.contract == hyro_contract()
    assert obs.contract.venue == "HYRO_MCP"
    assert obs.contract.source == "HYRO_MCP:get_instruments"


def test_producer_fails_closed_when_hyro_contract_missing():
    producer = KucoinMarketDataProducer(
        source(kucoin_snapshot_from_ticker(ticker(), observed_at=NOW)),
        # No Hyro execution contract supplied.
    )
    obs = producer.produce(["BTCUSDT"], now=NOW)["BTCUSDT"]
    assert obs.contract is None
    assert "EXECUTION_CONTRACT_MISSING" in obs.market_blockers(NOW)


def test_producer_skips_provenance_mismatched_book():
    foreign = KucoinMarketSnapshot(
        symbol="BTCUSDT",
        exchange_symbol="BTCUSDT",
        observed_at=NOW,
        best_bid=D("60000"),
        best_ask=D("60001"),
        data_venue="BYBIT_DEMO_PUBLIC",
    )
    producer = KucoinMarketDataProducer(
        source(foreign), contracts={"BTCUSDT": hyro_contract()},
    )
    assert producer.produce(["BTCUSDT"], now=NOW) == {}


def test_kucoin_compatibility_is_compatible_for_matching_observation():
    producer = KucoinMarketDataProducer(
        source(kucoin_snapshot_from_ticker(ticker(), observed_at=NOW)),
        contracts={"BTCUSDT": hyro_contract()},
    )
    obs = producer.produce(["BTCUSDT"], now=NOW)["BTCUSDT"]
    compatibility = market_data_compatibility_from_kucoin_observation(
        provider_instrument(), obs,
        market_data_venue=KUCOIN_MARKET_DATA_VENUE, now=NOW,
    )
    assert compatibility.market_data_venue == KUCOIN_MARKET_DATA_VENUE
    assert compatibility.contract_compatible is True
    assert compatibility.quantity_unit_compatible is True
    assert compatibility.evaluate(now=NOW, max_age_seconds=60)[0] is (
        MarketDataCompatibilityStatus.COMPATIBLE
    )


def test_kucoin_observations_wires_common_pipeline_to_runtime():
    """The existing KuCoin ticker type flows into the CC runtime call path.

    ``kucoin_observations`` is the runtime reuse point (the KuCoin counterpart
    of ``public_observations`` for the Bybit feed).  It turns the existing
    KuCoin public pipeline's ``FuturesTicker`` into a CC ``MarketObservation``
    with ``data_venue=KUCOIN_FUTURES_PUBLIC`` and ``venue=HYRO_MCP``, attaching
    only the official Hyro execution contract.
    """

    from backend.prop_trading.hyro_real_data_decision import kucoin_observations

    observations = kucoin_observations(
        [ticker()],
        execution_venue="HYRO_MCP",
        now=NOW,
        contracts={"BTCUSDT": hyro_contract()},
    )
    obs = observations["BTCUSDT"]
    assert obs.data_venue == KUCOIN_MARKET_DATA_VENUE
    assert obs.venue == "HYRO_MCP"
    assert obs.contract == hyro_contract()
    assert obs.producer_kind == PRODUCER_LIVE_OBSERVATION

    # Missing official Hyro contract -> fail closed, never KuCoin terms.
    no_contract = kucoin_observations(
        [ticker()], execution_venue="HYRO_MCP", now=NOW,
    )
    assert no_contract["BTCUSDT"].contract is None
    assert "EXECUTION_CONTRACT_MISSING" in no_contract["BTCUSDT"].market_blockers(NOW)
