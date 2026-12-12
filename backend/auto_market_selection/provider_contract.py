"""Work FF-03 universal provider registration contract.

This module is the capability boundary that lets Market Selection consume a new
provider **without** changing the ranking, capital, MM, PROP or execution core.

It intentionally reuses existing contracts instead of introducing a parallel
account model:

* provider identity is still derived from ``AccountIdentity`` through
  ``provider_universe.provider_identity``;
* asset classes are the normalized ``provider_universe.AssetClass`` values;
* universe scope is the existing ``UniverseCompleteness`` value.

Two invariants are enforced by construction:

1. A provider registration never grants execution authority.  ``execution_authority``
   is a constant ``False`` and cannot be set from a registration document.
2. An unregistered, incomplete or unsupported provider resolves to a
   non-executable status.  Market Selection must fail closed, never fall back to
   another provider's universe, and never infer instrument availability from a
   symbol name.

No provider credential, token or raw account identifier is accepted or
serialized here.
"""

from dataclasses import dataclass
from enum import Enum
from threading import RLock
from typing import Optional, Tuple

from backend.accounts.models import (
    AccountIdentity,
    AccountType,
    ExecutionVenue,
)

from .provider_universe import (
    AssetClass,
    HYRO_PROVIDER,
    UniverseCompleteness,
    account_stage,
    provider_identity,
)


PROVIDER_CONTRACT_VERSION = "work-ff-03-provider-contract/v1"

# Canonical providers known to this build.  Additional providers register
# through ``ProviderRegistry``; nothing in the core reads these constants except
# the default registry bootstrap.
KUCOIN_FUTURES_PROVIDER = "KUCOIN_FUTURES"


class CapabilityStatus(str, Enum):
    """Tri-state capability declaration.

    ``UNKNOWN`` must never be treated as ``AVAILABLE`` by a consumer.
    """

    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"
    UNKNOWN = "UNKNOWN"


class ProviderResolutionStatus(str, Enum):
    RESOLVED = "RESOLVED"
    UNREGISTERED = "UNREGISTERED"
    ACCOUNT_TYPE_UNSUPPORTED = "ACCOUNT_TYPE_UNSUPPORTED"
    EXECUTION_VENUE_UNSUPPORTED = "EXECUTION_VENUE_UNSUPPORTED"
    REGISTRATION_INVALID = "REGISTRATION_INVALID"


_PROVIDER_RESOLUTION_REASONS = {
    ProviderResolutionStatus.UNREGISTERED: "PROVIDER_NOT_REGISTERED",
    ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED: "PROVIDER_ACCOUNT_TYPE_UNSUPPORTED",
    ProviderResolutionStatus.EXECUTION_VENUE_UNSUPPORTED: "PROVIDER_EXECUTION_VENUE_UNSUPPORTED",
    ProviderResolutionStatus.REGISTRATION_INVALID: "PROVIDER_REGISTRATION_INVALID",
}


def _text(name: str, value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value.strip()


def _upper_tuple(name: str, values: object) -> Tuple[str, ...]:
    items = tuple(_text(name, item).upper() for item in (values or ()))
    if len(set(items)) != len(items):
        raise ValueError(f"{name} must not contain duplicates")
    return items


@dataclass(frozen=True)
class ProviderCapability:
    """One named capability with explicit evidence and a fail-closed status."""

    name: str
    status: CapabilityStatus
    evidence: Optional[str] = None
    reason_code: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "name", _text("name", self.name).upper())
        if not isinstance(self.status, CapabilityStatus):
            object.__setattr__(
                self, "status", CapabilityStatus(str(self.status).upper())
            )
        if self.evidence is not None:
            object.__setattr__(self, "evidence", _text("evidence", self.evidence))
        if self.reason_code is not None:
            object.__setattr__(self, "reason_code", _text("reason_code", self.reason_code))

    @property
    def available(self) -> bool:
        return self.status is CapabilityStatus.AVAILABLE

    def to_dict(self) -> dict:
        return {
            "capability": self.name,
            "status": self.status.value,
            "evidence": self.evidence,
            "reasonCode": self.reason_code,
        }


