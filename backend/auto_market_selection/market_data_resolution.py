"""Work FF-03 market data source independence.

The provider that owns an instrument universe is **not** necessarily the venue
that supplies the observable market.  This module makes that separation
explicit and keeps it auditable:

* provider identity (who owns the account and the official universe),
* execution venue (where an order would be routed by Work CC),
* official instrument universe (which instruments this account may trade),
* market data venue (which registered feed supplies price/depth), and
* canonical instrument identity (the provider-neutral symbol).

A ticker name match alone is never accepted as compatibility evidence.  When no
registered market data source can observe an instrument, the resolution is
``MARKET_DATA_UNAVAILABLE`` (or ``MARKET_DATA_CONNECTIVITY_UNKNOWN``) and the
instrument stays visible in the official universe without becoming an
executable selection candidate.

No network call, credential read, or provider connection is performed here.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional, Tuple

from .provider_contract import CapabilityStatus
from .provider_universe import AssetClass


MARKET_DATA_CONTRACT_VERSION = "work-ff-03-market-data/v1"

KUCOIN_FUTURES_PUBLIC_VENUE = "KUCOIN_FUTURES_PUBLIC"
HYRO_NATIVE_OBSERVATION_VENUE = "HYRO_NATIVE_OBSERVATION"


class MarketDataResolutionStatus(str, Enum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class MarketDataReason(str, Enum):
    MARKET_DATA_UNAVAILABLE = "MARKET_DATA_UNAVAILABLE"
    MARKET_DATA_CONNECTIVITY_UNKNOWN = "MARKET_DATA_CONNECTIVITY_UNKNOWN"
    MARKET_DATA_ASSET_CLASS_UNKNOWN = "MARKET_DATA_ASSET_CLASS_UNKNOWN"
    MARKET_DATA_ASSET_CLASS_MISMATCH = "MARKET_DATA_ASSET_CLASS_MISMATCH"
    MARKET_DATA_PROVIDER_MISMATCH = "MARKET_DATA_PROVIDER_MISMATCH"
    MARKET_DATA_VENUE_MISMATCH = "MARKET_DATA_VENUE_MISMATCH"
    MARKET_DATA_SYMBOL_ONLY_MATCH = "MARKET_DATA_SYMBOL_ONLY_MATCH"
    MARKET_DATA_CONTRACT_MISMATCH = "MARKET_DATA_CONTRACT_MISMATCH"
    MARKET_DATA_QUANTITY_UNIT_MISMATCH = "MARKET_DATA_QUANTITY_UNIT_MISMATCH"
    MARKET_DATA_PRICE_UNIT_MISMATCH = "MARKET_DATA_PRICE_UNIT_MISMATCH"
    MARKET_DATA_PRICE_DEVIATION_INVALID = "MARKET_DATA_PRICE_DEVIATION_INVALID"


def _text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _asset_classes(values) -> Tuple[AssetClass, ...]:
    items = tuple(values or ())
    if not items:
        raise ValueError("asset_classes must not be empty")
    normalized = []
    for item in items:
        if isinstance(item, AssetClass):
            normalized.append(item)
        else:
            normalized.append(AssetClass(str(item).strip().upper()))
    if AssetClass.UNKNOWN in normalized:
        raise ValueError("UNKNOWN asset class cannot be registered as market data coverage")
    return tuple(sorted(set(normalized), key=lambda entry: entry.value))


@dataclass(frozen=True)
class MarketDataSourceRegistration:
    """One registered market data source and the coverage it actually provides."""

    venue_id: str
    display_name: str
    provider_ids: Tuple[str, ...]
    asset_classes: Tuple[AssetClass, ...]
    canonicalization: str
    symbol_semantics: str
    quantity_semantics: str
    connectivity_status: CapabilityStatus
    provenance: str
    contract_version: str = MARKET_DATA_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != MARKET_DATA_CONTRACT_VERSION:
            raise ValueError("unsupported market data contract version")
        object.__setattr__(self, "venue_id", _text("venue_id", self.venue_id).upper())
        object.__setattr__(self, "display_name", _text("display_name", self.display_name))
        providers = tuple(_text("provider_id", item).upper() for item in (self.provider_ids or ()))
        if not providers:
            raise ValueError("provider_ids must not be empty")
        object.__setattr__(self, "provider_ids", providers)
        object.__setattr__(self, "asset_classes", _asset_classes(self.asset_classes))
        for name in ("canonicalization", "symbol_semantics", "quantity_semantics", "provenance"):
            object.__setattr__(self, name, _text(name, getattr(self, name)))
        if not isinstance(self.connectivity_status, CapabilityStatus):
            object.__setattr__(
                self,
                "connectivity_status",
                CapabilityStatus(str(self.connectivity_status).upper()),
            )

    def covers(self, provider_id: object, asset_class: AssetClass) -> bool:
        if str(provider_id or "").strip().upper() not in self.provider_ids:
            return False
        return asset_class in self.asset_classes

    def to_dict(self) -> dict:
        return {
            "contractVersion": self.contract_version,
            "venueId": self.venue_id,
            "displayName": self.display_name,
            "providerIds": list(self.provider_ids),
            "assetClasses": [item.value for item in self.asset_classes],
            "canonicalization": self.canonicalization,
            "symbolSemantics": self.symbol_semantics,
            "quantitySemantics": self.quantity_semantics,
            "connectivity": self.connectivity_status.value,
            "provenance": self.provenance,
        }


@dataclass(frozen=True)
class MarketDataResolution:
    """Resolution of the market data source for one provider/asset-class scope."""

    status: MarketDataResolutionStatus
    provider_id: str
    asset_class: str
    venue_id: Optional[str] = None
    registration: Optional[MarketDataSourceRegistration] = None
    reason_codes: Tuple[str, ...] = ()
    provenance: Optional[str] = None
    contract_version: str = MARKET_DATA_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.status, MarketDataResolutionStatus):
            raise TypeError("MarketDataResolutionStatus required")
        object.__setattr__(self, "provider_id", str(self.provider_id).strip().upper())
        object.__setattr__(self, "asset_class", str(self.asset_class).strip().upper())
        if self.venue_id is not None:
            object.__setattr__(self, "venue_id", _text("venue_id", self.venue_id).upper())
        object.__setattr__(self, "reason_codes", tuple(str(item) for item in (self.reason_codes or ())))

    @property
    def available(self) -> bool:
        return self.status is MarketDataResolutionStatus.AVAILABLE

    def to_dict(self) -> dict:
        return {
            "contractVersion": self.contract_version,
            "status": self.status.value,
            "providerId": self.provider_id,
            "assetClass": self.asset_class,
            "venueId": self.venue_id,
            "reasonCodes": list(self.reason_codes),
            "provenance": self.provenance,
            "registration": self.registration.to_dict() if self.registration else None,
        }


class MarketDataSourceRegistry:
    """Explicit registry of market data sources.  No implicit fallback exists."""

    def __init__(self, registrations=()) -> None:
        self._by_venue = {}
        for registration in registrations:
            self.register(registration)

    def register(self, registration: MarketDataSourceRegistration) -> MarketDataSourceRegistration:
        if not isinstance(registration, MarketDataSourceRegistration):
            raise TypeError("MarketDataSourceRegistration required")
        existing = self._by_venue.get(registration.venue_id)
        if existing is not None:
            if existing == registration:
                return existing
            raise ValueError(f"market data venue {registration.venue_id} already registered")
        self._by_venue[registration.venue_id] = registration
        return registration

    def registrations(self) -> Tuple[MarketDataSourceRegistration, ...]:
        return tuple(self._by_venue[key] for key in sorted(self._by_venue))

    def resolve(
        self, *, provider_id: object, asset_class: AssetClass,
        requested_venue: Optional[object] = None,
    ) -> MarketDataResolution:
        provider_key = str(provider_id or "").strip().upper()
        asset_key = asset_class if isinstance(asset_class, AssetClass) else AssetClass(
            str(asset_class).strip().upper()
        )
        if asset_key is AssetClass.UNKNOWN:
            return MarketDataResolution(
                status=MarketDataResolutionStatus.UNKNOWN,
                provider_id=provider_key,
                asset_class=asset_key.value,
                reason_codes=(MarketDataReason.MARKET_DATA_ASSET_CLASS_UNKNOWN.value,),
            )

        requested = (
            str(getattr(requested_venue, "value", requested_venue) or "").strip().upper()
        )
        candidates = [
            item for item in self._by_venue.values() if item.covers(provider_key, asset_key)
        ]
        if requested:
            candidates = [item for item in candidates if item.venue_id == requested]
        if not candidates:
            reason = (
                MarketDataReason.MARKET_DATA_VENUE_MISMATCH.value if requested
                else MarketDataReason.MARKET_DATA_UNAVAILABLE.value
            )
            return MarketDataResolution(
                status=MarketDataResolutionStatus.UNAVAILABLE,
                provider_id=provider_key,
                asset_class=asset_key.value,
                reason_codes=(reason,),
            )

        registration = candidates[0]
        if registration.connectivity_status is CapabilityStatus.AVAILABLE:
            status = MarketDataResolutionStatus.AVAILABLE
            reasons = ()
        elif registration.connectivity_status is CapabilityStatus.UNKNOWN:
            status = MarketDataResolutionStatus.UNKNOWN
            reasons = (MarketDataReason.MARKET_DATA_CONNECTIVITY_UNKNOWN.value,)
        else:
            status = MarketDataResolutionStatus.UNAVAILABLE
            reasons = (MarketDataReason.MARKET_DATA_UNAVAILABLE.value,)
        return MarketDataResolution(
            status=status,
            provider_id=provider_key,
            asset_class=asset_key.value,
            venue_id=registration.venue_id,
            registration=registration,
            reason_codes=reasons,
            provenance=registration.provenance,
        )

    def to_dict(self) -> dict:
        return {
            "contractVersion": MARKET_DATA_CONTRACT_VERSION,
            "venues": [item.to_dict() for item in self.registrations()],
        }


def verify_instrument_market_data(
    *,
    instrument,
    compatibility,
    asset_class: Optional[AssetClass] = None,
) -> Tuple[MarketDataResolutionStatus, Tuple[str, ...]]:
    """Validate *contract-level* compatibility for one instrument.

    ``compatibility`` is the existing ``MarketDataCompatibility`` evidence
    object (duck-typed to avoid a circular import).  Absent evidence yields
    ``UNKNOWN``; never ``COMPATIBLE``.
    """

    reasons = []
    declared = getattr(instrument, "asset_class", AssetClass.UNKNOWN)
    effective_asset_class = asset_class or declared
    if declared is not AssetClass.UNKNOWN and asset_class is not None and declared is not asset_class:
        reasons.append(MarketDataReason.MARKET_DATA_ASSET_CLASS_MISMATCH.value)

    if compatibility is None:
        return (
            MarketDataResolutionStatus.UNKNOWN,
            tuple(dict.fromkeys(reasons + [MarketDataReason.MARKET_DATA_UNAVAILABLE.value])),
        )

    flags = {
        "symbol": getattr(compatibility, "symbol_compatible", None),
        "contract": getattr(compatibility, "contract_compatible", None),
        "quantity": getattr(compatibility, "quantity_unit_compatible", None),
        "price": getattr(compatibility, "price_unit_compatible", None),
        "deviation": getattr(compatibility, "price_deviation_validated", None),
    }
    mapping = {
        "contract": MarketDataReason.MARKET_DATA_CONTRACT_MISMATCH.value,
        "quantity": MarketDataReason.MARKET_DATA_QUANTITY_UNIT_MISMATCH.value,
        "price": MarketDataReason.MARKET_DATA_PRICE_UNIT_MISMATCH.value,
        "deviation": MarketDataReason.MARKET_DATA_PRICE_DEVIATION_INVALID.value,
    }
    for key, reason in mapping.items():
        if flags[key] is False:
            reasons.append(reason)
    if flags["symbol"] is False:
        reasons.append(MarketDataReason.MARKET_DATA_PROVIDER_MISMATCH.value)

    # A ticker-name match only (every semantic flag undeclared) is insufficient.
    if (
        flags["symbol"] is True
        and all(flags[key] is None for key in ("contract", "quantity", "price", "deviation"))
    ):
        return (
            MarketDataResolutionStatus.UNKNOWN,
            tuple(dict.fromkeys(reasons + [MarketDataReason.MARKET_DATA_SYMBOL_ONLY_MATCH.value])),
        )

    if reasons:
        return MarketDataResolutionStatus.UNAVAILABLE, tuple(dict.fromkeys(reasons))
    if any(value is None for value in flags.values()):
        return (
            MarketDataResolutionStatus.UNKNOWN,
            (MarketDataReason.MARKET_DATA_CONNECTIVITY_UNKNOWN.value,),
        )
    return MarketDataResolutionStatus.AVAILABLE, ()


def default_market_data_registry() -> MarketDataSourceRegistry:
    """Built-in market data coverage for this build.

    Only KuCoin public futures data is registered as connectable.  HyroTrader is
    registered with ``UNKNOWN`` connectivity because FF-03 does not own a
    verified native Hyro market data adapter; the instrument universe therefore
    fails closed for data compatibility without claiming a Bybit feed.
    """

    return MarketDataSourceRegistry(
        (
            MarketDataSourceRegistration(
                venue_id=KUCOIN_FUTURES_PUBLIC_VENUE,
                display_name="KuCoin Futures Public",
                provider_ids=("KUCOIN_FUTURES",),
                asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
                canonicalization="KUCOIN_FUTURES_V1",
                symbol_semantics="CONTRACT_SYMBOL",
                quantity_semantics="CONTRACT_COUNT",
                connectivity_status=CapabilityStatus.AVAILABLE,
                provenance="MARKET_DATA_REGISTRY_BUILTIN",
            ),
            MarketDataSourceRegistration(
                venue_id=HYRO_NATIVE_OBSERVATION_VENUE,
                display_name="HyroTrader Native Observation",
                provider_ids=("HYROTRADER",),
                asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
                canonicalization="NATIVE_PROVIDER",
                symbol_semantics="PROVIDER_NATIVE",
                quantity_semantics="BASE_ASSET",
                connectivity_status=CapabilityStatus.UNKNOWN,
                provenance="MARKET_DATA_REGISTRY_BUILTIN",
            ),
        )
    )


__all__ = [
    "MARKET_DATA_CONTRACT_VERSION",
    "KUCOIN_FUTURES_PUBLIC_VENUE",
    "HYRO_NATIVE_OBSERVATION_VENUE",
    "MarketDataResolutionStatus",
    "MarketDataReason",
    "MarketDataSourceRegistration",
    "MarketDataResolution",
    "MarketDataSourceRegistry",
    "verify_instrument_market_data",
    "default_market_data_registry",
]
