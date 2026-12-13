"""Official Hyro account/universe -> provider contracts + Bybit Demo data.

This module is the runtime producer boundary requested by Work CC.  It does
**not** select a market, rank candidates, evaluate MM/PROP, size a position or
submit an order.  It only normalizes authoritative observations into the frozen
FF-02 provider contracts (``ProviderUniverseSnapshot`` / ``ProviderInstrument``)
and exposes an explicit Bybit Demo market-data producer plus compatibility
evidence.

Design rules (fail closed):

* Hyro instrument existence is not account eligibility.  ``account_eligible``
  is only set when an injected authoritative instrument-restriction source
  supplies it; otherwise it stays ``None`` and the selection gate rejects it.
* A provider-wide list is never classified ``FULL`` unless the reader reports
  provider completeness *and* every instrument has verified account
  eligibility.
* BYBIT_DEMO market data is a distinct data venue.  It is never relabelled as
  the execution venue, and a symbol match alone never proves compatibility.
* No credential, HTTP client, MCP mutation or order path exists here.  Live
  source contracts that are not established remain injected dependencies.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence, Tuple

from backend.accounts.models import AccountIdentity
from backend.auto_market_selection.provider_selection import (
    MarketDataCompatibility,
    build_market_data_compatibility,
)
from backend.auto_market_selection.provider_universe import (
    HYRO_PROVIDER,
    ProviderInstrument,
    ProviderUniverseSnapshot,
    QuantityUnit,
    UniverseCompleteness,
    account_stage,
    normalize_provider_symbol,
    provider_identity,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    InstrumentContract,
    MarketObservation,
    UNIVERSE_FULL,
    UNIVERSE_PARTIAL,
    UNIVERSE_RESTRICTED,
    UNIVERSE_UNKNOWN,
    UniverseSnapshot,
    PRODUCER_LIVE_OBSERVATION,
)


BYBIT_DEMO_DATA_VENUE = "BYBIT_DEMO_PUBLIC"
BYBIT_DEMO_MARKET_DATA_VENUES = frozenset({
    "BYBIT_DEMO", "BYBIT_DEMO_PUBLIC", "BYBIT_DEMO_MARKET_DATA",
})
KUCOIN_DATA_VENUES = frozenset({
    "KUCOIN", "KUCOIN_FUTURES", "KUCOIN_FUTURES_PUBLIC",
})
OFFICIAL_UNIVERSE_PROVENANCE = "HYRO_MCP:get_instruments"
OFFICIAL_RESTRICTION_PROVENANCE = "HYRO_ACCOUNT_INSTRUMENT_RESTRICTIONS"

_LINEAR_CONTRACT_TYPES = frozenset({"linearperpetual", "perpetual"})


def _utc(name: str, value: object) -> datetime:
    if (
        not isinstance(value, datetime)
        or value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise TypeError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _decimal(value: object) -> Optional[Decimal]:
    if isinstance(value, bool) or not isinstance(
        value, (str, int, float, Decimal)
    ):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _positive(value: Optional[Decimal]) -> Optional[Decimal]:
    return value if value is not None and value > 0 else None


def _text(value: object) -> Optional[str]:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


@dataclass(frozen=True)
class OfficialInstrumentEvidence:
    """Authoritative, account-scoped instrument metadata/restriction evidence.

    A live producer must derive this from a verified official contract.  The
    offline acceptance fixtures instantiate it directly.  ``account_eligible``
    is only trusted when ``account_eligibility_verified`` is true.
    """

    symbol: str
    account_eligible: Optional[bool] = None
    account_eligibility_verified: bool = False
    quantity_unit: Optional[QuantityUnit] = None
    category: Optional[str] = None
    contract_type: Optional[str] = None
    base_asset: Optional[str] = None
    quote_asset: Optional[str] = None
    settle_asset: Optional[str] = None
    trading_status: Optional[str] = None
    maximum_leverage: Optional[Decimal] = None
    maximum_account_leverage: Optional[Decimal] = None
    maker_fee: Optional[Decimal] = None
    taker_fee: Optional[Decimal] = None
    last_price: Optional[Decimal] = None
    observed_at: Optional[datetime] = None
    provenance: str = OFFICIAL_RESTRICTION_PROVENANCE

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbol", normalize_provider_symbol(self.symbol))
        if self.account_eligible is not None and type(self.account_eligible) is not bool:
            raise TypeError("account_eligible must be bool or None")
        if type(self.account_eligibility_verified) is not bool:
            raise TypeError("account_eligibility_verified must be bool")
        if (
            self.account_eligible is not None
            and not self.account_eligibility_verified
        ):
            raise ValueError(
                "unverified account eligibility cannot carry a bool value"
            )
        if self.quantity_unit is not None and not isinstance(
            self.quantity_unit, QuantityUnit
        ):
            object.__setattr__(
                self,
                "quantity_unit",
                QuantityUnit(str(self.quantity_unit).upper()),
            )
        for name in (
            "maximum_leverage", "maximum_account_leverage", "maker_fee",
            "taker_fee", "last_price",
        ):
            object.__setattr__(self, name, _decimal(getattr(self, name)))
        if self.observed_at is not None:
            object.__setattr__(
                self, "observed_at", _utc("observed_at", self.observed_at)
            )
        object.__setattr__(
            self, "provenance", _text(self.provenance) or "UNKNOWN"
        )

    @property
    def effective_leverage_limit(self) -> Optional[Decimal]:
        values = [
            value for value in (self.maximum_leverage, self.maximum_account_leverage)
            if value is not None
        ]
        return min(values) if values else None

    def to_dict(self) -> dict:
        def encoded(value: object) -> object:
            if isinstance(value, Decimal):
                return format(value, "f")
            if isinstance(value, datetime):
                return value.isoformat().replace("+00:00", "Z")
            if isinstance(value, QuantityUnit):
                return value.value
            return value

        return {
            "symbol": self.symbol,
            "accountEligible": self.account_eligible,
            "accountEligibilityVerified": self.account_eligibility_verified,
            "quantityUnit": encoded(self.quantity_unit),
            "category": self.category,
            "contractType": self.contract_type,
            "baseAsset": self.base_asset,
            "quoteAsset": self.quote_asset,
            "settleAsset": self.settle_asset,
            "tradingStatus": self.trading_status,
            "maximumLeverage": encoded(self.maximum_leverage),
            "maximumAccountLeverage": encoded(self.maximum_account_leverage),
            "makerFee": encoded(self.maker_fee),
            "takerFee": encoded(self.taker_fee),
            "lastPrice": encoded(self.last_price),
            "observedAt": encoded(self.observed_at),
            "provenance": self.provenance,
        }


@dataclass(frozen=True)
class OfficialInstrumentAuthority:
    """Account-scoped restriction/metadata snapshot (injected, immutable)."""

    account_id: Any
    observed_at: datetime
    instruments: Mapping[str, OfficialInstrumentEvidence]
    provenance: str = OFFICIAL_RESTRICTION_PROVENANCE
    revision: str = "unversioned"
    reason_codes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        from backend.accounts.models import AccountId

        if not isinstance(self.account_id, AccountId):
            raise TypeError("account_id must be AccountId")
        object.__setattr__(
            self, "observed_at", _utc("observed_at", self.observed_at)
        )
        normalized = {}
        for key, value in dict(self.instruments or {}).items():
            if not isinstance(value, OfficialInstrumentEvidence):
                raise TypeError(
                    "instruments must map to OfficialInstrumentEvidence"
                )
            normalized[normalize_provider_symbol(key)] = value
        object.__setattr__(self, "instruments", normalized)
        object.__setattr__(
            self, "provenance", _text(self.provenance) or "UNKNOWN"
        )
        object.__setattr__(self, "revision", _text(self.revision) or "unversioned")
        object.__setattr__(
            self, "reason_codes", tuple(str(item) for item in self.reason_codes)
        )

    def for_symbol(self, symbol: str) -> Optional[OfficialInstrumentEvidence]:
        return self.instruments.get(normalize_provider_symbol(symbol))


@dataclass(frozen=True)
class OfficialUniverseResult:
    """Provider snapshot plus explicit completeness/account evidence."""

    provider_snapshot: ProviderUniverseSnapshot
    legacy: UniverseSnapshot
    account_environment: str
    challenge_stage: str
    account_verified: bool
    restriction_revision: str
    reason_codes: Tuple[str, ...] = ()

    @property
    def status(self) -> str:
        return self.legacy.status

    @property
    def scope(self) -> str:
        return self.legacy.scope

    @property
    def source(self) -> str:
        return self.legacy.source

    @property
    def account_scope(self) -> str:
        return self.legacy.account_scope

    @property
    def observed_at(self) -> Optional[datetime]:
        return self.legacy.observed_at

    @property
    def complete(self) -> bool:
        return self.legacy.complete

    @property
    def provider_complete(self) -> bool:
        return self.legacy.provider_complete

    @property
    def instruments(self) -> Tuple[InstrumentContract, ...]:
        return self.legacy.instruments

    @property
    def rejections(self) -> Mapping[str, Tuple[str, ...]]:
        return self.legacy.rejections

    @property
    def pages(self) -> int:
        return self.legacy.pages

    @property
    def notes(self) -> Tuple[str, ...]:
        return self.legacy.notes

    @property
    def symbols(self) -> Tuple[str, ...]:
        return self.legacy.symbols

    @property
    def execution_symbols(self) -> Tuple[str, ...]:
        return self.legacy.execution_symbols

    def is_fresh(self, now: datetime, *, max_age_seconds: int) -> bool:
        return self.legacy.is_fresh(now, max_age_seconds=max_age_seconds)

    def to_dict(self) -> dict:
        return {
            "providerSnapshot": self.provider_snapshot.to_dict(),
            "legacyUniverse": self.legacy.to_dict(),
            "accountEnvironment": self.account_environment,
            "challengeStage": self.challenge_stage,
            "accountVerified": self.account_verified,
            "restrictionRevision": self.restriction_revision,
            "reasonCodes": list(self.reason_codes),
        }


def account_environment(account_identity: AccountIdentity) -> str:
    """Preserve the execution mode/venue distinction in one explicit label."""

    if not isinstance(account_identity, AccountIdentity):
        raise TypeError("AccountIdentity required")
    return (
        f"{account_identity.execution_mode.value}/"
        f"{account_identity.execution_venue.value}"
    )


def _account_verified(
    account_identity: AccountIdentity,
    authority: Optional[OfficialInstrumentAuthority],
) -> bool:
    if authority is None:
        return False
    return authority.account_id == account_identity.account_id


def _instrument_from_contract(
    contract: InstrumentContract,
    *,
    evidence: Optional[OfficialInstrumentEvidence],
) -> ProviderInstrument:
    quantity_unit = (
        evidence.quantity_unit
        if evidence is not None and evidence.quantity_unit is not None
        else QuantityUnit.UNKNOWN
    )
    account_eligible = (
        evidence.account_eligible
        if evidence is not None and evidence.account_eligibility_verified
        else None
    )
    # The official reader only returns rows whose provider status is "trading".
    # That filter result is preserved; an explicit evidence value wins.
    trading_status = (
        evidence.trading_status
        if evidence is not None and evidence.trading_status
        else "TRADING"
    )
    maximum_leverage = contract.max_leverage
    account_limit = (
        evidence.effective_leverage_limit if evidence is not None else None
    )
    if account_limit is not None:
        maximum_leverage = (
            account_limit if maximum_leverage is None
            else min(maximum_leverage, account_limit)
        )
    missing: list[str] = []
    if account_eligible is None:
        missing.append("ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN")
    if evidence is None:
        missing.append("OFFICIAL_INSTRUMENT_METADATA_UNAVAILABLE")
    return ProviderInstrument(
        symbol=contract.symbol,
        exchange_symbol=contract.exchange_symbol,
        quantity_unit=quantity_unit,
        trading_status=trading_status,
        category=(
            evidence.category if evidence is not None and evidence.category
            else contract.category
        ),
        contract_type=(
            evidence.contract_type
            if evidence is not None and evidence.contract_type
            else contract.contract_type
        ),
        account_eligible=account_eligible,
        quantity_step=contract.qty_step,
        minimum_quantity=contract.min_qty,
        maximum_quantity=contract.max_qty,
        maximum_market_quantity=None,
        tick_size=contract.tick_size,
        minimum_notional=contract.min_notional,
        base_asset=evidence.base_asset if evidence is not None else None,
        quote_asset=evidence.quote_asset if evidence is not None else None,
        settle_asset=evidence.settle_asset if evidence is not None else None,
        contract_multiplier=contract.contract_multiplier,
        maximum_leverage=maximum_leverage,
        maker_fee=(
            evidence.maker_fee if evidence is not None else None
        ) or None,
        taker_fee=(
            contract.taker_fee
            if contract.taker_fee is not None
            else (evidence.taker_fee if evidence is not None else None)
        ),
        last_price=evidence.last_price if evidence is not None else None,
        observed_at=contract.observed_at,
        provenance=(
            f"{OFFICIAL_UNIVERSE_PROVENANCE}|"
            f"{evidence.provenance if evidence is not None else 'NO_METADATA'}"
        ),
        missing_reason_codes=tuple(missing),
    )


def _legacy_contract(
    instrument: ProviderInstrument, *, execution_venue: str,
) -> InstrumentContract:
    quantity_unit = (
        "coin" if instrument.quantity_unit is QuantityUnit.BASE_ASSET else None
    )
    return InstrumentContract(
        symbol=instrument.symbol,
        exchange_symbol=instrument.exchange_symbol,
        venue=execution_venue,
        category=instrument.category,
        contract_type=instrument.contract_type,
        qty_unit=quantity_unit,
        qty_step=instrument.quantity_step,
        min_qty=instrument.minimum_quantity,
        max_qty=instrument.maximum_quantity,
        tick_size=instrument.tick_size,
        min_notional=instrument.minimum_notional,
        contract_multiplier=instrument.effective_multiplier,
        max_leverage=instrument.maximum_leverage,
        taker_fee=instrument.taker_fee,
        leverage=None,
        observed_at=instrument.observed_at,
        source=instrument.provenance,
    )


def _completeness(
    legacy: UniverseSnapshot,
    instruments: Sequence[ProviderInstrument],
    *,
    account_verified: bool,
) -> UniverseCompleteness:
    if not account_verified or not instruments:
        return UniverseCompleteness.UNKNOWN
    if legacy.status == UNIVERSE_UNKNOWN or not legacy.complete:
        return UniverseCompleteness.UNKNOWN
    eligibility_known = all(
        item.account_eligible is not None for item in instruments
    )
    if legacy.provider_complete and legacy.status == UNIVERSE_FULL:
        return (
            UniverseCompleteness.FULL if eligibility_known
            else UniverseCompleteness.UNKNOWN
        )
    if legacy.status == UNIVERSE_RESTRICTED:
        return UniverseCompleteness.RESTRICTED
    if legacy.status == UNIVERSE_PARTIAL:
        return UniverseCompleteness.PARTIAL
    return UniverseCompleteness.UNKNOWN


class HyroOfficialUniverseProducer:
    """Normalize the official Hyro universe into the frozen provider contract.

    ``universe_reader`` is the existing read-only official reader (for example
    ``HyroUniverseProvider``).  ``instrument_authority`` is the separately
    verified account instrument-restriction source.  When that source is absent
    the universe is still observed but cannot authorize a trade.
    """

    def __init__(
        self,
        *,
        account_identity: AccountIdentity,
        universe_reader: Any,
        clock: Any,
        universe_revision: str,
        rule_revision: Optional[int] = None,
        instrument_authority: Optional[OfficialInstrumentAuthority] = None,
        source: str = OFFICIAL_UNIVERSE_PROVENANCE,
        max_age_seconds: int = 120,
        legacy_execution_venue: str = "HYRO_MCP",
    ) -> None:
        if not isinstance(account_identity, AccountIdentity):
            raise TypeError("AccountIdentity required")
        if provider_identity(account_identity) != HYRO_PROVIDER:
            raise ValueError("OFFICIAL_UNIVERSE_PROVIDER_MISMATCH")
        if not isinstance(universe_revision, str) or not universe_revision.strip():
            raise ValueError("universe_revision required")
        if rule_revision is not None and (
            isinstance(rule_revision, bool)
            or not isinstance(rule_revision, int)
            or rule_revision < 1
        ):
            raise ValueError("rule_revision must be a positive integer or None")
        self.account_identity = account_identity
        self.universe_reader = universe_reader
        self.clock = clock
        self.universe_revision = universe_revision.strip()
        self.rule_revision = rule_revision
        self.instrument_authority = instrument_authority
        self.source = source
        self.max_age_seconds = max(1, int(max_age_seconds))
        self.legacy_execution_venue = legacy_execution_venue
        self._last: Optional[OfficialUniverseResult] = None

    @property
    def last_result(self) -> Optional[OfficialUniverseResult]:
        return self._last

    def _now(self, now: Optional[datetime]) -> datetime:
        value = now if now is not None else self.clock()
        return _utc("now", value)

    def fetch(self, *, now: Optional[datetime] = None) -> OfficialUniverseResult:
        at = self._now(now)
        try:
            legacy = self.universe_reader.fetch(now=at)
        except Exception:
            legacy = UniverseSnapshot(
                status=UNIVERSE_UNKNOWN,
                scope="REGISTERED_ALLOWLIST",
                source=self.source,
                account_scope="ACCOUNT_TRIAL_SCOPED",
                observed_at=at,
                complete=False,
                provider_complete=False,
                instruments=(),
                rejections={},
                pages=0,
                notes=("UNIVERSE_READ_FAILED",),
            )
        account_verified = _account_verified(
            self.account_identity, self.instrument_authority
        )
        reason_codes: list[str] = []
        if not account_verified:
            reason_codes.append("ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE")
        instruments: list[ProviderInstrument] = []
        rejections = dict(getattr(legacy, "rejections", {}) or {})
        for contract in legacy.instruments:
            evidence = (
                self.instrument_authority.for_symbol(contract.symbol)
                if account_verified else None
            )
            if not account_verified:
                # Cross-account / absent authority: never borrow another
                # account's eligibility or metadata.
                evidence = None
            instrument = _instrument_from_contract(contract, evidence=evidence)
            instruments.append(instrument)
        completeness = _completeness(
            legacy, instruments, account_verified=account_verified
        )
        if not account_verified:
            completeness = UniverseCompleteness.UNKNOWN
        acquired_at = legacy.observed_at or at
        if acquired_at > at:
            # A future acquisition timestamp is invalid evidence; keep the
            # snapshot constructible but explicitly stale.
            acquired_at = at
        freshness = (
            "FRESH"
            if legacy.is_fresh(at, max_age_seconds=self.max_age_seconds)
            else "STALE"
            if legacy.observed_at is not None else "UNKNOWN"
        )
        snapshot = ProviderUniverseSnapshot(
            provider=provider_identity(self.account_identity),
            execution_venue=self.account_identity.execution_venue.value,
            account_id=self.account_identity.account_id,
            stage=account_stage(self.account_identity),
            rule_revision=self.rule_revision,
            universe_revision=self.universe_revision,
            acquired_at=acquired_at,
            evaluated_at=at,
            freshness=freshness,
            provenance=f"{self.source}|ENV={account_environment(self.account_identity)}",
            completeness=completeness,
            instruments=tuple(instruments),
            reason_codes=tuple(reason_codes),
        )
        legacy_contracts = tuple(
            _legacy_contract(item, execution_venue=self.legacy_execution_venue)
            for item in instruments
        )
        normalized_legacy = replace(
            legacy,
            instruments=legacy_contracts,
            rejections=rejections,
        )
        result = OfficialUniverseResult(
            provider_snapshot=snapshot,
            legacy=normalized_legacy,
            account_environment=account_environment(self.account_identity),
            challenge_stage=snapshot.stage,
            account_verified=account_verified,
            restriction_revision=(
                self.instrument_authority.revision
                if self.instrument_authority is not None else "UNAVAILABLE"
            ),
            reason_codes=tuple(reason_codes),
        )
        self._last = result
        return result


# ---------------------------------------------------------------------------
# Bybit Demo market-data producer + compatibility evidence
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BybitDemoMarketSnapshot:
    """One normalized Bybit Demo public market snapshot (no raw payload)."""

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
    data_venue: str = BYBIT_DEMO_DATA_VENUE
    category: Optional[str] = None
    contract_type: Optional[str] = None
    base_asset: Optional[str] = None
    quote_asset: Optional[str] = None
    settle_asset: Optional[str] = None
    quantity_unit: QuantityUnit = QuantityUnit.UNKNOWN
    quantity_step: Optional[Decimal] = None
    minimum_quantity: Optional[Decimal] = None
    maximum_quantity: Optional[Decimal] = None
    tick_size: Optional[Decimal] = None
    minimum_notional: Optional[Decimal] = None
    contract_multiplier: Optional[Decimal] = None
    maximum_leverage: Optional[Decimal] = None
    maker_fee: Optional[Decimal] = None
    taker_fee: Optional[Decimal] = None
    trading_status: Optional[str] = None
    strategy_features: Mapping[str, Any] = None  # type: ignore[assignment]
    runtime_context: Mapping[str, Any] = None  # type: ignore[assignment]
    parameter_authority: Optional[Mapping[str, Any]] = None
    provenance: str = "BYBIT_DEMO_PUBLIC_SNAPSHOT"

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbol", normalize_provider_symbol(self.symbol))
        object.__setattr__(
            self, "exchange_symbol", normalize_provider_symbol(self.exchange_symbol)
        )
        object.__setattr__(
            self, "observed_at", _utc("observed_at", self.observed_at)
        )
        for name in (
            "best_bid", "best_ask", "bid_size", "ask_size", "last_price",
            "activity_metric", "quantity_step", "minimum_quantity",
            "maximum_quantity", "tick_size", "minimum_notional",
            "contract_multiplier", "maximum_leverage", "maker_fee", "taker_fee",
        ):
            object.__setattr__(self, name, _decimal(getattr(self, name)))
        if self.quantity_unit is not None and not isinstance(
            self.quantity_unit, QuantityUnit
        ):
            object.__setattr__(
                self,
                "quantity_unit",
                QuantityUnit(str(self.quantity_unit).upper()),
            )
        if self.sequence is not None and (
            isinstance(self.sequence, bool)
            or not isinstance(self.sequence, int)
            or self.sequence < 0
        ):
            raise ValueError("sequence must be a nonnegative integer or None")
        venue = _text(self.data_venue)
        if not venue:
            raise ValueError("data_venue required")
        object.__setattr__(self, "data_venue", venue.upper())
        object.__setattr__(
            self, "provenance", _text(self.provenance) or "UNKNOWN"
        )
        object.__setattr__(
            self, "strategy_features", dict(self.strategy_features or {})
        )
        object.__setattr__(
            self, "runtime_context", dict(self.runtime_context or {})
        )

    @property
    def structurally_complete(self) -> bool:
        return all(
            value is not None and value > 0
            for value in (
                self.quantity_step, self.minimum_quantity, self.tick_size,
            )
        )


class BybitDemoMarketDataSource(Protocol):
    """Injected normalized source; no transport is constructed here."""

    data_venue: str

    def snapshot(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, BybitDemoMarketSnapshot]: ...


def _bybit_contract(
    snapshot: BybitDemoMarketSnapshot, *, execution_venue: str,
) -> InstrumentContract:
    return InstrumentContract(
        symbol=snapshot.symbol,
        exchange_symbol=snapshot.exchange_symbol,
        venue=execution_venue,
        category=snapshot.category,
        contract_type=snapshot.contract_type,
        qty_unit=(
            "coin" if snapshot.quantity_unit is QuantityUnit.BASE_ASSET else None
        ),
        qty_step=snapshot.quantity_step,
        min_qty=snapshot.minimum_quantity,
        max_qty=snapshot.maximum_quantity,
        tick_size=snapshot.tick_size,
        min_notional=snapshot.minimum_notional,
        contract_multiplier=(
            snapshot.contract_multiplier
            if snapshot.quantity_unit is QuantityUnit.CONTRACT
            else Decimal("1")
            if snapshot.quantity_unit is QuantityUnit.BASE_ASSET else None
        ),
        max_leverage=snapshot.maximum_leverage,
        taker_fee=snapshot.taker_fee,
        observed_at=snapshot.observed_at,
        source=snapshot.provenance,
    )


class BybitDemoMarketDataProducer:
    """Market-data producer that keeps data venue separate from execution.

    The produced ``MarketObservation.venue`` is the execution venue used by the
    Hyro cycle.  ``data_venue`` is the Bybit Demo public feed.  A different venue
    is never silently relabelled as the execution venue.
    """

    producer_kind = PRODUCER_LIVE_OBSERVATION

    def __init__(
        self,
        source: BybitDemoMarketDataSource,
        *,
        execution_venue: str = "HYRO_MCP",
        capital_authority: Callable[[str], bool] | None = None,
    ) -> None:
        self.source = source
        self.execution_venue = str(execution_venue).strip().upper() or "HYRO_MCP"
        self.data_venue = str(
            getattr(source, "data_venue", BYBIT_DEMO_DATA_VENUE)
        ).strip().upper()
        # Whether an executable size is affordable is an *execution* fact, not a
        # market-data fact.  Without an authority that can answer it (a confirmed
        # available-margin source), every observation stays execution-ineligible.
        self.capital_authority = capital_authority

    def _capital_eligible(self, symbol: str) -> bool:
        if self.capital_authority is None:
            return False
        try:
            return self.capital_authority(symbol) is True
        except Exception:
            return False

    def produce(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, MarketObservation]:
        at = _utc("now", now)
        produced: dict[str, MarketObservation] = {}
        for symbol in symbols:
            canonical = normalize_provider_symbol(symbol)
            snapshots = self.source.snapshot([canonical], now=at)
            snapshot = snapshots.get(canonical)
            if snapshot is None:
                continue
            if snapshot.data_venue != self.data_venue:
                # Explicit provenance mismatch: do not emit a relabelled book.
                continue
            contract = _bybit_contract(
                snapshot, execution_venue=self.execution_venue,
            )
            produced[canonical] = MarketObservation(
                symbol=canonical,
                contract=contract,
                best_bid=snapshot.best_bid,
                best_ask=snapshot.best_ask,
                bid_size=snapshot.bid_size,
                ask_size=snapshot.ask_size,
                last_price=snapshot.last_price,
                activity_metric=snapshot.activity_metric,
                strategy_features=dict(snapshot.strategy_features),
                runtime_context=dict(snapshot.runtime_context) or {
                    "symbol": canonical, "contextKey": f"HYRO:{canonical}",
                },
                parameter_authority=(
                    dict(snapshot.parameter_authority)
                    if snapshot.parameter_authority else None
                ),
                observed_at=snapshot.observed_at,
                venue=self.execution_venue,
                feature_source=snapshot.provenance,
                sequence=snapshot.sequence,
                data_venue=snapshot.data_venue,
                producer_kind=self.producer_kind,
                capital_eligible=self._capital_eligible(canonical),
            )
        return produced

    def compatibility(
        self,
        instrument: ProviderInstrument,
        observation: MarketObservation,
        *,
        now: datetime,
        max_age_seconds: int = 60,
        max_price_divergence_percent: Decimal = Decimal("0.5"),
    ) -> MarketDataCompatibility:
        return market_data_compatibility_from_bybit_observation(
            instrument,
            observation,
            market_data_venue=self.data_venue,
            now=now,
            max_age_seconds=max_age_seconds,
            max_price_divergence_percent=max_price_divergence_percent,
        )


def _contract_compatibility(
    instrument: ProviderInstrument,
    observation: MarketObservation,
    *,
    execution_venue: str,
) -> Optional[bool]:
    contract = observation.contract
    if contract is None:
        return False
    if contract.symbol.upper() != instrument.symbol:
        return False
    if contract.venue != execution_venue:
        return False
    if not (
        _text(contract.contract_type)
        and contract.contract_type.strip().lower() in _LINEAR_CONTRACT_TYPES
    ):
        return None
    if (
        instrument.category is not None
        and contract.category is not None
        and instrument.category.lower() != contract.category.lower()
    ):
        return False
    if (
        instrument.contract_type is not None
        and contract.contract_type is not None
        and instrument.contract_type.lower() != contract.contract_type.lower()
    ):
        return False
    return True


def _price_unit_compatible(
    instrument: ProviderInstrument,
    observation: MarketObservation,
) -> Optional[bool]:
    if instrument.quote_asset is None or instrument.settle_asset is None:
        return None
    if instrument.quote_asset != instrument.settle_asset:
        return False
    price = observation.reference_price()
    if price is None or price <= 0:
        return None
    return True


def _price_deviation_validated(
    instrument: ProviderInstrument,
    observation: MarketObservation,
    *,
    max_price_divergence_percent: Decimal,
) -> Optional[bool]:
    reference = observation.reference_price()
    official = instrument.last_price
    if reference is None or official is None or reference <= 0 or official <= 0:
        return None
    divergence = abs(reference - official) / official * Decimal("100")
    return divergence <= max_price_divergence_percent


def market_data_compatibility_from_bybit_observation(
    instrument: ProviderInstrument,
    observation: MarketObservation,
    *,
    market_data_venue: str,
    now: datetime,
    max_age_seconds: int = 60,
    max_price_divergence_percent: Decimal = Decimal("0.5"),
) -> MarketDataCompatibility:
    """Build explicit compatibility; every unproven field stays UNKNOWN."""

    venue = str(market_data_venue).strip().upper()
    # The observation's actual data source venue must match the configured
    # market-data venue.  A Bybit observation handed a KuCoin label is
    # provenance spoofing and must fail closed rather than masquerade as a
    # KuCoin feed.
    actual_source_venue = str(
        getattr(observation, "data_venue", "") or "UNKNOWN"
    ).strip().upper() or "UNKNOWN"
    if actual_source_venue == "UNKNOWN":
        source_venue_compatible: Optional[bool] = None
        source_reason = "SOURCE_VENUE_UNKNOWN"
    elif actual_source_venue != venue:
        source_venue_compatible = False
        source_reason = "SOURCE_VENUE_MISMATCH"
    else:
        source_venue_compatible = True
        source_reason = None

    symbol_compatible = (
        observation.symbol.upper() == instrument.symbol
        and observation.contract is not None
        and observation.contract.symbol.upper() == instrument.symbol
    )
    contract_compatible = _contract_compatibility(
        instrument, observation, execution_venue=observation.venue,
    )
    quantity_unit_compatible: Optional[bool]
    if (
        instrument.quantity_unit is QuantityUnit.BASE_ASSET
        and observation.contract is not None
        and str(observation.contract.qty_unit or "").strip().lower()
        in {"coin", "base", "base_asset", "asset"}
    ):
        quantity_unit_compatible = True
    elif observation.contract is None or instrument.quantity_unit is QuantityUnit.UNKNOWN:
        quantity_unit_compatible = None
    else:
        quantity_unit_compatible = False
    price_unit_compatible = _price_unit_compatible(instrument, observation)
    deviation = _price_deviation_validated(
        instrument,
        observation,
        max_price_divergence_percent=max_price_divergence_percent,
    )
    # The market-data venue label must match the observation's actual source.
    # KuCoin is the common market-analysis feed for Work CC; the execution
    # venue is enforced separately (``MarketObservation.venue`` /
    # ``InstrumentContract.venue`` stay ``HYRO_MCP``).  A KuCoin *execution*
    # fallback remains impossible.
    return build_market_data_compatibility(
        symbol=instrument.symbol,
        market_data_venue=venue,
        observed_at=observation.observed_at,
        provenance=(
            f"{observation.feature_source}|{observation.data_venue}"
        ),
        now=now,
        max_age_seconds=max_age_seconds,
        quantity_unit=instrument.quantity_unit.value,
        price_unit="QUOTE",
        symbol_compatible=symbol_compatible,
        contract_compatible=contract_compatible,
        quantity_unit_compatible=quantity_unit_compatible,
        price_unit_compatible=price_unit_compatible,
        price_deviation_validated=deviation,
        source_venue_compatible=source_venue_compatible,
        reason_codes=(source_reason,) if source_reason else (),
    )


__all__ = [
    "BYBIT_DEMO_DATA_VENUE",
    "BYBIT_DEMO_MARKET_DATA_VENUES",
    "KUCOIN_DATA_VENUES",
    "OFFICIAL_UNIVERSE_PROVENANCE",
    "OFFICIAL_RESTRICTION_PROVENANCE",
    "OfficialInstrumentEvidence",
    "OfficialInstrumentAuthority",
    "OfficialUniverseResult",
    "HyroOfficialUniverseProducer",
    "BybitDemoMarketSnapshot",
    "BybitDemoMarketDataSource",
    "BybitDemoMarketDataProducer",
    "account_environment",
    "market_data_compatibility_from_bybit_observation",
]