@dataclass(frozen=True)
class ProviderRegistration:
    """Immutable capability registration for one provider integration.

    ``execution_capability`` describes whether a provider *adapter* exists.  It
    never authorizes order submission: ``execution_authority`` is always
    ``False`` and execution remains owned by Work CC.
    """

    provider_id: str
    display_name: str
    supported_account_types: Tuple[AccountType, ...]
    supported_asset_classes: Tuple[AssetClass, ...]
    execution_venues: Tuple[str, ...]
    market_data_venues: Tuple[str, ...]
    universe_scope: UniverseCompleteness
    observation_capability: CapabilityStatus
    instrument_universe_capability: CapabilityStatus
    instrument_metadata_capability: CapabilityStatus
    capital_authority_capability: CapabilityStatus
    prop_rule_capability: CapabilityStatus
    execution_capability: CapabilityStatus
    provenance: str
    registration_revision: int = 1
    contract_version: str = PROVIDER_CONTRACT_VERSION

    def __post_init__(self) -> None:
        if self.contract_version != PROVIDER_CONTRACT_VERSION:
            raise ValueError("unsupported provider contract version")
        object.__setattr__(self, "provider_id", _text("provider_id", self.provider_id).upper())
        object.__setattr__(self, "display_name", _text("display_name", self.display_name))
        account_types = tuple(self.supported_account_types or ())
        if not account_types or any(not isinstance(item, AccountType) for item in account_types):
            raise TypeError("supported_account_types must contain AccountType values")
        object.__setattr__(self, "supported_account_types", account_types)
        asset_classes = tuple(self.supported_asset_classes or ())
        if not asset_classes or any(not isinstance(item, AssetClass) for item in asset_classes):
            raise TypeError("supported_asset_classes must contain AssetClass values")
        if AssetClass.UNKNOWN in asset_classes:
            raise ValueError("UNKNOWN asset class cannot be registered as supported")
        object.__setattr__(
            self,
            "supported_asset_classes",
            tuple(sorted(set(asset_classes), key=lambda item: item.value)),
        )
        object.__setattr__(self, "execution_venues", _upper_tuple("execution_venues", self.execution_venues))
        object.__setattr__(self, "market_data_venues", _upper_tuple("market_data_venues", self.market_data_venues))
        if not self.execution_venues:
            raise ValueError("execution_venues must not be empty")
        if not self.market_data_venues:
            raise ValueError("market_data_venues must not be empty")
        if not isinstance(self.universe_scope, UniverseCompleteness):
            object.__setattr__(
                self, "universe_scope", UniverseCompleteness(str(self.universe_scope).upper())
            )
        for name in (
            "observation_capability",
            "instrument_universe_capability",
            "instrument_metadata_capability",
            "capital_authority_capability",
            "prop_rule_capability",
            "execution_capability",
        ):
            value = getattr(self, name)
            if not isinstance(value, CapabilityStatus):
                object.__setattr__(self, name, CapabilityStatus(str(value).upper()))
        object.__setattr__(self, "provenance", _text("provenance", self.provenance))
        if isinstance(self.registration_revision, bool) or not isinstance(self.registration_revision, int):
            raise TypeError("registration_revision must be an integer")
        if self.registration_revision < 1:
            raise ValueError("registration_revision must be positive")

    @property
    def execution_authority(self) -> bool:
        """A registration never grants order authority.  Constant by design."""

        return False

    def supports_account_type(self, account_type: AccountType) -> bool:
        return account_type in self.supported_account_types

    def supports_asset_class(self, asset_class: AssetClass) -> bool:
        return asset_class in self.supported_asset_classes

    def supports_execution_venue(self, venue: object) -> bool:
        value = getattr(venue, "value", venue)
        return str(value).strip().upper() in self.execution_venues

    def capability(self, name: str) -> ProviderCapability:
        key = str(name).strip().upper()
        status = {
            "OBSERVATION": self.observation_capability,
            "INSTRUMENT_UNIVERSE": self.instrument_universe_capability,
            "INSTRUMENT_METADATA": self.instrument_metadata_capability,
            "CAPITAL_AUTHORITY": self.capital_authority_capability,
            "PROP_RULE": self.prop_rule_capability,
            "EXECUTION": self.execution_capability,
        }.get(key)
        if status is None:
            raise KeyError(name)
        return ProviderCapability(
            name=key,
            status=status,
            evidence=self.provenance,
            reason_code=(
                None if status is CapabilityStatus.AVAILABLE
                else f"{key}_UNKNOWN" if status is CapabilityStatus.UNKNOWN
                else f"{key}_UNAVAILABLE"
            ),
        )

    def to_dict(self) -> dict:
        return {
            "contractVersion": self.contract_version,
            "providerId": self.provider_id,
            "displayName": self.display_name,
            "supportedAccountTypes": [item.value for item in self.supported_account_types],
            "supportedAssetClasses": [item.value for item in self.supported_asset_classes],
            "executionVenues": list(self.execution_venues),
            "marketDataVenues": list(self.market_data_venues),
            "universeScope": self.universe_scope.value,
            "capabilities": {
                "observation": self.observation_capability.value,
                "instrumentUniverse": self.instrument_universe_capability.value,
                "instrumentMetadata": self.instrument_metadata_capability.value,
                "capitalAuthority": self.capital_authority_capability.value,
                "propRule": self.prop_rule_capability.value,
                "execution": self.execution_capability.value,
            },
            "executionAuthority": False,
            "provenance": self.provenance,
            "registrationRevision": self.registration_revision,
        }


