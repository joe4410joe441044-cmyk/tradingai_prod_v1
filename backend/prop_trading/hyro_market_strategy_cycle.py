"""Market Selection -> Microstructure Edge -> existing MM -> Hyro cycle.

This module is the isolated CC connection layer that joins the already existing
components instead of creating a second selector, strategy, money-management
engine or execution route:

* market ranking reuses ``CandidateRankingEngine`` / ``ScannerCycleResult``,
* the trading decision reuses ``MicrostructureEdgeStrategy``,
* position sizing reuses ``backend.money_management.position_risk``,
* the exit decision reuses ``MicrostructureEdgeStrategy.evaluate_exit``,
* the order is submitted through the caller's real BOT manager / shared
  execution contract / Hyro adapter; only the transport may be synthetic.

``MARKET_ELIGIBLE`` and ``EXECUTION_ELIGIBLE`` are deliberately separate.  A
high market score never authorises an order.  Missing, stale, venue-mismatched
or contract-incomplete inputs are never coerced to zero / PASS.

No credential, raw provider payload or Production MM state is used here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_DOWN
from hashlib import sha256
import json
from typing import Any, Mapping, Optional, Protocol, Sequence, Tuple

from backend.auto_market_selection.candidate_ranking import (
    CandidateRankingEngine,
    RankingStatus,
)
from backend.auto_market_selection.market_scanner import (
    ScannerCandidate,
    ScannerCycleResult,
    ScannerStatus,
)
from backend.execution.hyro_read_payload import (
    instrument_constraints as _instrument_constraints,
    next_cursor as _next_cursor,
    rows as _payload_rows,
)
from backend.market.kucoin_futures_public import FuturesContractMetadata
from backend.money_management.position_risk import (
    PositionSizingInput,
    calculate_position_size,
    calculate_risk_budget,
)
from backend.strategy.MicrostructureEdgeStrategy import MicrostructureEdgeStrategy


MARKET_ELIGIBLE = "MARKET_ELIGIBLE"
EXECUTION_ELIGIBLE = "EXECUTION_ELIGIBLE"

SELECTION_SELECTED = "SELECTED"
SELECTION_NO_EXECUTABLE_SYMBOL = "NO_EXECUTABLE_SYMBOL"
SELECTION_NO_RANKABLE_MARKET = "NO_RANKABLE_MARKET"

SIGNAL_LONG = "LONG"
SIGNAL_SHORT = "SHORT"
SIGNAL_NO_TRADE = "NO_TRADE"

DECISION_ENTER = "ENTER"
DECISION_NO_TRADE = "NO_TRADE"
DECISION_NO_EXECUTABLE_SYMBOL = "NO_EXECUTABLE_SYMBOL"
DECISION_NO_VALID_QUANTITY = "NO_VALID_QUANTITY"
DECISION_MM_BLOCK = "MM_BLOCK"
DECISION_DATA_UNAVAILABLE = "DATA_UNAVAILABLE"
DECISION_SYMBOL_CHANGE_BLOCKED = "SYMBOL_CHANGE_BLOCKED"

CYCLE_COMPLETED = "COMPLETED"
CYCLE_EXITED = "EXITED"
CYCLE_HELD = "HELD"
CYCLE_NO_TRADE = "NO_TRADE"
CYCLE_NO_EXECUTABLE_SYMBOL = "NO_EXECUTABLE_SYMBOL"
CYCLE_NO_VALID_QUANTITY = "NO_VALID_QUANTITY"
CYCLE_MM_BLOCK = "MM_BLOCK"
CYCLE_BLOCKED = "BLOCKED"
CYCLE_UNKNOWN = "UNKNOWN"

SLIPPAGE_RESERVE_PERCENT = Decimal("0.05")
DEFAULT_MAX_FEATURE_AGE_SECONDS = 5
DEFAULT_MAX_CONTRACT_AGE_SECONDS = 900
DEFAULT_MAX_ACCOUNT_AGE_SECONDS = 90

UNIVERSE_FULL = "FULL_PROVIDER_SNAPSHOT"
UNIVERSE_RESTRICTED = "RESTRICTED_REGISTERED_UNIVERSE"
UNIVERSE_PARTIAL = "PARTIAL_UNIVERSE"
UNIVERSE_UNKNOWN = "UNKNOWN_UNIVERSE"

UNIVERSE_SCOPE_REGISTERED = "REGISTERED_ALLOWLIST"
UNIVERSE_SCOPE_PROVIDER = "PROVIDER_LIST"

PRODUCER_SYNTHETIC = "SYNTHETIC"
PRODUCER_SAVED_REPLAY = "SAVED_REPLAY"
PRODUCER_LIVE_OBSERVATION = "LIVE_OBSERVATION"
PRODUCER_KINDS = (
    PRODUCER_SYNTHETIC, PRODUCER_SAVED_REPLAY, PRODUCER_LIVE_OBSERVATION,
)


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _encoded(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return _utc(value).isoformat().replace("+00:00", "Z")
    if isinstance(value, Mapping):
        return {str(k): _encoded(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_encoded(item) for item in value]
    return value


@dataclass(frozen=True)
class InstrumentContract:
    """Normalised Hyro instrument boundary; no KuCoin string substitution."""

    symbol: str
    exchange_symbol: str
    venue: str = "HYRO_MCP"
    category: str | None = None
    contract_type: str | None = None
    qty_unit: str | None = None
    qty_step: Decimal | None = None
    min_qty: Decimal | None = None
    max_qty: Decimal | None = None
    tick_size: Decimal | None = None
    min_notional: Decimal | None = None
    contract_multiplier: Decimal | None = None
    max_leverage: Decimal | None = None
    taker_fee: Decimal | None = None
    leverage: Decimal | None = None
    observed_at: datetime | None = None
    source: str = "UNKNOWN"

    def missing_fields(self) -> Tuple[str, ...]:
        required = {
            "qtyStep": self.qty_step,
            "minQty": self.min_qty,
            "maxQty": self.max_qty,
            "tickSize": self.tick_size,
            "minNotional": self.min_notional,
            "contractMultiplier": self.contract_multiplier,
        }
        missing = [name for name, value in required.items() if value is None]
        for name in ("qty_step", "min_qty", "max_qty", "tick_size",
                     "min_notional", "contract_multiplier"):
            value = getattr(self, name)
            if isinstance(value, Decimal) and value <= 0:
                missing.append(name)
        return tuple(dict.fromkeys(missing))

    def execution_blockers(self, *, now: datetime,
                            max_age_seconds: int) -> Tuple[str, ...]:
        blockers: list[str] = []
        if str(self.venue) != "HYRO_MCP":
            blockers.append("EXECUTION_VENUE_MISMATCH")
        if self.missing_fields():
            blockers.append("EXECUTION_CONTRACT_INCOMPLETE")
        if self.observed_at is None:
            blockers.append("EXECUTION_CONTRACT_TIME_UNKNOWN")
        else:
            age = (now - _utc(self.observed_at)).total_seconds()
            if age < 0 or age > max_age_seconds:
                blockers.append("EXECUTION_CONTRACT_STALE")
        if self.leverage is not None and self.max_leverage is not None:
            if self.leverage > self.max_leverage:
                blockers.append("EXECUTION_LEVERAGE_EXCEEDED")
        if self.min_qty is not None and self.max_qty is not None:
            if self.min_qty > self.max_qty:
                blockers.append("EXECUTION_CONTRACT_INCONSISTENT")
        return tuple(blockers)

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "symbol": self.symbol,
            "exchangeSymbol": self.exchange_symbol,
            "venue": self.venue,
            "category": self.category,
            "contractType": self.contract_type,
            "qtyUnit": self.qty_unit,
            "qtyStep": self.qty_step,
            "minQty": self.min_qty,
            "maxQty": self.max_qty,
            "tickSize": self.tick_size,
            "minNotional": self.min_notional,
            "contractMultiplier": self.contract_multiplier,
            "maxLeverage": self.max_leverage,
            "takerFee": self.taker_fee,
            "leverage": self.leverage,
            "observedAt": self.observed_at,
            "source": self.source,
        })


@dataclass(frozen=True)
class MarketObservation:
    """One venue-consistent market snapshot for one symbol."""

    symbol: str
    contract: InstrumentContract | None
    best_bid: Decimal | None
    best_ask: Decimal | None
    bid_size: Decimal | None
    ask_size: Decimal | None
    last_price: Decimal | None
    activity_metric: Decimal | None
    strategy_features: Mapping[str, Any]
    runtime_context: Mapping[str, Any]
    parameter_authority: Mapping[str, Any] | None
    observed_at: datetime
    venue: str = "HYRO_MCP"
    feature_source: str = "UNKNOWN"
    sequence: int | None = None
    # Execution eligibility is opt-in.  A producer that has no authoritative
    # capital / available-margin source must leave this False: equity or balance
    # is never a substitute for an available-margin authority, and a missing
    # authority is an execution block, not an assumption.
    capital_eligible: bool = False
    max_feature_age_seconds: int = DEFAULT_MAX_FEATURE_AGE_SECONDS
    # The market-data source is deliberately a different attribute from the
    # order destination.  ``venue`` is the execution venue; ``data_venue`` is
    # where the book/trade snapshot came from.  They are never assumed equal.
    data_venue: str = "UNKNOWN"
    producer_kind: str = "UNKNOWN"

    def spread(self) -> Decimal | None:
        if self.best_bid is None or self.best_ask is None:
            return None
        return self.best_ask - self.best_bid

    def spread_percent(self) -> Decimal | None:
        spread = self.spread()
        if spread is None or self.best_bid is None or self.best_ask is None:
            return None
        mid = (self.best_bid + self.best_ask) / Decimal("2")
        if mid <= 0:
            return None
        return spread / mid * Decimal("100")

    def reference_price(self) -> Decimal | None:
        if self.last_price is not None and self.last_price > 0:
            return self.last_price
        if self.best_bid is not None and self.best_ask is not None:
            return (self.best_bid + self.best_ask) / Decimal("2")
        return None

    def freshness_seconds(self, now: datetime) -> float:
        return (_utc(now) - _utc(self.observed_at)).total_seconds()

    def market_blockers(self, now: datetime) -> Tuple[str, ...]:
        blockers: list[str] = []
        age = self.freshness_seconds(now)
        if age < 0 or age > self.max_feature_age_seconds:
            blockers.append("MARKET_DATA_STALE")
        if self.best_bid is None or self.best_ask is None:
            blockers.append("MARKET_DATA_INCOMPLETE")
        elif self.best_bid <= 0 or self.best_ask <= 0 or self.best_ask < self.best_bid:
            blockers.append("MARKET_DATA_INVALID")
        if self.bid_size is None or self.ask_size is None:
            blockers.append("MARKET_LIQUIDITY_UNKNOWN")
        if self.spread_percent() is None:
            blockers.append("MARKET_SPREAD_UNKNOWN")
        if self.contract is None:
            blockers.append("EXECUTION_CONTRACT_MISSING")
        elif str(self.contract.symbol).upper() != str(self.symbol).upper():
            blockers.append("EXECUTION_CONTRACT_SYMBOL_MISMATCH")
        elif str(self.contract.venue) != str(self.venue):
            blockers.append("EXECUTION_CONTRACT_VENUE_MISMATCH")
        if not self.strategy_features:
            blockers.append("STRATEGY_FEATURES_UNAVAILABLE")
        return tuple(blockers)


@dataclass(frozen=True)
class ExecutableSelection:
    status: str
    selected: MarketObservation | None
    ranked_symbols: Tuple[str, ...]
    market_eligible_symbols: Tuple[str, ...]
    execution_eligible_symbols: Tuple[str, ...]
    execution_rejections: Mapping[str, Tuple[str, ...]]
    ranking_status: str

    @property
    def selected_symbol(self) -> str | None:
        return self.selected.symbol if self.selected is not None else None

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "status": self.status,
            "selectedSymbol": self.selected_symbol,
            "rankedSymbols": list(self.ranked_symbols),
            "marketEligibleSymbols": list(self.market_eligible_symbols),
            "executionEligibleSymbols": list(self.execution_eligible_symbols),
            "executionRejections": {
                key: list(value) for key, value in self.execution_rejections.items()
            },
            "rankingStatus": self.ranking_status,
        })


def _text(value: object) -> str | None:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _row_text(row: Mapping[str, Any], names: Sequence[str]) -> str | None:
    for name in names:
        text = _text(row.get(name))
        if text is not None:
            return text
    return None


def _row_decimal(row: Mapping[str, Any], names: Sequence[str]) -> Decimal | None:
    for name in names:
        value = _decimal(row.get(name))
        if value is not None:
            return value
    return None


def instrument_contract_from_row(
    row: Mapping[str, Any], *, observed_at: datetime, leverage: Decimal | None = None,
) -> InstrumentContract:
    """Normalise one official row without inventing missing fields."""

    constraints = _instrument_constraints(row)
    return InstrumentContract(
        symbol=str(row.get("symbol") or "").strip().upper(),
        exchange_symbol=str(row.get("symbol") or "").strip().upper(),
        venue="HYRO_MCP",
        category=_row_text(row, ("category",)),
        contract_type=_row_text(row, ("contractType", "contract_type")),
        qty_unit=None,
        qty_step=constraints.qty_step,
        min_qty=constraints.min_order_qty,
        max_qty=constraints.max_order_qty,
        tick_size=constraints.tick_size,
        min_notional=constraints.min_notional,
        contract_multiplier=_row_decimal(
            row, ("contractMultiplier", "multiplier", "contract_multiplier"),
        ),
        max_leverage=_row_decimal(
            row, ("maxLeverage", "maximumLeverage", "max_leverage"),
        ),
        taker_fee=_row_decimal(row, ("takerFee", "takerFeeRate", "taker_fee")),
        leverage=leverage,
        observed_at=_utc(observed_at),
        source="HYRO_MCP:get_instruments",
    )


@dataclass(frozen=True)
class UniverseSnapshot:
    """The exact set of symbols the selection step may evaluate.

    ``RESTRICTED_REGISTERED_UNIVERSE`` is not a full provider list: it is the
    explicit allowlist whose contracts were observed and registered.  A
    paginated provider list is only ``FULL_PROVIDER_SNAPSHOT`` when the caller
    has confirmed the provider-wide listing contract.
    """

    status: str
    scope: str
    source: str
    account_scope: str
    observed_at: datetime | None
    complete: bool
    provider_complete: bool
    instruments: Tuple[InstrumentContract, ...]
    rejections: Mapping[str, Tuple[str, ...]]
    pages: int
    notes: Tuple[str, ...] = ()

    def is_fresh(self, now: datetime, *, max_age_seconds: int) -> bool:
        if self.observed_at is None:
            return False
        age = (_utc(now) - _utc(self.observed_at)).total_seconds()
        return 0 <= age <= max_age_seconds

    @property
    def execution_symbols(self) -> Tuple[str, ...]:
        return tuple(
            contract.symbol
            for contract in self.instruments
            if not contract.missing_fields()
        )

    @property
    def symbols(self) -> Tuple[str, ...]:
        return tuple(contract.symbol for contract in self.instruments)

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "status": self.status,
            "scope": self.scope,
            "source": self.source,
            "accountScope": self.account_scope,
            "observedAt": self.observed_at,
            "complete": self.complete,
            "providerComplete": self.provider_complete,
            "symbols": list(self.symbols),
            "executionSymbols": list(self.execution_symbols),
            "instruments": [contract.to_dict() for contract in self.instruments],
            "rejections": {
                key: list(value) for key, value in self.rejections.items()
            },
            "pages": self.pages,
            "notes": list(self.notes),
        })


class HyroUniverseProvider:
    """Read-only Hyro instrument universe reader with explicit coverage."""

    def __init__(
        self,
        transport: Any,
        *,
        trial_public_id: str,
        clock: Any,
        allowlist: Sequence[str] | None = None,
        scope: str = UNIVERSE_SCOPE_REGISTERED,
        max_pages: int = 10,
        leverage: Decimal | None = None,
        registered_contracts: Mapping[str, InstrumentContract] | None = None,
    ) -> None:
        if not isinstance(trial_public_id, str) or not trial_public_id.strip():
            raise ValueError("trial_public_id required")
        if scope not in (UNIVERSE_SCOPE_REGISTERED, UNIVERSE_SCOPE_PROVIDER):
            raise ValueError("unknown universe scope")
        self.transport = transport
        self.trial_public_id = trial_public_id
        self.clock = clock
        self.allowlist = tuple(
            str(symbol).strip().upper() for symbol in (allowlist or ())
        )
        self.scope = scope
        self.max_pages = max(1, int(max_pages))
        self.leverage = leverage
        self.registered_contracts = dict(registered_contracts or {})

    def _read_pages(self, symbol: str | None) -> tuple[list[Mapping[str, Any]] | None, int, str]:
        collected: list[Mapping[str, Any]] = []
        cursor: str | None = None
        seen: set[str] = set()
        pages = 0
        while pages < self.max_pages:
            arguments: dict[str, Any] = {
                "challengePublicId": self.trial_public_id,
            }
            if symbol is not None:
                arguments["symbol"] = symbol
            if cursor is not None:
                arguments["cursor"] = cursor
            payload, _format = self.transport.call_tool_object(
                "get_instruments", arguments,
            )
            if not isinstance(payload, Mapping) or "nextPageCursor" not in payload:
                return None, pages, "UNIVERSE_PAGING_UNCONFIRMED"
            page = _payload_rows(payload)
            if page is None:
                return None, pages, "UNIVERSE_CONTAINER_UNCONFIRMED"
            pages += 1
            collected.extend(page)
            following = _next_cursor(payload)
            if following in (None, ""):
                return collected, pages, "CONFIRMED"
            following_text = str(following)
            if following_text in seen:
                return None, pages, "UNIVERSE_PAGING_UNCONFIRMED"
            seen.add(following_text)
            cursor = following_text
        return None, pages, "UNIVERSE_PAGE_LIMIT_EXCEEDED"

    def _contracts_for_rows(
        self, rows: Sequence[Mapping[str, Any]], *, now: datetime,
    ) -> tuple[list[InstrumentContract], dict[str, Tuple[str, ...]]]:
        grouped: dict[str, list[InstrumentContract]] = {}
        rejections: dict[str, Tuple[str, ...]] = {}
        for row in rows:
            symbol = _row_text(row, ("symbol", "exchangeSymbol"))
            if symbol is None:
                continue
            symbol = symbol.upper()
            contract = instrument_contract_from_row(
                row, observed_at=now, leverage=self.leverage,
            )
            grouped.setdefault(symbol, []).append(contract)
        instruments: list[InstrumentContract] = []
        for symbol, contracts in grouped.items():
            fingerprints = {
                tuple(sorted(
                    (name, str(value))
                    for name, value in contract.to_dict().items()
                    if name not in ("observedAt", "source", "leverage")
                ))
                for contract in contracts
            }
            if len(fingerprints) > 1:
                rejections[symbol] = ("UNIVERSE_CONFLICTING_INSTRUMENT_ROWS",)
                continue
            contract = contracts[0]
            status = next(
                (str(row.get("status") or "").strip().lower()
                 for row in rows
                 if str(row.get("symbol") or "").strip().upper() == symbol
                 and row.get("status") is not None),
                "",
            )
            if status != "trading":
                rejections[symbol] = ("UNIVERSE_STATUS_NOT_TRADING",)
                continue
            contract_type = str(contract.contract_type or "").strip().lower()
            if contract_type not in ("linearperpetual", "perpetual"):
                rejections[symbol] = ("UNIVERSE_CONTRACT_TYPE_UNRECOGNISED",)
                continue
            if symbol in self.registered_contracts:
                registered = self.registered_contracts[symbol]
                if registered.missing_fields():
                    rejections[symbol] = ("UNIVERSE_REGISTERED_CONTRACT_INCOMPLETE",)
                    continue
                instruments.append(registered)
                continue
            instruments.append(contract)
        return instruments, rejections

    def fetch(self, *, now: datetime | None = None) -> UniverseSnapshot:
        now = _utc(now or self.clock())
        rejections: dict[str, Tuple[str, ...]] = {}
        instruments: list[InstrumentContract] = []
        pages = 0
        notes: list[str] = []
        provider_complete = False
        if self.scope == UNIVERSE_SCOPE_PROVIDER:
            rows = None
            try:
                rows, pages, reason = self._read_pages(None)
            except Exception:
                reason = "UNIVERSE_READ_FAILED"
            if rows is None:
                return UniverseSnapshot(
                    status=UNIVERSE_UNKNOWN,
                    scope=self.scope,
                    source="HYRO_MCP:get_instruments",
                    account_scope="ACCOUNT_TRIAL_SCOPED",
                    observed_at=now,
                    complete=False,
                    provider_complete=False,
                    instruments=(),
                    rejections={},
                    pages=pages,
                    notes=(reason, "PROVIDER_WIDE_LIST_NOT_CONFIRMED"),
                )
            instruments, rejections = self._contracts_for_rows(rows, now=now)
            notes.append("PROVIDER_WIDE_LIST_NOT_CONFIRMED")
            return UniverseSnapshot(
                status=UNIVERSE_PARTIAL,
                scope=self.scope,
                source="HYRO_MCP:get_instruments",
                account_scope="ACCOUNT_TRIAL_SCOPED",
                observed_at=now,
                complete=True,
                provider_complete=False,
                instruments=tuple(instruments),
                rejections=rejections,
                pages=pages,
                notes=tuple(notes),
            )

        requested = self.allowlist
        if not requested:
            return UniverseSnapshot(
                status=UNIVERSE_UNKNOWN,
                scope=self.scope,
                source="HYRO_MCP:get_instruments",
                account_scope="ACCOUNT_TRIAL_SCOPED",
                observed_at=now,
                complete=False,
                provider_complete=False,
                instruments=(),
                rejections={},
                pages=0,
                notes=("REGISTERED_ALLOWLIST_EMPTY",),
            )
        missing: list[str] = []
        failures: list[str] = []
        for symbol in requested:
            try:
                rows, symbol_pages, reason = self._read_pages(symbol)
            except Exception:
                rows, symbol_pages, reason = None, 0, "UNIVERSE_READ_FAILED"
            pages += symbol_pages
            if rows is None:
                failures.append(symbol)
                rejections[symbol] = (reason,)
                continue
            matched = [
                row for row in rows
                if str(row.get("symbol") or "").strip().upper() == symbol
            ]
            if not matched:
                missing.append(symbol)
                rejections[symbol] = ("UNIVERSE_SYMBOL_NOT_RETURNED",)
                continue
            symbol_contracts, symbol_rejections = self._contracts_for_rows(
                matched, now=now,
            )
            if symbol_rejections:
                rejections.update(symbol_rejections)
                continue
            if len(symbol_contracts) != 1:
                rejections[symbol] = ("UNIVERSE_SYMBOL_AMBIGUOUS",)
                continue
            instruments.append(symbol_contracts[0])
        complete = not failures and not missing and len(instruments) == len(requested)
        if not instruments:
            status = UNIVERSE_UNKNOWN
        elif complete:
            status = UNIVERSE_RESTRICTED
        else:
            status = UNIVERSE_PARTIAL
        notes.append("ACCOUNT_SCOPED_BY_CHALLENGE_PUBLIC_ID")
        notes.append("PROVIDER_WIDE_LIST_NOT_CONFIRMED")
        if status == UNIVERSE_RESTRICTED:
            notes.append("RESTRICTED_TO_REGISTERED_ALLOWLIST")
        return UniverseSnapshot(
            status=status,
            scope=self.scope,
            source="HYRO_MCP:get_instruments",
            account_scope="ACCOUNT_TRIAL_SCOPED",
            observed_at=now,
            complete=complete,
            provider_complete=provider_complete,
            instruments=tuple(instruments),
            rejections=rejections,
            pages=pages,
            notes=tuple(notes),
        )


def filter_observations_to_universe(
    observations: Sequence[MarketObservation], universe: UniverseSnapshot,
) -> Tuple[MarketObservation, ...]:
    """Keep only observations whose symbol and venue the universe authorised."""

    allowed = {
        symbol: contract
        for symbol, contract in zip(universe.symbols, universe.instruments)
    }
    kept: list[MarketObservation] = []
    for observation in observations:
        symbol = observation.symbol.upper()
        if symbol not in allowed:
            continue
        contract = observation.contract
        if contract is None:
            continue
        if str(contract.venue) != "HYRO_MCP":
            continue
        if str(contract.symbol).upper() != symbol:
            continue
        kept.append(observation)
    return tuple(kept)


class MarketDataProducer(Protocol):
    """Explicit market-data boundary; never implied by the execution venue."""

    producer_kind: str
    data_venue: str

    def produce(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, MarketObservation]: ...


class SyntheticMarketDataProducer:
    producer_kind = PRODUCER_SYNTHETIC
    data_venue = "SYNTHETIC_FIXTURE"

    def __init__(self, observations: Sequence[MarketObservation]) -> None:
        self._observations = {
            observation.symbol.upper(): observation for observation in observations
        }

    def produce(
        self, symbols: Sequence[str], *, now: datetime,
    ) -> Mapping[str, MarketObservation]:
        produced: dict[str, MarketObservation] = {}
        for symbol in symbols:
            observation = self._observations.get(symbol.upper())
            if observation is None:
                continue
            produced[symbol.upper()] = MarketObservation(
                **{
                    **observation.__dict__,
                    "data_venue": self.data_venue,
                    "producer_kind": self.producer_kind,
                }
            )
        return produced


class ReplayMarketDataProducer(SyntheticMarketDataProducer):
    """Replay saved observations with their original timestamps intact."""

    producer_kind = PRODUCER_SAVED_REPLAY
    data_venue = "SAVED_REPLAY_FIXTURE"


def validate_market_provenance(
    observation: MarketObservation,
    *,
    now: datetime,
    allowed_producer_kinds: Sequence[str],
    previous_sequence: int | None = None,
    execution_reference_price: Decimal | None = None,
    max_price_divergence_percent: Decimal | None = None,
) -> Tuple[str, ...]:
    """Venue/unit/time/sequence checks that never rewrite the source time."""

    blockers: list[str] = []
    if observation.producer_kind not in allowed_producer_kinds:
        blockers.append("MARKET_PRODUCER_KIND_NOT_ALLOWED")
    if not isinstance(observation.data_venue, str) or not observation.data_venue.strip():
        blockers.append("MARKET_DATA_VENUE_UNKNOWN")
    if str(observation.venue) != "HYRO_MCP":
        blockers.append("MARKET_EXECUTION_VENUE_MISMATCH")
    if observation.contract is None:
        blockers.append("MARKET_CONTRACT_MISSING")
    else:
        if str(observation.contract.venue) != "HYRO_MCP":
            blockers.append("MARKET_CONTRACT_VENUE_MISMATCH")
        if (
            observation.producer_kind == PRODUCER_LIVE_OBSERVATION
            and observation.contract.qty_unit is None
        ):
            # A live external book has no confirmed quantity/price unit
            # equivalence with the Hyro execution contract yet.
            blockers.append("MARKET_UNIT_EQUIVALENCE_UNCONFIRMED")
    age = (_utc(now) - _utc(observation.observed_at)).total_seconds()
    if age < 0:
        blockers.append("MARKET_SOURCE_TIME_IN_FUTURE")
    if observation.sequence is not None and previous_sequence is not None:
        if observation.sequence < previous_sequence:
            blockers.append("MARKET_SEQUENCE_REGRESSION")
    if execution_reference_price is not None and max_price_divergence_percent is not None:
        price = observation.reference_price()
        if price is None or execution_reference_price <= 0:
            blockers.append("MARKET_PRICE_DIVERGENCE_UNKNOWN")
        else:
            divergence = (
                abs(price - execution_reference_price)
                / execution_reference_price * Decimal("100")
            )
            if divergence > max_price_divergence_percent:
                blockers.append("MARKET_PRICE_DIVERGENCE_EXCEEDED")
    return tuple(dict.fromkeys(blockers))


@dataclass(frozen=True)
class StrategySignal:
    action: str
    side: str | None
    decision: str
    reason: str
    strategy_state: Mapping[str, Any]
    feature_observed_at: datetime | None

    @property
    def is_entry(self) -> bool:
        return self.action in (SIGNAL_LONG, SIGNAL_SHORT)

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "action": self.action,
            "side": self.side,
            "decision": self.decision,
            "reason": self.reason,
            "featureObservedAt": self.feature_observed_at,
        })


@dataclass(frozen=True)
class EntrySizing:
    allowed: bool
    quantity: Decimal | None
    notional: Decimal | None
    risk_amount: Decimal | None
    reason: str
    applied_limits: Tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "allowed": self.allowed,
            "quantity": self.quantity,
            "notional": self.notional,
            "riskAmount": self.risk_amount,
            "reason": self.reason,
            "appliedLimits": list(self.applied_limits),
        })


@dataclass(frozen=True)
class EntryDecision:
    status: str
    selection: ExecutableSelection
    signal: StrategySignal | None
    sizing: EntrySizing | None
    symbol: str | None
    side: str | None
    quantity: Decimal | None
    reason: str

    @property
    def should_send(self) -> bool:
        return self.status == DECISION_ENTER

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "status": self.status,
            "selection": self.selection.to_dict(),
            "signal": self.signal.to_dict() if self.signal else None,
            "sizing": self.sizing.to_dict() if self.sizing else None,
            "symbol": self.symbol,
            "side": self.side,
            "quantity": self.quantity,
            "reason": self.reason,
        })


@dataclass
class PositionView:
    symbol: str
    side: str
    size: Decimal
    entry_price: Decimal | None
    opened_at: float | None


@dataclass
class AccountView:
    complete: bool
    observed_at: datetime
    equity: Decimal | None
    current_loss: Decimal | None
    violation_count: int | None
    target_active: bool
    positions: Tuple[PositionView, ...]
    open_order_count: int | None
    reasons: Tuple[str, ...] = ()

    def flat(self) -> bool:
        return not any(position.size != 0 for position in self.positions)


@dataclass
class SubmissionView:
    status: str  # SUCCEEDED / REJECTED / UNKNOWN
    order_link_id: str
    order_attempted: bool
    order_accepted: bool
    reason: str | None = None
    venuesymbol: str | None = None


@dataclass
class ExitDecisionView:
    decision: str  # EXIT / HOLD / UNKNOWN
    reason: str | None
    side: str | None
    symbol: str | None


class CycleExecutionPort(Protocol):
    """Transport boundary; the caller supplies the real BOT manager + adapter."""

    def list_symbols(self) -> Sequence[str]: ...

    def read_account(self) -> AccountView: ...

    def read_market(self, symbol: str) -> MarketObservation | None: ...

    def submit_entry(
        self, *, symbol: str, side: str, quantity: Decimal,
        client_order_id: str, strategy_state: Mapping[str, Any],
        runtime_context: Mapping[str, Any],
    ) -> SubmissionView: ...

    def close_position(self, symbol: str) -> SubmissionView: ...


def _scanner_contract(observation: MarketObservation) -> FuturesContractMetadata:
    contract = observation.contract
    if contract is None:
        return FuturesContractMetadata(
            canonical_symbol=observation.symbol,
            exchange_symbol=observation.symbol,
            base_currency=None, quote_currency=None, settle_currency=None,
            contract_type=None, tradable_status=None, contract_multiplier=None,
            quantity_step=None, minimum_quantity=None, minimum_notional=None,
            tick_size=None, maker_fee=None, taker_fee=None,
            maximum_leverage=None, margin_metadata={}, last_price=None,
            metadata_evaluated_at=observation.observed_at,
        )
    return FuturesContractMetadata(
        canonical_symbol=contract.symbol,
        exchange_symbol=contract.exchange_symbol,
        base_currency=None,
        quote_currency=None,
        settle_currency=None,
        contract_type=contract.contract_type,
        tradable_status="Open",
        contract_multiplier=contract.contract_multiplier,
        quantity_step=contract.qty_step,
        minimum_quantity=contract.min_qty,
        minimum_notional=contract.min_notional,
        tick_size=contract.tick_size,
        maker_fee=None,
        taker_fee=contract.taker_fee,
        maximum_leverage=contract.max_leverage,
        margin_metadata={},
        last_price=observation.last_price,
        metadata_evaluated_at=contract.observed_at or observation.observed_at,
    )


def _market_data_ok(observation: MarketObservation, now: datetime) -> bool:
    age = observation.freshness_seconds(now)
    if age < 0 or age > observation.max_feature_age_seconds:
        return False
    if observation.best_bid is None or observation.best_ask is None:
        return False
    if observation.best_bid <= 0 or observation.best_ask <= 0:
        return False
    if observation.best_ask < observation.best_bid:
        return False
    if observation.bid_size is None or observation.ask_size is None:
        return False
    if observation.spread_percent() is None:
        return False
    return bool(observation.strategy_features)


def _scanner_candidate(observation: MarketObservation, now: datetime) -> ScannerCandidate:
    market_ok = _market_data_ok(observation, now)
    reasons = []
    if not market_ok:
        reasons.append("MARKET_DATA_INCOMPLETE")
    return ScannerCandidate(
        symbol=observation.symbol,
        exchange_symbol=(
            observation.contract.exchange_symbol
            if observation.contract is not None else observation.symbol
        ),
        universe_eligible=True,
        # Capital is an execution concern; market ranking stays market-only so
        # MARKET_ELIGIBLE never doubles as an execution authorisation.
        capital_eligible=True,
        market_data_fresh=market_ok,
        tradable=True,
        last_price=observation.last_price,
        best_bid=observation.best_bid,
        best_ask=observation.best_ask,
        bid_size=observation.bid_size,
        ask_size=observation.ask_size,
        spread=observation.spread(),
        spread_percent=observation.spread_percent(),
        activity_metric=observation.activity_metric,
        contract_metadata=_scanner_contract(observation),
        scanner_eligible=market_ok,
        rejection_reasons=tuple(reasons),
        capital_reason_codes=(),
        evaluated_at=now,
    )


def select_executable_candidates(
    observations: Sequence[MarketObservation],
    *,
    now: datetime,
    requested_leverage: Decimal,
    excluded_symbols: Sequence[str] = (),
    max_contract_age_seconds: int = DEFAULT_MAX_CONTRACT_AGE_SECONDS,
) -> ExecutableSelection:
    """Rank the market, then keep only Hyro-executable candidates in rank order."""

    now = _utc(now)
    by_symbol = {obs.symbol: obs for obs in observations}
    candidates = tuple(_scanner_candidate(obs, now) for obs in observations)
    eligible_count = sum(1 for item in candidates if item.scanner_eligible)
    scanner = ScannerCycleResult(
        scanner_cycle_id="cc-scanner-" + sha256(
            json.dumps(
                _encoded([c.to_dict() for c in candidates]),
                sort_keys=True, separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()[:20],
        status=(
            ScannerStatus.CANDIDATES_AVAILABLE if eligible_count
            else ScannerStatus.NO_ELIGIBLE_MARKET
        ),
        started_at=now, evaluated_at=now,
        universe_count=len(candidates), evaluated_count=len(candidates),
        eligible_count=eligible_count,
        rejected_count=len(candidates) - eligible_count,
        candidates=candidates,
        rejections=tuple(c for c in candidates if not c.scanner_eligible),
        universe_evaluated_at=now, ticker_evaluated_at=now, mm_evaluated_at=now,
        capital_eligibility_contract=None,
    )
    ranking = CandidateRankingEngine().rank(
        scanner, evaluated_at=now, excluded_symbols=excluded_symbols,
    )
    ranked_symbols = tuple(item.symbol for item in ranking.ranked_candidates)
    rejections: dict[str, Tuple[str, ...]] = {}
    execution_eligible: list[str] = []
    selected: MarketObservation | None = None
    for symbol in ranked_symbols:
        observation = by_symbol.get(symbol)
        if observation is None:
            rejections[symbol] = ("EXECUTION_OBSERVATION_MISSING",)
            continue
        blockers = list(observation.market_blockers(now))
        contract = observation.contract
        if contract is not None:
            contract = InstrumentContract(
                symbol=contract.symbol,
                exchange_symbol=contract.exchange_symbol,
                venue=contract.venue,
                category=contract.category,
                contract_type=contract.contract_type,
                qty_unit=contract.qty_unit,
                qty_step=contract.qty_step,
                min_qty=contract.min_qty,
                max_qty=contract.max_qty,
                tick_size=contract.tick_size,
                min_notional=contract.min_notional,
                contract_multiplier=contract.contract_multiplier,
                max_leverage=contract.max_leverage,
                taker_fee=contract.taker_fee,
                leverage=requested_leverage,
                observed_at=contract.observed_at,
                source=contract.source,
            )
            blockers.extend(contract.execution_blockers(
                now=now, max_age_seconds=max_contract_age_seconds,
            ))
        if not observation.capital_eligible:
            blockers.append("EXECUTION_CAPITAL_INELIGIBLE")
        blockers = list(dict.fromkeys(blockers))
        if blockers:
            rejections[symbol] = tuple(blockers)
            continue
        execution_eligible.append(symbol)
        if selected is None:
            selected = observation

    if selected is not None:
        status = SELECTION_SELECTED
    elif ranking.status is RankingStatus.NO_RANKABLE_MARKET:
        status = SELECTION_NO_RANKABLE_MARKET
    else:
        status = SELECTION_NO_EXECUTABLE_SYMBOL
    return ExecutableSelection(
        status=status,
        selected=selected,
        ranked_symbols=ranked_symbols,
        market_eligible_symbols=ranked_symbols,
        execution_eligible_symbols=tuple(execution_eligible),
        execution_rejections=rejections,
        ranking_status=ranking.status.value,
    )


def selection_from_provider_result(
    result: Any,
    observations: Sequence[MarketObservation],
    *,
    now: datetime,
    requested_leverage: Decimal,
    max_contract_age_seconds: int = DEFAULT_MAX_CONTRACT_AGE_SECONDS,
) -> ExecutableSelection:
    """Bind a Work FF-02 provider selection to the existing CC executable selection.

    The provider result is the market-selection authority; the existing CC
    execution checks are still applied to the provider-selected symbol so a
    previously selected candidate can never bypass execution-time validation.
    """

    now = _utc(now)
    ranked_symbols = tuple(str(item) for item in (getattr(result, "ranked_symbols", ()) or ()))
    raw_status = getattr(result, "status", None)
    status_value = str(getattr(raw_status, "value", raw_status) or "")
    selected_symbol = getattr(result, "selected_symbol", None)
    if status_value != "SELECTED" or not selected_symbol:
        mapped = (
            SELECTION_NO_RANKABLE_MARKET
            if status_value in {"NO_ELIGIBLE_MARKET", "NO_RANKABLE_MARKET"}
            else SELECTION_NO_EXECUTABLE_SYMBOL
        )
        reasons = tuple(str(item) for item in (getattr(result, "reason_codes", ()) or ()))
        return ExecutableSelection(
            status=mapped,
            selected=None,
            ranked_symbols=ranked_symbols,
            market_eligible_symbols=ranked_symbols,
            execution_eligible_symbols=(),
            execution_rejections=(
                {str(selected_symbol): reasons} if selected_symbol else {}
            ),
            ranking_status="RANKED_CANDIDATES_AVAILABLE",
        )
    by_symbol = {obs.symbol: obs for obs in observations}
    observation = by_symbol.get(str(selected_symbol))
    if observation is None:
        return ExecutableSelection(
            status=SELECTION_NO_EXECUTABLE_SYMBOL,
            selected=None,
            ranked_symbols=ranked_symbols,
            market_eligible_symbols=ranked_symbols,
            execution_eligible_symbols=(),
            execution_rejections={
                str(selected_symbol): ("PROVIDER_SELECTED_OBSERVATION_UNAVAILABLE",)
            },
            ranking_status="RANKED_CANDIDATES_AVAILABLE",
        )
    # Reuse the existing CC execution-time checks on the provider-selected symbol.
    return select_executable_candidates(
        (observation,),
        now=now,
        requested_leverage=requested_leverage,
        max_contract_age_seconds=max_contract_age_seconds,
    )


def evaluate_strategy_signal(
    observation: MarketObservation | None,
    *,
    now: datetime,
    strategy: MicrostructureEdgeStrategy | None = None,
    max_feature_age_seconds: int | None = None,
) -> StrategySignal:
    """Use the real strategy decision; never force a trade."""

    now = _utc(now)
    if observation is None:
        return _no_trade("EXECUTION_OBSERVATION_MISSING")
    age_limit = (
        max_feature_age_seconds
        if max_feature_age_seconds is not None
        else observation.max_feature_age_seconds
    )
    age = observation.freshness_seconds(now)
    if age < 0 or age > age_limit:
        return _no_trade("MARKET_DATA_STALE", observation)
    if observation.contract is None:
        return _no_trade("EXECUTION_CONTRACT_MISSING", observation)
    if str(observation.contract.venue) != str(observation.venue):
        return _no_trade("EXECUTION_VENUE_MISMATCH", observation)
    if not observation.strategy_features:
        return _no_trade("STRATEGY_FEATURES_UNAVAILABLE", observation)

    engine = strategy or MicrostructureEdgeStrategy()
    state = dict(observation.strategy_features)
    state.setdefault("symbol", observation.symbol)
    if observation.parameter_authority:
        state.setdefault("parameterAuthority", dict(observation.parameter_authority))
    result = engine.process_microstructure_strategy(state)
    if result.get("valid") is not True:
        return _no_trade("STRATEGY_INVALID", observation)
    strategy_state = result.get("strategy") or {}
    readiness = strategy_state.get("entryReadiness")
    if not isinstance(readiness, Mapping) or readiness.get("available") is not True:
        return _no_trade("ENTRY_READINESS_UNAVAILABLE", observation)
    decision = readiness.get("strategyDecision")
    if decision == "BUY" and strategy_state.get("executionAllowed") is True:
        action, side, reason = SIGNAL_LONG, "BUY", "STRATEGY_LONG"
    elif decision == "SELL" and strategy_state.get("executionAllowed") is True:
        action, side, reason = SIGNAL_SHORT, "SELL", "STRATEGY_SHORT"
    else:
        action, side = SIGNAL_NO_TRADE, None
        reason = str(
            readiness.get("suppressionReason")
            or readiness.get("blockingCondition")
            or "STRATEGY_NO_TRADE"
        )
    return StrategySignal(
        action=action,
        side=side,
        decision=str(decision),
        reason=reason,
        strategy_state=strategy_state,
        feature_observed_at=observation.observed_at,
    )


def _no_trade(reason: str, observation: MarketObservation | None = None) -> StrategySignal:
    return StrategySignal(
        action=SIGNAL_NO_TRADE,
        side=None,
        decision="HOLD",
        reason=reason,
        strategy_state={},
        feature_observed_at=(
            observation.observed_at if observation is not None else None
        ),
    )


def compute_entry_sizing(
    signal: StrategySignal,
    observation: MarketObservation,
    *,
    equity: Decimal,
    risk_per_trade_pct: Decimal,
    assumed_adverse_percent: Decimal,
    notional_cap: Decimal,
    single_symbol_exposure_pct: Decimal,
    loss_budget_remaining: Decimal,
    risk_budget_remaining: Decimal | None,
) -> EntrySizing:
    """Size with the existing MM contract, bounded by official loss budget."""

    if not signal.is_entry:
        return EntrySizing(False, None, None, None, "NO_TRADE", ())
    contract = observation.contract
    if contract is None:
        return EntrySizing(False, None, None, None, "EXECUTION_CONTRACT_MISSING", ())
    missing = contract.missing_fields()
    if missing:
        return EntrySizing(
            False, None, None, None, "EXECUTION_CONTRACT_INCOMPLETE", missing,
        )
    price = observation.reference_price()
    if price is None or price <= 0:
        return EntrySizing(False, None, None, None, "MARKET_PRICE_UNKNOWN", ())

    fee_percent = (
        contract.taker_fee * Decimal("100")
        if contract.taker_fee is not None and contract.taker_fee > 0
        else Decimal("0")
    )
    effective_cost_percent = assumed_adverse_percent + SLIPPAGE_RESERVE_PERCENT
    effective_percent = assumed_adverse_percent + SLIPPAGE_RESERVE_PERCENT + fee_percent

    # Never raise the session budget to meet a size.  Compute the largest
    # notional the loss budget can carry and let the MM contract floor it.
    budget_notional = (
        loss_budget_remaining / effective_percent * Decimal("100")
        if effective_percent > 0 else Decimal("0")
    )
    exposure_cap = equity * single_symbol_exposure_pct / Decimal("100")
    max_notional = min(notional_cap, exposure_cap, budget_notional)
    if max_notional <= 0:
        return EntrySizing(
            False, None, None, None, "SESSION_LOSS_BUDGET_EXHAUSTED", (),
        )
    if risk_budget_remaining is not None and risk_budget_remaining <= 0:
        return EntrySizing(
            False, None, None, None, "RISK_BUDGET_EXHAUSTED", (),
        )

    try:
        result = calculate_position_size(PositionSizingInput(
            entry_price=price,
            stop_loss_percent=assumed_adverse_percent,
            effective_cost_percent=effective_cost_percent,
            risk_percent=risk_per_trade_pct,
            risk_base_capital=equity,
            maximum_position_notional=max_notional,
            total_exposure_remaining=max_notional,
            available_capital=equity,
            quantity_step=contract.qty_step,
            contract_multiplier=contract.contract_multiplier,
            risk_budget_remaining=risk_budget_remaining,
            single_symbol_exposure_remaining=exposure_cap,
        ))
    except (TypeError, ValueError):
        return EntrySizing(False, None, None, None, "MM_SIZING_INVALID", ())

    if not result.calculation_allowed or result.position_quantity <= 0:
        return EntrySizing(
            False, Decimal("0"), Decimal("0"), None,
            "NO_VALID_QUANTITY", result.applied_limits,
        )

    quantity = result.position_quantity
    if contract.max_qty is not None and quantity > contract.max_qty:
        steps = (contract.max_qty / contract.qty_step).to_integral_value(
            rounding=ROUND_DOWN,
        )
        quantity = steps * contract.qty_step
    multiplier = contract.contract_multiplier or Decimal("1")
    notional = quantity * multiplier * price
    if quantity <= 0:
        return EntrySizing(False, Decimal("0"), notional, None, "NO_VALID_QUANTITY", ())
    if contract.min_qty is not None and quantity < contract.min_qty:
        return EntrySizing(
            False, quantity, notional, None, "NO_VALID_QUANTITY", ("MIN_QTY_NOT_MET",),
        )
    if contract.min_notional is not None and notional < contract.min_notional:
        return EntrySizing(
            False, quantity, notional, None,
            "NO_VALID_QUANTITY", ("MIN_NOTIONAL_NOT_MET",),
        )
    if notional > notional_cap:
        return EntrySizing(
            False, quantity, notional, None,
            "NO_VALID_QUANTITY", ("NOTIONAL_CAP",),
        )
    risk_amount = notional * effective_percent / Decimal("100")
    if risk_amount > loss_budget_remaining:
        return EntrySizing(
            False, quantity, notional, risk_amount,
            "SESSION_LOSS_BUDGET_EXHAUSTED", ("SESSION_LOSS_BUDGET",),
        )
    return EntrySizing(
        True, quantity, notional, risk_amount, "ENTRY_SIZED", result.applied_limits,
    )


def plan_entry_decision(
    observations: Sequence[MarketObservation],
    *,
    account: AccountView,
    now: datetime,
    policy: Any,
    strategy: MicrostructureEdgeStrategy | None = None,
    excluded_symbols: Sequence[str] = (),
    loss_budget_remaining: Decimal | None = None,
    risk_budget_remaining: Decimal | None = None,
    provider_selection: Any = None,
) -> EntryDecision:
    """Selection + strategy + MM decision with no side effects."""

    now = _utc(now)
    if provider_selection is not None:
        selection = selection_from_provider_result(
            provider_selection,
            observations,
            now=now,
            requested_leverage=Decimal(str(policy.leverage)),
        )
    else:
        selection = select_executable_candidates(
            observations,
            now=now,
            requested_leverage=Decimal(str(policy.leverage)),
            excluded_symbols=excluded_symbols,
        )
    if selection.status != SELECTION_SELECTED:
        return EntryDecision(
            status=(
                DECISION_NO_EXECUTABLE_SYMBOL
                if selection.status == SELECTION_NO_EXECUTABLE_SYMBOL
                else DECISION_DATA_UNAVAILABLE
            ),
            selection=selection, signal=None, sizing=None,
            symbol=None, side=None, quantity=None,
            reason=selection.status,
        )
    observation = selection.selected
    assert observation is not None
    signal = evaluate_strategy_signal(observation, now=now, strategy=strategy)
    if not signal.is_entry:
        return EntryDecision(
            status=DECISION_NO_TRADE,
            selection=selection, signal=signal, sizing=None,
            symbol=observation.symbol, side=None, quantity=None,
            reason=signal.reason,
        )
    if account.equity is None or account.equity <= 0:
        return EntryDecision(
            status=DECISION_MM_BLOCK, selection=selection, signal=signal,
            sizing=None, symbol=observation.symbol, side=signal.side,
            quantity=None, reason="EQUITY_UNKNOWN",
        )
    budget = Decimal(str(policy.loss_budget_usdt))
    remaining_loss = (
        Decimal(loss_budget_remaining)
        if loss_budget_remaining is not None else budget
    )
    if remaining_loss <= 0:
        return EntryDecision(
            status=DECISION_MM_BLOCK, selection=selection, signal=signal,
            sizing=None, symbol=observation.symbol, side=signal.side,
            quantity=None, reason="SESSION_LOSS_BUDGET_EXHAUSTED",
        )
    if risk_budget_remaining is None:
        risk_budget = calculate_risk_budget(
            capital=account.equity,
            risk_percent=Decimal(str(policy.risk_per_trade_pct)),
            current_risk_amount=Decimal("0"),
            reserved_risk_amount=max(Decimal("0"), budget - remaining_loss),
        )
        risk_budget_remaining = risk_budget.risk_budget_remaining
    sizing = compute_entry_sizing(
        signal,
        observation,
        equity=account.equity,
        risk_per_trade_pct=Decimal(str(policy.risk_per_trade_pct)),
        assumed_adverse_percent=Decimal(str(policy.assumed_adverse_percent)),
        notional_cap=Decimal(str(policy.notional_cap)),
        single_symbol_exposure_pct=Decimal(str(policy.single_symbol_exposure_pct)),
        loss_budget_remaining=remaining_loss,
        risk_budget_remaining=risk_budget_remaining,
    )
    if not sizing.allowed:
        return EntryDecision(
            status=(
                DECISION_MM_BLOCK
                if sizing.reason in ("RISK_BUDGET_EXHAUSTED", "MM_SIZING_INVALID")
                else DECISION_NO_VALID_QUANTITY
            ),
            selection=selection, signal=signal, sizing=sizing,
            symbol=observation.symbol, side=signal.side,
            quantity=sizing.quantity, reason=sizing.reason,
        )
    return EntryDecision(
        status=DECISION_ENTER, selection=selection, signal=signal,
        sizing=sizing, symbol=observation.symbol, side=signal.side,
        quantity=sizing.quantity, reason="ENTRY_READY",
    )


def invalidate_on_symbol_change(
    *,
    previous_symbol: str | None,
    new_symbol: str | None,
    position_open: bool,
) -> tuple[bool, str]:
    """Never silently re-target an open position to a different symbol."""

    if previous_symbol is None or new_symbol is None:
        return False, "NO_CHANGE"
    if previous_symbol == new_symbol:
        return False, "NO_CHANGE"
    if position_open:
        return False, "SYMBOL_CHANGE_BLOCKED_POSITION_OPEN"
    return True, "SYMBOL_CHANGED_SIGNAL_INVALIDATED"


def evaluate_position_exit(
    *,
    observation: MarketObservation | None,
    position: PositionView,
    strategy: MicrostructureEdgeStrategy | None = None,
    now: datetime,
) -> ExitDecisionView:
    if observation is None:
        return ExitDecisionView("UNKNOWN", "MARKET_DATA_UNAVAILABLE", position.side, position.symbol)
    if observation.symbol != position.symbol:
        return ExitDecisionView(
            "UNKNOWN", "SYMBOL_MISMATCH", position.side, position.symbol,
        )
    if position.entry_price is None or position.opened_at is None:
        return ExitDecisionView(
            "UNKNOWN", "POSITION_ENTRY_UNKNOWN", position.side, position.symbol,
        )
    price = observation.reference_price()
    if price is None:
        return ExitDecisionView(
            "UNKNOWN", "MARKET_PRICE_UNKNOWN", position.side, position.symbol,
        )
    engine = strategy or MicrostructureEdgeStrategy()
    state = dict(observation.strategy_features)
    state.setdefault("symbol", observation.symbol)
    evaluated_at = _utc(now).timestamp()
    # Keep the feature timestamp aligned with the observation so the strategy's
    # freshness guard uses the same evidence the caller supplied.
    state["timestamp"] = _utc(observation.observed_at).isoformat()
    decision = engine.evaluate_exit(state, {
        "symbol": position.symbol,
        "positionSide": position.side,
        "entryPrice": float(position.entry_price),
        "currentPrice": float(price),
        "openedAt": float(position.opened_at),
        "evaluatedAt": evaluated_at,
    })
    if decision.decision == "EXIT":
        return ExitDecisionView("EXIT", decision.reason, position.side, position.symbol)
    if decision.decision == "HOLD":
        return ExitDecisionView("HOLD", decision.reason, position.side, position.symbol)
    return ExitDecisionView("UNKNOWN", decision.reason, position.side, position.symbol)


def apply_cycle_result_to_budget(
    loss: Mapping[str, Any],
    *,
    net_pnl: Decimal | None,
    complete: bool,
    cycle_id: str,
    budget_usdt: Decimal,
) -> dict[str, Any]:
    """Update the durable loss budget; unknown is never zero-filled."""

    updated = dict(loss)
    updated["lastCycleId"] = cycle_id
    if not complete or net_pnl is None:
        updated["unknown"] = True
        updated["remainingUsdt"] = None
        return updated
    realized_before = _decimal(updated.get("realizedNetLossUsdt")) or Decimal("0")
    realized_after = realized_before + max(Decimal("0"), -net_pnl)
    updated["realizedNetLossUsdt"] = str(realized_after)
    updated["remainingUsdt"] = str(max(Decimal("0"), budget_usdt - realized_after))
    updated["unknown"] = False
    return updated


def can_start_next_cycle(
    *,
    loss: Mapping[str, Any],
    pending_cycle: bool,
    cycles_attempted: int,
    max_cycles: int,
    now: datetime,
    deadline_at: datetime | None,
    max_monitor_seconds: int,
) -> tuple[bool, str]:
    """Session-level continuation guard, mirroring the durable session rules."""

    if pending_cycle:
        return False, "HYRO_SESSION_PENDING_CYCLE"
    if cycles_attempted >= max_cycles:
        return False, "HYRO_SESSION_MAX_CYCLES"
    if loss.get("unknown") is True:
        return False, "HYRO_SESSION_LOSS_BUDGET_UNKNOWN"
    remaining = _decimal(loss.get("remainingUsdt"))
    if remaining is None:
        return False, "HYRO_SESSION_LOSS_BUDGET_UNKNOWN"
    if remaining <= 0:
        return False, "HYRO_SESSION_LOSS_BUDGET_EXHAUSTED"
    if deadline_at is None:
        return False, "HYRO_SESSION_DEADLINE_UNKNOWN"
    reserve = timedelta(seconds=max_monitor_seconds + 15)
    if _utc(now) + reserve >= _utc(deadline_at):
        return False, "HYRO_SESSION_TIME_LIMIT"
    return True, "CONTINUE"


@dataclass
class StrategyCycleReport:
    status: str
    reason: str
    selection: ExecutableSelection | None = None
    signal: StrategySignal | None = None
    sizing: EntrySizing | None = None
    symbol: str | None = None
    side: str | None = None
    quantity: Decimal | None = None
    submission: SubmissionView | None = None
    exit: ExitDecisionView | None = None
    safety_exit: str | None = None
    flat: bool | None = None
    open_order_count: int | None = None
    realized_net_pnl: Decimal | None = None
    fees: Decimal | None = None
    mutations: dict[str, int] = field(
        default_factory=lambda: {"place": 0, "cancel": 0, "close": 0},
    )

    def to_dict(self) -> dict[str, Any]:
        return _encoded({
            "status": self.status,
            "reason": self.reason,
            "selection": self.selection.to_dict() if self.selection else None,
            "signal": self.signal.to_dict() if self.signal else None,
            "sizing": self.sizing.to_dict() if self.sizing else None,
            "symbol": self.symbol,
            "side": self.side,
            "quantity": self.quantity,
            "submission": (
                {
                    "status": self.submission.status,
                    "orderLinkId": self.submission.order_link_id,
                    "orderAttempted": self.submission.order_attempted,
                    "orderAccepted": self.submission.order_accepted,
                    "reason": self.submission.reason,
                } if self.submission else None
            ),
            "exit": (
                {
                    "decision": self.exit.decision,
                    "reason": self.exit.reason,
                    "side": self.exit.side,
                } if self.exit else None
            ),
            "safetyExit": self.safety_exit,
            "flat": self.flat,
            "openOrderCount": self.open_order_count,
            "realizedNetPnl": self.realized_net_pnl,
            "fees": self.fees,
            "mutations": dict(self.mutations),
        })


def run_strategy_cycle(
    *,
    ports: CycleExecutionPort,
    observations: Sequence[MarketObservation],
    now: datetime,
    policy: Any,
    strategy: MicrostructureEdgeStrategy | None = None,
    client_order_id: str | None = None,
    previous_symbol: str | None = None,
    max_monitor_iterations: int = 1,
    loss_budget_remaining: Decimal | None = None,
    risk_budget_remaining: Decimal | None = None,
    safety_exit_reason: str | None = None,
    provider_selection: Any = None,
) -> StrategyCycleReport:
    """One connected cycle: select -> decide -> send -> reconcile -> exit -> flat.

    The caller is responsible for durable session counters/budget and for not
    calling this again while a prior cycle is unresolved.  Every failure state
    is fail-closed: no retry of an unknown mutation and no new entry while a
    position or open order exists.
    """

    now = _utc(now)
    engine = strategy or MicrostructureEdgeStrategy()
    account = ports.read_account()
    if not account.complete:
        return StrategyCycleReport(
            status=CYCLE_BLOCKED,
            reason=account.reasons[0] if account.reasons else "ACCOUNT_READ_INCOMPLETE",
            open_order_count=account.open_order_count,
        )
    if not account.target_active:
        return StrategyCycleReport(status=CYCLE_BLOCKED, reason="TARGET_NOT_ACTIVE")
    if account.violation_count not in (0, None):
        return StrategyCycleReport(status=CYCLE_BLOCKED, reason="TRIAL_VIOLATION")
    if account.open_order_count not in (0, None):
        return StrategyCycleReport(
            status=CYCLE_BLOCKED, reason="OPEN_ORDERS_PRESENT",
            open_order_count=account.open_order_count,
        )

    open_positions = tuple(p for p in account.positions if p.size != 0)
    if open_positions:
        if len(open_positions) > 1:
            return StrategyCycleReport(
                status=CYCLE_BLOCKED, reason="MULTIPLE_POSITIONS_UNSUPPORTED",
            )
        position = open_positions[0]
        changed, invalidation = invalidate_on_symbol_change(
            previous_symbol=previous_symbol,
            new_symbol=position.symbol,
            position_open=True,
        )
        if changed:  # pragma: no cover - unreachable by construction
            return StrategyCycleReport(
                status=CYCLE_BLOCKED, reason=invalidation, symbol=position.symbol,
            )
        observation = ports.read_market(position.symbol)
        exit_view = evaluate_position_exit(
            observation=observation, position=position, strategy=engine, now=now,
        )
        report = StrategyCycleReport(
            status=CYCLE_HELD, reason=exit_view.reason or "HOLD",
            symbol=position.symbol, side=position.side, exit=exit_view,
        )
        if exit_view.decision != "EXIT":
            if safety_exit_reason is None:
                return report
            # A session safety exit is not a strategy EXIT.  It is reported in
            # its own field so the two causes are never conflated.
            report.reason = safety_exit_reason
            report.safety_exit = safety_exit_reason
        close = ports.close_position(position.symbol)
        report.mutations["close"] = 1
        if close.status != "SUCCEEDED":
            report.status = CYCLE_UNKNOWN
            report.reason = close.reason or "CLOSE_UNKNOWN"
            return report
        after = ports.read_account()
        report.flat = after.complete and after.flat()
        report.open_order_count = after.open_order_count
        if not report.flat:
            report.status = CYCLE_UNKNOWN
            report.reason = "FLAT_NOT_CONFIRMED"
            return report
        report.status = CYCLE_EXITED
        if report.safety_exit is None:
            report.reason = exit_view.reason or "EXITED"
        return report

    decision = plan_entry_decision(
        observations,
        account=account,
        now=now,
        policy=policy,
        strategy=engine,
        excluded_symbols=(),
        loss_budget_remaining=loss_budget_remaining,
        risk_budget_remaining=risk_budget_remaining,
        provider_selection=provider_selection,
    )
    report = StrategyCycleReport(
        status=CYCLE_NO_EXECUTABLE_SYMBOL,
        reason=decision.reason,
        selection=decision.selection,
        signal=decision.signal,
        sizing=decision.sizing,
        symbol=decision.symbol,
        side=decision.side,
        quantity=decision.quantity,
    )
    if decision.status == DECISION_NO_TRADE:
        report.status = CYCLE_NO_TRADE
        return report
    if decision.status == DECISION_NO_EXECUTABLE_SYMBOL:
        return report
    if decision.status in (DECISION_DATA_UNAVAILABLE, DECISION_MM_BLOCK):
        report.status = (
            CYCLE_MM_BLOCK
            if decision.status == DECISION_MM_BLOCK else CYCLE_BLOCKED
        )
        return report
    if decision.status == DECISION_NO_VALID_QUANTITY:
        report.status = CYCLE_NO_VALID_QUANTITY
        return report
    if decision.status != DECISION_ENTER or decision.symbol is None:
        report.status = CYCLE_BLOCKED
        return report

    changed, invalidation = invalidate_on_symbol_change(
        previous_symbol=previous_symbol,
        new_symbol=decision.symbol,
        position_open=False,
    )
    if changed:
        # The prior signal/intent/quantity is invalidated; this cycle simply
        # recomputes against the newly selected symbol.
        report.reason = invalidation

    observation = decision.selection.selected
    assert observation is not None
    order_link_id = client_order_id or (
        "hyro-cc-" + sha256(
            f"{decision.symbol}|{decision.side}|{decision.quantity}|"
            f"{_utc(now).isoformat()}".encode("utf-8")
        ).hexdigest()[:24]
    )
    submission = ports.submit_entry(
        symbol=decision.symbol,
        side=decision.side or "",
        quantity=decision.quantity,
        client_order_id=order_link_id,
        strategy_state=decision.signal.strategy_state if decision.signal else {},
        runtime_context=observation.runtime_context,
    )
    report.submission = submission
    if submission.order_attempted:
        report.mutations["place"] = 1
    if submission.status == "REJECTED":
        report.status = CYCLE_BLOCKED
        report.reason = submission.reason or "ORDER_REJECTED"
        return report
    if submission.status != "SUCCEEDED":
        report.status = CYCLE_UNKNOWN
        report.reason = submission.reason or "ORDER_UNKNOWN_RECONCILE_REQUIRED"
        return report

    # Reconcile the accepted order before managing the position.  An unreadable
    # or ambiguous account state is never treated as flat.
    reconciled = ports.read_account()
    report.open_order_count = reconciled.open_order_count
    if not reconciled.complete:
        report.status = CYCLE_UNKNOWN
        report.reason = "POST_SEND_READ_INCOMPLETE"
        return report
    positions = tuple(p for p in reconciled.positions if p.size != 0)
    if not positions:
        report.status = CYCLE_UNKNOWN
        report.reason = "POSITION_NOT_OBSERVED"
        return report
    if len(positions) > 1:
        report.status = CYCLE_UNKNOWN
        report.reason = "MULTIPLE_POSITIONS_UNSUPPORTED"
        return report
    position = positions[0]
    if position.symbol != decision.symbol:
        report.status = CYCLE_UNKNOWN
        report.reason = "POST_SEND_SYMBOL_MISMATCH"
        return report

    exit_view = evaluate_position_exit(
        observation=observation, position=position, strategy=engine, now=now,
    )
    report.exit = exit_view
    for _ in range(max(0, max_monitor_iterations - 1)):
        if exit_view.decision == "EXIT":
            break
        observation = ports.read_market(position.symbol) or observation
        exit_view = evaluate_position_exit(
            observation=observation, position=position, strategy=engine, now=now,
        )
        report.exit = exit_view
    if exit_view.decision != "EXIT":
        if safety_exit_reason is None:
            report.status = CYCLE_HELD
            report.reason = exit_view.reason or "HOLD"
            return report
        report.safety_exit = safety_exit_reason

    close = ports.close_position(position.symbol)
    report.mutations["close"] = 1
    if close.status != "SUCCEEDED":
        report.status = CYCLE_UNKNOWN
        report.reason = close.reason or "CLOSE_UNKNOWN"
        return report
    after = ports.read_account()
    report.flat = after.complete and after.flat()
    report.open_order_count = after.open_order_count
    if not report.flat:
        report.status = CYCLE_UNKNOWN
        report.reason = "FLAT_NOT_CONFIRMED"
        return report
    report.status = CYCLE_COMPLETED
    if report.safety_exit is not None:
        report.reason = report.safety_exit
    else:
        report.reason = exit_view.reason or "EXITED_FLAT"
    return report
