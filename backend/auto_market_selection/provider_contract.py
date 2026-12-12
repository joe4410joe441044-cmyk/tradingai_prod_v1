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
import hashlib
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
    # Work FF-03-R1: no account context at all could be established.  This is a
    # genuine fail-closed state, not a placeholder for "we did not look".
    ACCOUNT_CONTEXT_UNAVAILABLE = "ACCOUNT_CONTEXT_UNAVAILABLE"
    # An account context exists but its identity/authority is not verified.  It
    # resolves to a provider, yet no selection eligibility may be claimed from it.
    ACCOUNT_IDENTITY_UNVERIFIED = "ACCOUNT_IDENTITY_UNVERIFIED"


_PROVIDER_RESOLUTION_REASONS = {
    ProviderResolutionStatus.UNREGISTERED: "PROVIDER_NOT_REGISTERED",
    ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED: "PROVIDER_ACCOUNT_TYPE_UNSUPPORTED",
    ProviderResolutionStatus.EXECUTION_VENUE_UNSUPPORTED: "PROVIDER_EXECUTION_VENUE_UNSUPPORTED",
    ProviderResolutionStatus.REGISTRATION_INVALID: "PROVIDER_REGISTRATION_INVALID",
    ProviderResolutionStatus.ACCOUNT_CONTEXT_UNAVAILABLE: "ACCOUNT_CONTEXT_UNAVAILABLE",
    ProviderResolutionStatus.ACCOUNT_IDENTITY_UNVERIFIED: "ACCOUNT_IDENTITY_UNVERIFIED",
}


# Where a selection-scope account context came from.  Only ``REGISTRY`` is an
# immutable registered ``acc_<32 hex>`` identity.  ``PAPER_RUNTIME_CONTEXT`` is
# the canonical internal PAPER account the runtime is actually operating: it is
# authoritative through the Money Management capital contract and must not be
# reported as an unresolved identity, nor may a registry-shaped id be invented
# for it.
IDENTITY_SOURCE_REGISTRY = "REGISTRY"
IDENTITY_SOURCE_PAPER_RUNTIME = "PAPER_RUNTIME_CONTEXT"
IDENTITY_SOURCE_RUNTIME_ACCOUNT = "RUNTIME_ACCOUNT_CONTEXT"
IDENTITY_SOURCE_UNAVAILABLE = "UNAVAILABLE"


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
    # Work FF-03-R1: an *additional* public market observation venue whose data
    # may be reused for this provider's instruments once per-instrument
    # compatibility verification succeeds.  Declaring it is not proof that any
    # instrument is compatible: the common pipeline still fails closed with
    # ``MARKET_DATA_UNAVAILABLE`` until compatibility is verified.
    compatible_market_data_venues: Tuple[str, ...] = ()
    instrument_compatibility_verification_required: bool = True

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
        object.__setattr__(
            self,
            "compatible_market_data_venues",
            _upper_tuple("compatible_market_data_venues", self.compatible_market_data_venues),
        )
        overlap = set(self.compatible_market_data_venues).intersection(self.market_data_venues)
        if overlap:
            raise ValueError(
                "compatible_market_data_venues must not repeat native market_data_venues"
            )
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
            "compatibleMarketDataVenues": list(self.compatible_market_data_venues),
            "instrumentCompatibilityVerificationRequired": bool(
                self.instrument_compatibility_verification_required
            ),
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