@dataclass(frozen=True)
class ProviderResolution:
    """Result of resolving a registered provider for one account."""

    status: ProviderResolutionStatus
    provider_id: str
    account_id: str
    account_type: str
    stage: str
    registration: Optional[ProviderRegistration] = None
    reason_codes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.status, ProviderResolutionStatus):
            raise TypeError("ProviderResolutionStatus required")
        object.__setattr__(self, "provider_id", str(self.provider_id).strip().upper())
        object.__setattr__(self, "reason_codes", tuple(str(item) for item in (self.reason_codes or ())))

    @property
    def resolved(self) -> bool:
        return self.status is ProviderResolutionStatus.RESOLVED

    @property
    def execution_authority(self) -> bool:
        return False

    @property
    def supported_asset_classes(self) -> Tuple[AssetClass, ...]:
        return self.registration.supported_asset_classes if self.registration else ()

    def to_dict(self) -> dict:
        return {
            "status": self.status.value,
            "providerId": self.provider_id,
            "accountId": self.account_id,
            "accountType": self.account_type,
            "stage": self.stage,
            "reasonCodes": list(self.reason_codes),
            "executionAuthority": False,
            "registration": self.registration.to_dict() if self.registration else None,
        }


class ProviderRegistrationError(ValueError):
    """Raised when a provider registration is missing or ambiguous."""


class ProviderRegistry:
    """Owner of provider capability registrations.

    Registration is explicit.  Duplicate or conflicting registrations are
    rejected instead of being silently overwritten, so a provider can never
    inherit another provider's capabilities.
    """

    def __init__(self, registrations=()) -> None:
        self._lock = RLock()
        self._by_provider = {}
        for registration in registrations:
            self.register(registration)

    def register(self, registration: ProviderRegistration) -> ProviderRegistration:
        if not isinstance(registration, ProviderRegistration):
            raise TypeError("ProviderRegistration required")
        with self._lock:
            existing = self._by_provider.get(registration.provider_id)
            if existing is not None:
                if existing == registration:
                    return existing
                raise ProviderRegistrationError(
                    f"provider {registration.provider_id} already registered"
                )
            self._by_provider[registration.provider_id] = registration
            return registration

    def resolve_registration(self, provider_id: object) -> Optional[ProviderRegistration]:
        key = str(provider_id or "").strip().upper()
        if not key:
            return None
        with self._lock:
            return self._by_provider.get(key)

    def registrations(self) -> Tuple[ProviderRegistration, ...]:
        with self._lock:
            return tuple(self._by_provider[key] for key in sorted(self._by_provider))

    def resolve_for_account(self, account_identity: AccountIdentity) -> ProviderResolution:
        return resolve_provider_registration(account_identity, self)

    def to_dict(self) -> dict:
        return {
            "contractVersion": PROVIDER_CONTRACT_VERSION,
            "providers": [item.to_dict() for item in self.registrations()],
            "executionAuthority": False,
        }


