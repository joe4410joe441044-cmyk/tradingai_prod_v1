"""Work FF-02 provider-aware normalized market universe contracts.

This module is the smallest provider abstraction required by AUTO MARKET
SELECTION.  It does not rank markets, size positions or create orders.  It
normalizes a provider-supplied instrument universe (KuCoin Futures or a
HyroTrader/Crypto Prop provider such as Bybit Demo) into the shape the existing
``MarketScanner`` and ``CandidateRankingEngine`` already consume.

Two rules are deliberately enforced here:

* Instrument existence/tradability and account-specific eligibility are kept
  separate.  ``trading_status`` describes the instrument; ``account_eligible``
  describes whether this specific account may trade it.
* Quantity-unit semantics are explicit.  A KuCoin contract-count quantity is
  never silently treated as a Hyro base-asset quantity.  Base-asset instruments
  resolve to ``contract_multiplier == 1`` for the reused MM calculations.

No provider token, credential or raw account identifier is accepted or
serialized by this module.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from typing import Optional, Tuple

from backend.accounts.models import (
    AccountIdentity,
    AccountType,
    PropProgram,
)
from backend.market.kucoin_futures_public import FuturesContractMetadata


PROVIDER_UNIVERSE_SCHEMA_VERSION = "tradingai-provider-universe/v1"

HYRO_PROVIDER = "HYROTRADER"
HYRO_EXECUTION_VENUES = frozenset({"HYRO_MCP", "BYBIT_DEMO"})

# KuCoin public futures venues.  These are the common market-analysis feeds for
# Work CC (Market Selection, Microstructure, Micro Edge, Trading Cycle) and are
# therefore permitted as a *market-data* venue for a Hyro candidate.  They are
# never permitted as a Hyro *execution* venue: ``HYRO_EXECUTION_VENUES`` excludes
# them, so a KuCoin execution fallback is disabled by construction.
KUCOIN_MARKET_DATA_VENUES = frozenset({
    "KUCOIN", "KUCOIN_FUTURES", "KUCOIN_FUTURES_PUBLIC",
})

_TRADABLE_STATUSES = frozenset({"OPEN", "TRADING", "ACTIVE", "ONLINE"})


def _utc(name: str, value: object) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TypeError(f"{name} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _optional_text(name: str, value: object) -> Optional[str]:
    if value is None:
        return None
    return _text(name, value)


def _optional_decimal(name: str, value: object) -> Optional[Decimal]:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError(f"{name} must be Decimal or None")
    if not isinstance(value, Decimal):
        raise TypeError(f"{name} must be Decimal or None")
    if not value.is_finite():
        raise ValueError(f"{name} must be finite")
    return value


def _encoded(value: object) -> object:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, datetime):
        return _utc("value", value).isoformat().replace("+00:00", "Z")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, tuple):
        return [_encoded(item) for item in value]
    if hasattr(value, "to_dict"):
        return value.to_dict()
    return value


def normalize_provider_symbol(symbol: object) -> str:
    """Provider-neutral canonical symbol.

    Unlike the KuCoin helper this performs **no** KuCoin-specific mutation
    (no XBT rewrite, no trailing-``M`` stripping).  Provider adapters must
    supply their own native canonical form; this only trims and upper-cases.
    """

    if not isinstance(symbol, str) or not symbol.strip():
        raise ValueError("provider symbol must be a non-empty string")
    return symbol.strip().replace(" ", "").upper()


class UniverseCompleteness(str, Enum):
    FULL = "FULL"
    RESTRICTED = "RESTRICTED"
    PARTIAL = "PARTIAL"
    UNKNOWN = "UNKNOWN"


class AssetClass(str, Enum):
    """Capability-level asset class of one normalized instrument.

    ``UNKNOWN`` means the provider adapter did not declare the asset class.
    It is never silently promoted to a tradable asset class; consumers that
    require an explicit asset class fail closed on ``UNKNOWN``.
    """

    CRYPTOCURRENCY_FUTURES = "CRYPTOCURRENCY_FUTURES"
    CRYPTOCURRENCY_SPOT = "CRYPTOCURRENCY_SPOT"
    FX = "FX"
    INDEX = "INDEX"
    COMMODITY = "COMMODITY"
    EQUITY = "EQUITY"
    UNKNOWN = "UNKNOWN"


class QuantityUnit(str, Enum):
    CONTRACT = "CONTRACT"
    BASE_ASSET = "BASE_ASSET"
    QUOTE_ASSET = "QUOTE_ASSET"
    UNKNOWN = "UNKNOWN"


# Account eligibility is an execution fact.  It must not make a structurally
# complete instrument invisible to market analysis.
_EXECUTION_ELIGIBILITY_REASONS = frozenset({
    "ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN",
})


class ProviderInstrumentReason(str, Enum):
    QUANTITY_UNIT_UNKNOWN = "QUANTITY_UNIT_UNKNOWN"
    QUANTITY_UNIT_INCONSISTENT = "QUANTITY_UNIT_INCONSISTENT"
    CONTRACT_MULTIPLIER_MISSING = "CONTRACT_MULTIPLIER_MISSING"
    QUANTITY_STEP_MISSING = "QUANTITY_STEP_MISSING"
    MINIMUM_QUANTITY_MISSING = "MINIMUM_QUANTITY_MISSING"
    TICK_SIZE_MISSING = "TICK_SIZE_MISSING"
    TRADING_STATUS_UNKNOWN = "TRADING_STATUS_UNKNOWN"
    MAXIMUM_QUANTITY_INVALID = "MAXIMUM_QUANTITY_INVALID"
    QUANTITY_RANGE_INCONSISTENT = "QUANTITY_RANGE_INCONSISTENT"
    OBSERVED_AT_MISSING = "OBSERVED_AT_MISSING"


def provider_identity(account_identity: AccountIdentity) -> str:
    """Derive provider identity from the existing account identity contract."""

    if not isinstance(account_identity, AccountIdentity):
        raise TypeError("AccountIdentity required")
    if (
        account_identity.account_type is AccountType.PROP
        and account_identity.prop_program is PropProgram.HYROTRADER
    ):
        return HYRO_PROVIDER
    return account_identity.execution_venue.value


def account_stage(account_identity: AccountIdentity) -> str:
    """Applicable stage label for universe/selection binding."""

    if not isinstance(account_identity, AccountIdentity):
        raise TypeError("AccountIdentity required")
    if account_identity.prop_phase is not None:
        return account_identity.prop_phase.value
    return "NORMAL"


@dataclass(frozen=True)
class ProviderInstrument:
    """One normalized instrument with explicit account-specific evidence."""

    symbol: str
    exchange_symbol: str
    quantity_unit: QuantityUnit
    trading_status: Optional[str] = None
    category: Optional[str] = None
    contract_type: Optional[str] = None
    account_eligible: Optional[bool] = None
    quantity_step: Optional[Decimal] = None
    minimum_quantity: Optional[Decimal] = None
    maximum_quantity: Optional[Decimal] = None
    maximum_market_quantity: Optional[Decimal] = None
    tick_size: Optional[Decimal] = None
    minimum_notional: Optional[Decimal] = None
    base_asset: Optional[str] = None
    quote_asset: Optional[str] = None
    settle_asset: Optional[str] = None
    contract_multiplier: Optional[Decimal] = None
    maximum_leverage: Optional[Decimal] = None
    maker_fee: Optional[Decimal] = None
    taker_fee: Optional[Decimal] = None
    last_price: Optional[Decimal] = None
    observed_at: Optional[datetime] = None
    provenance: str = "UNKNOWN"
    missing_reason_codes: Tuple[str, ...] = ()
    asset_class: AssetClass = AssetClass.UNKNOWN
    trading_session: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "symbol", normalize_provider_symbol(self.symbol))
        object.__setattr__(
            self, "exchange_symbol", normalize_provider_symbol(self.exchange_symbol)
        )
        if not isinstance(self.asset_class, AssetClass):
            object.__setattr__(
                self, "asset_class", AssetClass(str(self.asset_class).upper())
            )
        if self.trading_session is not None:
            object.__setattr__(
                self, "trading_session", _optional_text("trading_session", self.trading_session)
            )
        if not isinstance(self.quantity_unit, QuantityUnit):
            object.__setattr__(
                self, "quantity_unit", QuantityUnit(str(self.quantity_unit).upper())
            )
        if self.trading_status is not None:
            object.__setattr__(
                self, "trading_status", _text("trading_status", self.trading_status)
            )
        for name in ("category", "contract_type", "base_asset", "quote_asset", "settle_asset"):
            object.__setattr__(self, name, _optional_text(name, getattr(self, name)))
        if self.account_eligible is not None and type(self.account_eligible) is not bool:
            raise TypeError("account_eligible must be bool or None")
        for name in (
            "quantity_step", "minimum_quantity", "maximum_quantity",
            "maximum_market_quantity", "tick_size", "minimum_notional",
            "contract_multiplier", "maximum_leverage", "maker_fee", "taker_fee",
            "last_price",
        ):
            object.__setattr__(self, name, _optional_decimal(name, getattr(self, name)))
        if self.observed_at is not None:
            object.__setattr__(self, "observed_at", _utc("observed_at", self.observed_at))
        object.__setattr__(self, "provenance", _text("provenance", self.provenance))
        missing = tuple(str(item) for item in (self.missing_reason_codes or ()))
        object.__setattr__(self, "missing_reason_codes", missing)

    @property
    def effective_multiplier(self) -> Optional[Decimal]:
        if self.quantity_unit is QuantityUnit.BASE_ASSET:
            return self.contract_multiplier if self.contract_multiplier is not None else Decimal("1")
        if self.quantity_unit is QuantityUnit.CONTRACT:
            return self.contract_multiplier
        return None

    @property
    def is_tradable(self) -> bool:
        return bool(
            self.trading_status
            and self.trading_status.strip().upper() in _TRADABLE_STATUSES
        )

    @property
    def settlement_currency(self) -> Optional[str]:
        """Alias exposing ``settle_asset`` under the settlement currency name."""

        return self.settle_asset

    @property
    def canonical_instrument_id(self) -> str:
        """Provider-neutral canonical instrument identity for this instrument.

        Deliberately built only from evidence carried on the instrument; the
        provider id is bound at the universe level so the identity stays stable
        across providers that map to the same canonical symbol.
        """

        return self.symbol

    @property
    def has_declared_asset_class(self) -> bool:
        return self.asset_class is not AssetClass.UNKNOWN

    def validation_reason_codes(self) -> Tuple[str, ...]:
        reasons = []
        if not self.is_tradable:
            reasons.append(ProviderInstrumentReason.TRADING_STATUS_UNKNOWN.value)
        if self.quantity_unit is QuantityUnit.UNKNOWN:
            reasons.append(ProviderInstrumentReason.QUANTITY_UNIT_UNKNOWN.value)
        if self.quantity_unit is QuantityUnit.BASE_ASSET and self.contract_multiplier not in (None, Decimal("1")):
            reasons.append(ProviderInstrumentReason.QUANTITY_UNIT_INCONSISTENT.value)
        if self.quantity_unit is QuantityUnit.CONTRACT and not (
            self.contract_multiplier is not None and self.contract_multiplier > 0
        ):
            reasons.append(ProviderInstrumentReason.CONTRACT_MULTIPLIER_MISSING.value)
        if not (self.quantity_step is not None and self.quantity_step > 0):
            reasons.append(ProviderInstrumentReason.QUANTITY_STEP_MISSING.value)
        if not (self.minimum_quantity is not None and self.minimum_quantity > 0):
            reasons.append(ProviderInstrumentReason.MINIMUM_QUANTITY_MISSING.value)
        if not (self.tick_size is not None and self.tick_size > 0):
            reasons.append(ProviderInstrumentReason.TICK_SIZE_MISSING.value)
        if self.maximum_quantity is not None and self.maximum_quantity <= 0:
            reasons.append(ProviderInstrumentReason.MAXIMUM_QUANTITY_INVALID.value)
        if (
            self.minimum_quantity is not None and self.maximum_quantity is not None
            and self.minimum_quantity > self.maximum_quantity
        ):
            reasons.append(ProviderInstrumentReason.QUANTITY_RANGE_INCONSISTENT.value)
        if self.observed_at is None:
            reasons.append(ProviderInstrumentReason.OBSERVED_AT_MISSING.value)
        reasons.extend(self.missing_reason_codes)
        return tuple(dict.fromkeys(reasons))

    def structural_reason_codes(self) -> Tuple[str, ...]:
        """Reasons that block market scanning.  Execution UNKNOWN is excluded."""

        return tuple(
            code for code in self.validation_reason_codes()
            if code not in _EXECUTION_ELIGIBILITY_REASONS
        )

    @property
    def structurally_usable(self) -> bool:
        return not self.structural_reason_codes()

    def to_market_metadata(self) -> FuturesContractMetadata:
        """Project into the existing KuCoin-shaped metadata contract.

        The projection preserves the provider's quantity-unit semantics through
        ``effective_multiplier`` so the reused MM engine never confuses a
        KuCoin contract count with a Hyro base-asset quantity.
        """

        if self.observed_at is None:
            raise RuntimeError("PROVIDER_INSTRUMENT_OBSERVED_AT_MISSING")
        multiplier = self.effective_multiplier
        if multiplier is None:
            raise RuntimeError("PROVIDER_INSTRUMENT_QUANTITY_UNIT_UNKNOWN")
        return FuturesContractMetadata(
            canonical_symbol=self.symbol,
            exchange_symbol=self.exchange_symbol,
            base_currency=self.base_asset,
            quote_currency=self.quote_asset,
            settle_currency=self.settle_asset,
            contract_type=self.contract_type,
            tradable_status="Open" if self.is_tradable else (self.trading_status or "Unknown"),
            contract_multiplier=multiplier,
            quantity_step=self.quantity_step,
            minimum_quantity=self.minimum_quantity,
            minimum_notional=self.minimum_notional,
            tick_size=self.tick_size,
            maker_fee=self.maker_fee,
            taker_fee=self.taker_fee,
            maximum_leverage=self.maximum_leverage,
            margin_metadata={},
            last_price=self.last_price,
            metadata_evaluated_at=self.observed_at,
        )

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "exchangeSymbol": self.exchange_symbol,
            "quantityUnit": self.quantity_unit.value,
            "tradingStatus": self.trading_status,
            "category": self.category,
            "contractType": self.contract_type,
            "accountEligible": self.account_eligible,
            "quantityStep": _encoded(self.quantity_step),
            "minimumQuantity": _encoded(self.minimum_quantity),
            "maximumQuantity": _encoded(self.maximum_quantity),
            "maximumMarketQuantity": _encoded(self.maximum_market_quantity),
            "tickSize": _encoded(self.tick_size),
            "minimumNotional": _encoded(self.minimum_notional),
            "baseAsset": self.base_asset,
            "quoteAsset": self.quote_asset,
            "settleAsset": self.settle_asset,
            "contractMultiplier": _encoded(self.effective_multiplier),
            "maximumLeverage": _encoded(self.maximum_leverage),
            "makerFee": _encoded(self.maker_fee),
            "takerFee": _encoded(self.taker_fee),
            "lastPrice": _encoded(self.last_price),
            "observedAt": _encoded(self.observed_at),
            "provenance": self.provenance,
            "assetClass": self.asset_class.value,
            "tradingSession": self.trading_session,
            "canonicalInstrumentId": self.canonical_instrument_id,
            "missingReasonCodes": list(self.validation_reason_codes()),
        }


@dataclass(frozen=True)
class ProviderUniverseSnapshot:
    """Normalized provider universe bound to one account/stage/revision."""

    provider: str
    execution_venue: str
    account_id: object
    stage: str
    universe_revision: str
    acquired_at: datetime
    evaluated_at: datetime
    freshness: str
    provenance: str
    completeness: UniverseCompleteness
    instruments: Tuple[ProviderInstrument, ...]
    rule_revision: Optional[int] = None
    reason_codes: Tuple[str, ...] = ()
    schema_version: str = PROVIDER_UNIVERSE_SCHEMA_VERSION

    def __post_init__(self) -> None:
        from backend.accounts.models import AccountId

        if self.schema_version != PROVIDER_UNIVERSE_SCHEMA_VERSION:
            raise ValueError("unsupported provider universe schema")
        object.__setattr__(self, "provider", _text("provider", self.provider).upper())
        object.__setattr__(
            self, "execution_venue", _text("execution_venue", self.execution_venue).upper()
        )
        if not isinstance(self.account_id, AccountId):
            raise TypeError("account_id must be AccountId")
        object.__setattr__(self, "stage", _text("stage", self.stage).upper())
        object.__setattr__(self, "universe_revision", _text("universe_revision", self.universe_revision))
        object.__setattr__(self, "acquired_at", _utc("acquired_at", self.acquired_at))
        object.__setattr__(self, "evaluated_at", _utc("evaluated_at", self.evaluated_at))
        if self.evaluated_at < self.acquired_at:
            raise ValueError("evaluated_at must not precede acquired_at")
        freshness = _text("freshness", self.freshness).upper()
        if freshness not in {"FRESH", "STALE", "UNKNOWN"}:
            raise ValueError("freshness must be FRESH/STALE/UNKNOWN")
        object.__setattr__(self, "freshness", freshness)
        object.__setattr__(self, "provenance", _text("provenance", self.provenance))
        if not isinstance(self.completeness, UniverseCompleteness):
            object.__setattr__(
                self, "completeness", UniverseCompleteness(str(self.completeness).upper())
            )
        if self.rule_revision is not None and (
            isinstance(self.rule_revision, bool)
            or not isinstance(self.rule_revision, int)
            or self.rule_revision < 1
        ):
            raise ValueError("rule_revision must be a positive integer or None")
        instruments = tuple(self.instruments)
        if any(not isinstance(item, ProviderInstrument) for item in instruments):
            raise TypeError("instruments must contain ProviderInstrument values")
        symbols = [item.symbol for item in instruments]
        if len(set(symbols)) != len(symbols):
            raise ValueError("instruments must not contain duplicate symbols")
        object.__setattr__(self, "instruments", instruments)
        object.__setattr__(
            self, "reason_codes", tuple(str(item) for item in (self.reason_codes or ()))
        )

    def find(self, symbol: str) -> Optional[ProviderInstrument]:
        canonical = normalize_provider_symbol(symbol)
        return next((item for item in self.instruments if item.symbol == canonical), None)

    @property
    def scope(self) -> UniverseCompleteness:
        """Explicit universe scope; a restricted response is never a full one."""

        return self.completeness

    @property
    def asset_classes(self) -> Tuple[AssetClass, ...]:
        return tuple(sorted({item.asset_class for item in self.instruments}, key=lambda item: item.value))

    @property
    def evaluated_instrument_count(self) -> int:
        return sum(1 for item in self.instruments if item.structurally_usable)

    def summary(self) -> dict:
        """Compact, bounded universe summary for the Market Selection card."""

        counts = {}
        for item in self.instruments:
            counts[item.asset_class.value] = counts.get(item.asset_class.value, 0) + 1
        return {
            "provider": self.provider,
            "universeRevision": self.universe_revision,
            "scope": self.scope.value,
            "completeness": self.completeness.value,
            "freshness": self.freshness,
            "provenance": self.provenance,
            "instrumentCount": len(self.instruments),
            "evaluatedInstrumentCount": self.evaluated_instrument_count,
            "excludedInstrumentCount": len(self.instruments) - self.evaluated_instrument_count,
            "assetClassCounts": counts,
            "assetClasses": [item.value for item in self.asset_classes],
            "acquiredAt": _encoded(self.acquired_at),
            "evaluatedAt": _encoded(self.evaluated_at),
            "reasonCodes": list(self.reason_codes),
        }

    def to_dict(self) -> dict:
        return {
            "schemaVersion": self.schema_version,
            "provider": self.provider,
            "executionVenue": self.execution_venue,
            "accountId": self.account_id.value,
            "stage": self.stage,
            "ruleRevision": self.rule_revision,
            "universeRevision": self.universe_revision,
            "acquiredAt": _encoded(self.acquired_at),
            "evaluatedAt": _encoded(self.evaluated_at),
            "freshness": self.freshness,
            "provenance": self.provenance,
            "completeness": self.completeness.value,
            "scope": self.scope.value,
            "assetClasses": [item.value for item in self.asset_classes],
            "instruments": [item.to_dict() for item in self.instruments],
            "reasonCodes": list(self.reason_codes),
        }


__all__ = [
    "PROVIDER_UNIVERSE_SCHEMA_VERSION",
    "HYRO_PROVIDER",
    "HYRO_EXECUTION_VENUES",
    "KUCOIN_MARKET_DATA_VENUES",
    "UniverseCompleteness",
    "AssetClass",
    "QuantityUnit",
    "ProviderInstrumentReason",
    "ProviderInstrument",
    "ProviderUniverseSnapshot",
    "normalize_provider_symbol",
    "provider_identity",
    "account_stage",
]
