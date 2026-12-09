"""KuCoin common market-data producer for the Hyro market-analysis pipeline.

Work CC reuses the existing TradingAI KuCoin public market-data pipeline for
common market analysis (Market Selection, Microstructure, Micro Edge, Trading
Cycle).  This module is the explicit boundary that turns an existing KuCoin
public snapshot into a CC ``MarketObservation`` while keeping the market-data
source and the execution provider fully separated:

* ``MarketObservation.data_venue`` is the KuCoin feed (``KUCOIN_FUTURES_PUBLIC``).
* ``MarketObservation.venue`` and the attached execution ``InstrumentContract``
  stay ``HYRO_MCP``.
* KuCoin contract metadata (lot size, tick, multiplier, max leverage) is never
  copied into the Hyro execution contract.  The caller supplies the official
  Hyro execution contracts (from the Hyro universe) so market-data source and
  execution provider remain explicit and never conflated.

No credential, HTTP client, MCP mutation or order path exists here.  Live
source contracts that are not established remain injected dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Mapping, Optional, Protocol, Sequence

from backend.auto_market_selection.provider_selection import (
    MarketDataCompatibility,
)
from backend.market.kucoin_futures_public import (
    FuturesTicker,
    canonicalize_futures_symbol,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    InstrumentContract,
    MarketObservation,
    PRODUCER_LIVE_OBSERVATION,
)


KUCOIN_MARKET_DATA_VENUE = "KUCOIN_FUTURES_PUBLIC"
KUCOIN_PUBLIC_SNAPSHOT_PROVENANCE = "KUCOIN_FUTURES_PUBLIC_SNAPSHOT"


def _utc(name: str, value: object) -> datetime:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise TypeError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _decimal(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except Exception:
        return None
    return parsed if parsed.is_finite() else None


@dataclass(frozen=True)
class KucoinMarketSnapshot:
    """One normalized KuCoin public top-of-book snapshot (no raw payload)."""

    symbol: str
    exchange_symbol: str
    observed_at: datetime
    best_bid: Optional[Decimal] = None
    best_ask: Optional[Decimal] = None
    bid_size: Optional[Decimal] = None
    ask_size: Optional[Decimal] = None
    last_price: Optional[Decimal] = None
    activity_metric: Optional[Decimal] = None
    sequence: Optional[int] = None
    data_venue: str = KUCOIN_MARKET_DATA_VENUE
    provenance: str = KUCOIN_PUBLIC_SNAPSHOT_PROVENANCE

    def __post_init__(self) -> None:
        canonical = canonicalize_futures_symbol(self.symbol)
        object.__setattr__(self, "symbol", canonical)
        object.__setattr__(
            self, "exchange_symbol", canonicalize_futures_symbol(self.exchange_symbol)
        )
        object.__setattr__(self, "observed_at", _utc("observed_at", self.observed_at))
        for name in (
            "best_bid", "best_ask", "bid_size", "ask_size", "last_price",
            "activity_metric",
        ):
            object.__setattr__(self, name, _decimal(getattr(self, name)))
        if self.sequence is not None and (
            isinstance(self.sequence, bool)
            or not isinstance(self.sequence, int)
            or self.sequence < 0
        ):
            raise ValueError("sequence must be a nonnegative integer or None")
        object.__setattr__(
            self, "data_venue", str(self.data_venue).strip().upper()
        )
        object.__setattr__(
            self, "provenance", str(self.provenance).strip() or "UNKNOWN"
        )


def kucoin_snapshot_from_ticker(
    ticker: FuturesTicker,
    *,
    observed_at: datetime,
) -> KucoinMarketSnapshot:
    """Build a normalized KuCoin snapshot from the existing public ticker type.

    This is the reuse point: ``FuturesTicker`` is the KuCoin common pipeline's
    public top-of-book type, produced by ``KucoinFuturesPublicClient`` and
    consumed by ``MarketScanner``.
    """

    if not isinstance(ticker, FuturesTicker):
        raise TypeError("FuturesTicker required")
    return KucoinMarketSnapshot(
        symbol=ticker.exchange_symbol,
        exchange_symbol=ticker.exchange_symbol,
        observed_at=observed_at,
        best_bid=ticker.best_bid,
        best_ask=ticker.best_ask,
        bid_size=ticker.bid_size,
        ask_size=ticker.ask_size,
        last_price=ticker.last_price,
        activity_metric=ticker.volume_activity,
        sequence=None,
    )


class KucoinMarketDataSource(Protocol):
    """Injected normalized KuCoin source; no transport is constructed here."""

    data_venue: str

    def snapshot(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, KucoinMarketSnapshot]: ...


class KucoinMarketDataProducer:
    """Produce KuCoin-venued ``MarketObservation`` for the Hyro analysis cycle.

    ``contracts`` maps a canonical symbol to the official Hyro execution
    contract (from the Hyro universe).  When a contract is missing the produced
    observation carries ``contract=None`` so the selection gate fails closed
    (``EXECUTION_CONTRACT_MISSING``) rather than inventing KuCoin contract
    terms for the Hyro execution route.
    """

    producer_kind = PRODUCER_LIVE_OBSERVATION

    def __init__(
        self,
        source: KucoinMarketDataSource,
        *,
        execution_venue: str = "HYRO_MCP",
        contracts: Optional[Mapping[str, InstrumentContract]] = None,
    ) -> None:
        if source is None or not callable(getattr(source, "snapshot", None)):
            raise TypeError("an explicit KuCoin market-data source is required")
        self.source = source
        self.execution_venue = str(execution_venue).strip().upper() or "HYRO_MCP"
        self.data_venue = str(
            getattr(source, "data_venue", KUCOIN_MARKET_DATA_VENUE)
        ).strip().upper()
        self.contracts = {
            canonicalize_futures_symbol(symbol): contract
            for symbol, contract in dict(contracts or {}).items()
        }

    def produce(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, MarketObservation]:
        at = _utc("now", now)
        produced: dict[str, MarketObservation] = {}
        for symbol in symbols:
            canonical = canonicalize_futures_symbol(symbol)
            snapshots = self.source.snapshot([canonical], now=at)
            snapshot = snapshots.get(canonical)
            if snapshot is None:
                continue
            if snapshot.data_venue != self.data_venue:
                # Explicit provenance mismatch: do not emit a relabelled book.
                continue
            contract = self.contracts.get(canonical)
            produced[canonical] = MarketObservation(
                symbol=canonical,
                contract=contract,
                best_bid=snapshot.best_bid,
                best_ask=snapshot.best_ask,
                bid_size=snapshot.bid_size,
                ask_size=snapshot.ask_size,
                last_price=snapshot.last_price,
                activity_metric=snapshot.activity_metric,
                strategy_features={},
                runtime_context={
                    "symbol": canonical, "contextKey": f"HYRO:{canonical}",
                },
                parameter_authority=None,
                observed_at=snapshot.observed_at,
                venue=self.execution_venue,
                feature_source=snapshot.provenance,
                sequence=snapshot.sequence,
                data_venue=snapshot.data_venue,
                producer_kind=self.producer_kind,
            )
        return produced

    def compatibility(
        self,
        instrument: Any,
        observation: MarketObservation,
        *,
        now: datetime,
        max_age_seconds: int = 60,
        max_price_divergence_percent: Decimal = Decimal("0.5"),
    ) -> MarketDataCompatibility:
        return market_data_compatibility_from_kucoin_observation(
            instrument,
            observation,
            market_data_venue=self.data_venue,
            now=now,
            max_age_seconds=max_age_seconds,
            max_price_divergence_percent=max_price_divergence_percent,
        )


def market_data_compatibility_from_kucoin_observation(
    instrument: Any,
    observation: MarketObservation,
    *,
    market_data_venue: str,
    now: datetime,
    max_age_seconds: int = 60,
    max_price_divergence_percent: Decimal = Decimal("0.5"),
) -> MarketDataCompatibility:
    """KuCoin-venue market-data compatibility evidence.

    Delegates to the venue-agnostic compatibility builder.  The KuCoin venue is
    an accepted market-data venue for the common analysis pipeline; it is never
    an execution venue and never authorizes an order.
    """

    from backend.auto_market_selection.hyro_official_data import (
        market_data_compatibility_from_bybit_observation as _build,
    )

    return _build(
        instrument,
        observation,
        market_data_venue=market_data_venue,
        now=now,
        max_age_seconds=max_age_seconds,
        max_price_divergence_percent=max_price_divergence_percent,
    )


__all__ = [
    "KUCOIN_MARKET_DATA_VENUE",
    "KUCOIN_PUBLIC_SNAPSHOT_PROVENANCE",
    "KucoinMarketSnapshot",
    "KucoinMarketDataSource",
    "KucoinMarketDataProducer",
    "kucoin_snapshot_from_ticker",
    "market_data_compatibility_from_kucoin_observation",
]
