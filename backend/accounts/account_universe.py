"""Account-scoped market universe authority (fail-closed).

The official universe is never inferred from a provider-wide listing, never
substituted from a KuCoin universe, and never fabricated.  ``get_instruments``
on the Hyro provider is symbol-required (confirmed in CC-DEV-007/008), so the
only verifiable universe is the set of individually confirmed instruments.

A universe therefore carries an explicit completeness status; the default is
``UNCONFIRMED_NOT_CALLED`` with no symbols, which downstream market selection
must treat as ``NO_EXECUTABLE_SYMBOL``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Mapping, Protocol

from .models import AccountId, ExecutionVenue

_SYMBOL = re.compile(r"^[A-Z0-9]{2,20}$")
_OPAQUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")


class UniverseCompleteness(str, Enum):
    UNCONFIRMED_NOT_CALLED = "UNCONFIRMED_NOT_CALLED"
    UNKNOWN_UNIVERSE = "UNKNOWN_UNIVERSE"
    RESTRICTED_REGISTERED_UNIVERSE = "RESTRICTED_REGISTERED_UNIVERSE"
    PARTIAL_UNIVERSE = "PARTIAL_UNIVERSE"
    FULL_PROVIDER_SNAPSHOT = "FULL_PROVIDER_SNAPSHOT"


@dataclass(frozen=True)
class UniverseInstrument:
    """Provider-confirmed instrument metadata (every field optional/honest).

    Unobserved metadata stays ``None``; it is never zero-filled or inferred from
    a different venue.  ``provenance`` distinguishes a confirmed provider row
    from a normalized-but-unconfirmed candidate.
    """

    symbol: str
    contract_type: str | None = None
    qty_unit: str | None = None
    qty_step: str | None = None
    min_qty: str | None = None
    max_qty: str | None = None
    min_notional: str | None = None
    tick_size: str | None = None
    contract_multiplier: str | None = None
    max_leverage: str | None = None
    provenance: str = "UNCONFIRMED"

    def __post_init__(self) -> None:
        if not isinstance(self.symbol, str) or not _SYMBOL.fullmatch(self.symbol):
            raise ValueError("symbol must be an uppercase symbol string")
        for name in (
            "contract_type", "qty_unit", "qty_step", "min_qty", "max_qty",
            "min_notional", "tick_size", "contract_multiplier", "max_leverage",
        ):
            value = getattr(self, name)
            if value is not None and (not isinstance(value, str) or not value):
                raise ValueError(f"{name} must be a non-empty string or None")
        if not isinstance(self.provenance, str) or not _OPAQUE.fullmatch(self.provenance):
            raise ValueError("provenance must be a safe opaque string")

    def to_dict(self) -> dict[str, object]:
        return {
            "symbol": self.symbol,
            "contractType": self.contract_type,
            "qtyUnit": self.qty_unit,
            "qtyStep": self.qty_step,
            "minQty": self.min_qty,
            "maxQty": self.max_qty,
            "minNotional": self.min_notional,
            "tickSize": self.tick_size,
            "contractMultiplier": self.contract_multiplier,
            "maxLeverage": self.max_leverage,
            "provenance": self.provenance,
        }


# Allow-listed ``get_instruments`` row keys.  Any other key in a provider row is
# counted as *uninterpreted* and is never adopted into an instrument document.
_INSTRUMENT_KEYS = {
    "symbol": "symbol",
    "contractType": "contract_type",
    "qtyUnit": "qty_unit",
    "qtyStep": "qty_step",
    "minQty": "min_qty",
    "maxQty": "max_qty",
    "minNotional": "min_notional",
    "tickSize": "tick_size",
    "contractMultiplier": "contract_multiplier",
    "maxLeverage": "max_leverage",
}


def normalize_instrument_row(row: Mapping[str, object]) -> UniverseInstrument:
    """Normalize a confirmed provider instrument row into a typed document.

    Only allow-listed keys are adopted; everything else is ignored (but not
    interpreted).  This keeps a provider row that carries unknown fields from
    becoming an over-confident instrument document.
    """
    if not isinstance(row, Mapping):
        raise ValueError("instrument row must be a mapping")
    symbol = row.get("symbol")
    if not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol):
        raise ValueError("instrument row requires an uppercase symbol")
    values: dict[str, object] = {"symbol": symbol, "provenance": "CONFIRMED"}
    for key, field_name in _INSTRUMENT_KEYS.items():
        raw = row.get(key)
        if raw is not None and isinstance(raw, str) and raw:
            values[field_name] = raw
    return UniverseInstrument(**values)


@dataclass(frozen=True)
class AccountUniverseResult:
    """The symbols usable for an account at a point in time, with honesty flags."""

    account_id: AccountId
    venue: ExecutionVenue
    completeness: UniverseCompleteness
    revision: str | None
    symbols: tuple[str, ...] = ()
    authority: str = "UNCONFIRMED"
    observed_at: datetime | None = None
    provider_id: str | None = None
    market_data_venue: str | None = None
    instruments: tuple[UniverseInstrument, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.account_id, AccountId):
            raise TypeError("account_id must be AccountId")
        if not isinstance(self.venue, ExecutionVenue):
            raise TypeError("venue must be ExecutionVenue")
        try:
            completeness = UniverseCompleteness(self.completeness)
        except (TypeError, ValueError) as exc:
            raise ValueError("unknown universe completeness") from exc
        object.__setattr__(self, "completeness", completeness)
        if self.revision is not None and (not isinstance(self.revision, str) or not self.revision):
            raise ValueError("revision must be a non-empty string or None")
        if not isinstance(self.symbols, tuple) or any(
            not isinstance(item, str) or not _SYMBOL.fullmatch(item) for item in self.symbols
        ):
            raise ValueError("symbols must be a tuple of uppercase symbol strings")
        if len(set(self.symbols)) != len(self.symbols):
            raise ValueError("symbols must not contain duplicates")
        if not isinstance(self.authority, str) or not self.authority:
            raise ValueError("authority must be a non-empty string")
        if self.observed_at is not None and (
            not isinstance(self.observed_at, datetime) or self.observed_at.tzinfo is None
        ):
            raise TypeError("observed_at must be timezone-aware or None")
        if self.provider_id is not None and (
            not isinstance(self.provider_id, str) or not _OPAQUE.fullmatch(self.provider_id)
        ):
            raise ValueError("provider_id must be a safe opaque string or None")
        if self.market_data_venue is not None and (
            not isinstance(self.market_data_venue, str) or not _OPAQUE.fullmatch(self.market_data_venue)
        ):
            raise ValueError("market_data_venue must be a safe opaque string or None")
        if not isinstance(self.instruments, tuple) or any(
            not isinstance(item, UniverseInstrument) for item in self.instruments
        ):
            raise TypeError("instruments must be a tuple of UniverseInstrument")
        instrument_symbols = {item.symbol for item in self.instruments}
        if not instrument_symbols <= set(self.symbols):
            raise ValueError("instruments must only reference declared symbols")

    @property
    def has_executable_symbols(self) -> bool:
        return self.completeness is not UniverseCompleteness.UNCONFIRMED_NOT_CALLED and bool(self.symbols)

    def to_dict(self) -> dict[str, object]:
        return {
            "account_id": self.account_id.value,
            "venue": self.venue.value,
            "completeness": self.completeness.value,
            "revision": self.revision,
            "symbols": list(self.symbols),
            "authority": self.authority,
            "observed_at": self.observed_at.isoformat().replace("+00:00", "Z") if self.observed_at else None,
            "provider_id": self.provider_id,
            "market_data_venue": self.market_data_venue,
            "instruments": [item.to_dict() for item in self.instruments],
        }


class AccountUniverseAuthority(Protocol):
    def universe_for(self, account_id: AccountId, venue: ExecutionVenue) -> AccountUniverseResult: ...


class FailClosedAccountUniverseAuthority:
    """Default authority: nothing is confirmed, so nothing is executable."""

    def universe_for(self, account_id: AccountId, venue: ExecutionVenue) -> AccountUniverseResult:
        return AccountUniverseResult(
            account_id,
            venue,
            UniverseCompleteness.UNCONFIRMED_NOT_CALLED,
            None,
            (),
            "UNCONFIRMED",
        )


def universe_from_instruments(
    account_id: AccountId,
    venue: ExecutionVenue,
    instruments: tuple[UniverseInstrument, ...],
    *,
    authority: str = "SYMBOL_CONFIRMED",
    provider_id: str | None = None,
    market_data_venue: str | None = None,
    observed_at: datetime | None = None,
) -> AccountUniverseResult:
    """Build a restricted, account-scoped universe from individually confirmed
    instruments.  This is the *only* honest universe: ``get_instruments`` is
    symbol-required, so a full provider snapshot is never claimed."""
    symbols = tuple(item.symbol for item in instruments)
    return AccountUniverseResult(
        account_id,
        venue,
        UniverseCompleteness.RESTRICTED_REGISTERED_UNIVERSE if instruments
        else UniverseCompleteness.UNCONFIRMED_NOT_CALLED,
        None,
        symbols,
        authority,
        observed_at=observed_at,
        provider_id=provider_id,
        market_data_venue=market_data_venue,
        instruments=instruments,
    )


class ConfirmedInstrumentUniverseAuthority:
    """Serve a fixed, per-account set of already-confirmed instruments.

    This is an internal/test authority for representing a verified-but-partial
    universe.  It never performs a bulk listing and never substitutes a KuCoin
    universe; it only returns the instruments that were individually confirmed.
    """

    def __init__(self, instruments_by_account: Mapping[AccountId, tuple[UniverseInstrument, ...]]) -> None:
        self._map = dict(instruments_by_account)

    def universe_for(self, account_id: AccountId, venue: ExecutionVenue) -> AccountUniverseResult:
        instruments = self._map.get(account_id, ())
        return universe_from_instruments(
            account_id,
            venue,
            tuple(instruments),
            provider_id="HYRO_MCP",
            market_data_venue="KUCOIN_MARKET_OBSERVATION",
            observed_at=datetime.now(timezone.utc),
        )