@dataclass(frozen=True)
class SelectionAccountContext:
    """Account context a selection evaluation is scoped to.

    Work FF-03-R1: the selection pipeline needs an *account context* (type,
    execution mode, venue, provider), not necessarily an immutable registry
    identity.  A NORMAL PAPER account is authoritative through the Money
    Management capital contract even when no registry record exists, and
    demanding a registry identity for it produced a false
    ``ACCOUNT_IDENTITY_UNAVAILABLE`` blocker on every NORMAL evaluation.

    ``context_key`` is a deterministic fingerprint used to prove that every
    presented evidence block belongs to the same account scope.  It is never an
    account id and must never be rendered as one.
    """

    account_type: AccountType
    execution_mode: str
    execution_venue: str
    provider_id: str
    stage: str
    identity_source: str
    identity_verified: bool
    context_key: str
    account_id: Optional[str] = None
    prop_program: Optional[str] = None
    prop_phase: Optional[str] = None
    reason_codes: Tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.account_type, AccountType):
            raise TypeError("account_type must be AccountType")
        for name in ("execution_mode", "execution_venue", "provider_id", "stage"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
            object.__setattr__(self, name, value.strip().upper())
        if self.identity_source not in (
            IDENTITY_SOURCE_REGISTRY,
            IDENTITY_SOURCE_PAPER_RUNTIME,
            IDENTITY_SOURCE_RUNTIME_ACCOUNT,
            IDENTITY_SOURCE_UNAVAILABLE,
        ):
            raise ValueError("unknown identity_source")
        if not isinstance(self.identity_verified, bool):
            raise TypeError("identity_verified must be a bool")
        object.__setattr__(self, "reason_codes", tuple(str(item) for item in (self.reason_codes or ())))

    @property
    def resolved(self) -> bool:
        return self.identity_source != IDENTITY_SOURCE_UNAVAILABLE

    def to_dict(self) -> dict:
        return {
            "accountType": self.account_type.value,
            "executionMode": self.execution_mode,
            "executionVenue": self.execution_venue,
            "providerId": self.provider_id,
            "stage": self.stage,
            "identitySource": self.identity_source,
            "identityVerified": self.identity_verified,
            "accountContextKey": self.context_key,
            "accountId": self.account_id,
            "propProgram": self.prop_program,
            "propPhase": self.prop_phase,
            "reasonCodes": list(self.reason_codes),
            "orderAuthority": False,
            "executionAuthority": "DISABLED",
        }


def account_context_key(
    account_type: AccountType,
    execution_mode: str,
    execution_venue: str,
    provider_id: str,
    account_id: Optional[str] = None,
) -> str:
    """Stable fingerprint for one selection scope (never an account id)."""

    material = "|".join(
        (
            account_type.value,
            str(execution_mode).strip().upper(),
            str(execution_venue).strip().upper(),
            str(provider_id).strip().upper(),
            str(account_id or "-").strip(),
        )
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def build_paper_account_context(
    *,
    provider_id: str = KUCOIN_FUTURES_PROVIDER,
    execution_venue: str = ExecutionVenue.INTERNAL_PAPER.value,
    prop_program: Optional[str] = None,
    prop_phase: Optional[str] = None,
    account_type: AccountType = AccountType.NORMAL,
    capital_source: Optional[str] = None,
) -> SelectionAccountContext:
    """Canonical account context of the internal PAPER account.

    The internal PAPER account is a real account: its equity, available capital
    and risk budget come from the Money Management capital contract with
    ``PAPER_ACCOUNT`` authority.  No registry record is required to evaluate it
    and no ``acc_`` identifier is invented for it.

    ``capital_source`` is the observed authority from that contract.  The
    identity is only *verified* when the evidence actually names
    ``PAPER_ACCOUNT``; a caller that cannot supply it gets an unverified context
    with an explicit reason instead of a constant ``true``.
    """

    execution_venue = str(execution_venue).strip().upper()
    verified = str(capital_source or "").strip().upper() == "PAPER_ACCOUNT"
    return SelectionAccountContext(
        account_type=account_type,
        execution_mode="PAPER",
        execution_venue=execution_venue,
        provider_id=provider_id,
        stage=(prop_phase or "NORMAL"),
        identity_source=IDENTITY_SOURCE_PAPER_RUNTIME,
        identity_verified=verified,
        reason_codes=() if verified else ("PAPER_CAPITAL_AUTHORITY_UNVERIFIED",),
        context_key=account_context_key(
            account_type, "PAPER", execution_venue, provider_id
        ),
        prop_program=prop_program,
        prop_phase=prop_phase,
    )


def build_runtime_account_context(
    *,
    account_type: AccountType = AccountType.NORMAL,
    execution_mode: str = "LIVE",
    execution_venue: str = ExecutionVenue.KUCOIN_FUTURES.value,
    provider_id: str = KUCOIN_FUTURES_PROVIDER,
    prop_program: Optional[str] = None,
    prop_phase: Optional[str] = None,
    account_authority_observed: Optional[bool] = None,
) -> SelectionAccountContext:
    """Account context derived from the observed runtime account authority.

    Used for a NORMAL runtime that is not the internal PAPER account: the
    runtime is configured against one venue and the account authority is
    observed, but no immutable registry identity is bound to it.  The context is
    therefore verified as a *runtime* scope, and is labelled as such so the UI
    never claims a registered account identity.

    ``account_authority_observed`` is the read result of that authority.  Only a
    positive observation verifies the scope; ``None`` stays unverified with an
    explicit reason instead of a constant ``true``.
    """

    execution_venue = str(execution_venue).strip().upper()
    mode = str(execution_mode).strip().upper()
    verified = account_authority_observed is True
    return SelectionAccountContext(
        account_type=account_type,
        execution_mode=mode,
        execution_venue=execution_venue,
        provider_id=provider_id,
        stage=(prop_phase or "NORMAL"),
        identity_source=IDENTITY_SOURCE_RUNTIME_ACCOUNT,
        identity_verified=verified,
        reason_codes=() if verified else ("RUNTIME_ACCOUNT_AUTHORITY_UNVERIFIED",),
        context_key=account_context_key(
            account_type, mode, execution_venue, provider_id
        ),
        prop_program=prop_program,
        prop_phase=prop_phase,
    )


def account_context_from_identity(identity: AccountIdentity) -> SelectionAccountContext:
    """Selection context of one immutable registered account identity."""

    if not isinstance(identity, AccountIdentity):
        raise TypeError("AccountIdentity required")
    provider_id = provider_identity(identity)
    return SelectionAccountContext(
        account_type=identity.account_type,
        execution_mode=identity.execution_mode.value,
        execution_venue=identity.execution_venue.value,
        provider_id=provider_id,
        stage=account_stage(identity),
        identity_source=IDENTITY_SOURCE_REGISTRY,
        identity_verified=True,
        context_key=account_context_key(
            identity.account_type,
            identity.execution_mode.value,
            identity.execution_venue.value,
            provider_id,
            identity.account_id.value,
        ),
        account_id=identity.account_id.value,
        prop_program=(
            identity.prop_program.value if identity.prop_program is not None else None
        ),
        prop_phase=(
            identity.prop_phase.value if identity.prop_phase is not None else None
        ),
    )


def resolve_selection_account_context(
    context: Optional[SelectionAccountContext],
    registry: Optional[ProviderRegistry] = None,
) -> ProviderResolution:
    """Resolve the provider capability document for one selection account scope.

    This is the provider-independent entry point: it never inspects a venue name
    to decide behaviour, it only consults the capability registry.
    """

    registry = registry or default_provider_registry()
    if context is None or not context.resolved:
        return ProviderResolution(
            status=ProviderResolutionStatus.ACCOUNT_CONTEXT_UNAVAILABLE,
            provider_id=KUCOIN_FUTURES_PROVIDER,
            account_id="",
            account_type="",
            stage="",
            reason_codes=(_PROVIDER_RESOLUTION_REASONS[
                ProviderResolutionStatus.ACCOUNT_CONTEXT_UNAVAILABLE
            ],),
        )
    base = dict(
        provider_id=context.provider_id,
        account_id=context.account_id or "",
        account_type=context.account_type.value,
        stage=context.stage,
    )
    registration = registry.resolve_registration(context.provider_id)
    if registration is None:
        return ProviderResolution(
            status=ProviderResolutionStatus.UNREGISTERED,
            reason_codes=(_PROVIDER_RESOLUTION_REASONS[ProviderResolutionStatus.UNREGISTERED],),
            **base,
        )
    if not registration.supports_account_type(context.account_type):
        return ProviderResolution(
            status=ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED,
            registration=registration,
            reason_codes=(
                _PROVIDER_RESOLUTION_REASONS[ProviderResolutionStatus.ACCOUNT_TYPE_UNSUPPORTED],
            ),
            **base,
        )
    if not registration.supports_execution_venue(context.execution_venue):
        return ProviderResolution(
            status=ProviderResolutionStatus.EXECUTION_VENUE_UNSUPPORTED,
            registration=registration,
            reason_codes=(
                _PROVIDER_RESOLUTION_REASONS[
                    ProviderResolutionStatus.EXECUTION_VENUE_UNSUPPORTED
                ],
            ),
            **base,
        )
    if (
        context.account_type is AccountType.PROP
        and registration.prop_rule_capability is not CapabilityStatus.AVAILABLE
    ):
        return ProviderResolution(
            status=ProviderResolutionStatus.REGISTRATION_INVALID,
            registration=registration,
            reason_codes=("PROVIDER_PROP_RULE_CAPABILITY_UNAVAILABLE",),
            **base,
        )
    if not context.identity_verified:
        # An unverified account context may still name its provider, but it may
        # never claim resolved selection eligibility.  The context's own evidence
        # code is kept so the UI can explain the blocker.
        return ProviderResolution(
            status=ProviderResolutionStatus.ACCOUNT_IDENTITY_UNVERIFIED,
            registration=registration,
            reason_codes=tuple(context.reason_codes or ()) + (
                _PROVIDER_RESOLUTION_REASONS[
                    ProviderResolutionStatus.ACCOUNT_IDENTITY_UNVERIFIED
                ],
            ),
            **base,
        )
    return ProviderResolution(
        status=ProviderResolutionStatus.RESOLVED,
        registration=registration,
        reason_codes=tuple(context.reason_codes or ()),
        **base,
    )


def _kucoin_futures_registration() -> ProviderRegistration:
    return ProviderRegistration(
        provider_id=KUCOIN_FUTURES_PROVIDER,
        display_name="KuCoin Futures",
        supported_account_types=(AccountType.NORMAL,),
        supported_asset_classes=(AssetClass.CRYPTOCURRENCY_FUTURES,),
        # ``INTERNAL_PAPER`` is the runtime venue of the internal PAPER account
        # that trades these instruments.  It is a real execution mode of this
        # provider, so a PAPER NORMAL account resolves instead of being reported
        # as an unsupported venue.
        execution_venues=(
            ExecutionVenue.KUCOIN_FUTURES.value,
            ExecutionVenue.INTERNAL_PAPER.value,
        ),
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
    #
    # ``compatible_market_data_venues`` records the shared-observation design:
    # the KuCoin public pipeline *may* supply market observations for Hyro
    # instruments once per-instrument compatibility is verified.  Hyro's own
    # observation capability stays UNKNOWN because the official universe is
    # unverified in this deployment, so every PROP candidate still fails closed
    # with ``MARKET_DATA_UNAVAILABLE`` rather than borrowing KuCoin data as
    # proof of tradability.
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
        compatible_market_data_venues=("KUCOIN_FUTURES_PUBLIC",),
        instrument_compatibility_verification_required=True,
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
    "IDENTITY_SOURCE_REGISTRY",
    "IDENTITY_SOURCE_PAPER_RUNTIME",
    "IDENTITY_SOURCE_RUNTIME_ACCOUNT",
    "IDENTITY_SOURCE_UNAVAILABLE",
    "SelectionAccountContext",
    "account_context_key",
    "build_paper_account_context",
    "build_runtime_account_context",
    "account_context_from_identity",
    "resolve_selection_account_context",
]