def resolve_provider_registration(
    account_identity: AccountIdentity,
    registry: Optional[ProviderRegistry] = None,
) -> ProviderResolution:
    """Resolve the provider capability document for one immutable account."""

    if not isinstance(account_identity, AccountIdentity):
        raise TypeError("AccountIdentity required")
    registry = registry or default_provider_registry()
    provider_id = provider_identity(account_identity)
    stage = account_stage(account_identity)
    base = dict(
        provider_id=provider_id,
        account_id=account_identity.account_id.value,
        account_type=account_identity.account_type.value,
        stage=stage,
    )
    registration = registry.resolve_registration(provider_id)
    if registration is None:
        return ProviderResolution(
            status=ProviderResolutionStatus.UNREGISTERED,
            reason_codes=(_PROVIDER_RESOLUTION_REASONS[ProviderResolutionStatus.UNREGISTERED],),
            **base,
        )
    if not registration.supports_account_type(account_identity.account_type):
        return ProviderResolution(
            status=ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED,
            registration=registration,
            reason_codes=(
                _PROVIDER_RESOLUTION_REASONS[ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED],
            ),
            **base,
        )
    if not registration.supports_execution_venue(account_identity.execution_venue):
        return ProviderResolution(
            status=ProviderResolutionStatus.EXECUTION_VENUE_UNSUPPORTED,
            registration=registration,
            reason_codes=(
                _PROVIDER_RESOLUTION_REASONS[ProviderResolutionStatus.EXECUTION_VENUE_UNSUPPORTED],
            ),
            **base,
        )
    if (
        account_identity.account_type is AccountType.PROP
        and registration.prop_rule_capability is not CapabilityStatus.AVAILABLE
    ):
        # A PROP account on a provider without PROP rules can never be
        # execution-eligible; represent that as an invalid registration scope.
        return ProviderResolution(
            status=ProviderResolutionStatus.REGISTRATION_INVALID,
            registration=registration,
            reason_codes=("PROVIDER_PROP_RULE_CAPABILITY_UNAVAILABLE",),
            **base,
        )
    return ProviderResolution(
        status=ProviderResolutionStatus.RESOLVED,
        registration=registration,
        **base,
    )


def provider_capability_matrix(
    registry: Optional[ProviderRegistry] = None,
) -> dict:
    """Read-only capability matrix used by the UI diagnostics panel."""

    registry = registry or default_provider_registry()
    return registry.to_dict()


def _kucoin_futures_registration() -> ProviderRegistration:
    return ProviderRegistration(
        provider_id=KUCOIN_FUTURES_PROVIDER,
        display_name="KuCoin Futures",
        supported_account_types=(AccountType.NORMAL,),
        supported_asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        execution_venues=(ExecutionVenue.KUCOIN_FUTURES.value,),
        market_data_venues=("KUCOIN_FUTURES_PUBLIC",),
        universe_scope=UniverseCompleteness.FULL,
        observation_capability=CapabilityStatus.AVAILABLE,
        instrument_universe_capability=CapabilityStatus.AVAILABLE,
        instrument_metadata_capability=CapabilityStatus.AVAILABLE,
        capital_authority_capability=CapabilityStatus.AVAILABLE,
        prop_rule_capability=CapabilityStatus.UNAVAILABLE,
        execution_capability=CapabilityStatus.AVAILABLE,
        provenance="PROVIDER_REGISTRY_BUILTIN",
    )


def _hyrotrader_registration() -> ProviderRegistration:
    # Execution capability is declared UNKNOWN: the Hyro adapter exists behind a
    # separate workstream gate and FF-03 must not claim it is executable.
    return ProviderRegistration(
        provider_id=HYRO_PROVIDER,
        display_name="HyroTrader",
        supported_account_types=(AccountType.PROP,),
        supported_asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        execution_venues=(ExecutionVenue.BYBIT_DEMO.value, ExecutionVenue.HYRO_MCP.value),
        market_data_venues=("HYRO_NATIVE_OBSERVATION",),
        universe_scope=UniverseCompleteness.RESTRICTED,
        observation_capability=CapabilityStatus.UNKNOWN,
        instrument_universe_capability=CapabilityStatus.UNKNOWN,
        instrument_metadata_capability=CapabilityStatus.UNKNOWN,
        capital_authority_capability=CapabilityStatus.UNKNOWN,
        prop_rule_capability=CapabilityStatus.AVAILABLE,
        execution_capability=CapabilityStatus.UNKNOWN,
        provenance="PROVIDER_REGISTRY_BUILTIN",
    )


_DEFAULT_REGISTRY: Optional[ProviderRegistry] = None
_DEFAULT_LOCK = RLock()


def default_provider_registry() -> ProviderRegistry:
    """Process-wide default registry (idempotent, read-mostly)."""

    global _DEFAULT_REGISTRY
    with _DEFAULT_LOCK:
        if _DEFAULT_REGISTRY is None:
            _DEFAULT_REGISTRY = ProviderRegistry(
                (_kucoin_futures_registration(), _hyrotrader_registration())
            )
        return _DEFAULT_REGISTRY


__all__ = [
    "PROVIDER_CONTRACT_VERSION",
    "KUCOIN_FUTURES_PROVIDER",
    "CapabilityStatus",
    "ProviderResolutionStatus",
    "ProviderCapability",
    "ProviderRegistration",
    "ProviderResolution",
    "ProviderRegistrationError",
    "ProviderRegistry",
    "resolve_provider_registration",
    "provider_capability_matrix",
    "default_provider_registry",
]
