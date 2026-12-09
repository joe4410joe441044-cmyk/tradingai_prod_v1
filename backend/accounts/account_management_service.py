"""Account-management service over the durable registry (no external I/O).

This is the canonical wiring between the durable ``DurableAccountRegistry`` and
the HTTP boundary.  It reuses the existing immutable identity, registration,
lifecycle and external-binding contracts and adds nothing that duplicates an
existing authority.

Safety invariants maintained here:

* Registration never grants execution authority.
* Credential material is never accepted from a caller: the credential reference
  is server-resolved only and therefore absent from every request parser here.
* An external binding can only be created as ``UNVERIFIED`` at registration;
  ``VERIFIED`` requires a successful provider verifier and never succeeds from
  registration input alone.
* Discovery and account refresh never call an external provider; they fail
  closed with a stable safe code.
"""

from __future__ import annotations

from dataclasses import dataclass, fields
from datetime import datetime, timezone
from enum import Enum
import re
from typing import Any, Mapping, Optional, Protocol

from .account_observation import (
    AccountObservationIndex,
    AccountObservationRecord,
    AccountObservationRefresher,
    ObservationFreshness,
    UnavailableAccountObservationIndex,
    freshness_for,
)
from .account_universe import (
    AccountUniverseAuthority,
    AccountUniverseResult,
    FailClosedAccountUniverseAuthority,
)
from .account_context import build_integrated_account_context
from .models import (
    AccountId,
    AccountLifecycleState,
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from .registry_contract import (
    AccountRegistrationDraft,
    AccountRegistrationResult,
    RegistryFailureCode,
    RegistryListStatus,
    RegistryRegistrationStatus,
)
from .registry_models import (
    AccountRegistryRecord,
    CredentialBundleReference,
    ExternalAccountBinding,
    ExternalBindingEnvironment,
    ExternalBindingStatus,
    RegistrationSource,
)
from .registry_store import (
    DurableAccountRegistry,
    RegistryMutationStatus,
)

_REGISTRATION_REQUEST_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_OPAQUE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
# Credential-shaped material is never accepted through a request.
_FORBIDDEN = re.compile(r"token|secret|credential|authorization|password|passphrase|api[_-]?key|bearer", re.IGNORECASE)

# Claimed catalog context carried by a PAID CHALLENGE registration.  It is
# operator-supplied and NEVER treated as verified identity.
_CLAIMED_CONTEXT_KEYS = ("challenge_program", "contract_version", "account_size", "phase_id")
_PAID_PHASES = frozenset({PropPhase.CHALLENGE, PropPhase.VERIFICATION, PropPhase.FUNDED})


class AccountManagementError(RuntimeError):
    """A redacted, stable service failure.  Raw input text is never retained."""

    def __init__(self, safe_code: str, status_code: int = 400) -> None:
        self.safe_code = safe_code
        self.status_code = status_code
        super().__init__(safe_code)


def _parse_enum(enum_type, name: str, value: object):
    if isinstance(value, enum_type):
        return value
    if not isinstance(value, str):
        raise AccountManagementError("INVALID_DOCUMENT")
    try:
        return enum_type(value)
    except (TypeError, ValueError):
        raise AccountManagementError("INVALID_DOCUMENT") from None


def _opaque(name: str, value: object, *, maximum: int = 128) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum or not _OPAQUE.fullmatch(value):
        raise AccountManagementError("INVALID_DOCUMENT")
    return value


def _parse_external_binding(data: object, venue: ExecutionVenue) -> ExternalAccountBinding:
    """Accept only an UNVERIFIED binding at registration; verify happens later."""
    if not isinstance(data, Mapping):
        raise AccountManagementError("INVALID_DOCUMENT")
    if set(data) != {"venue", "environment", "status", "binding_key"}:
        raise AccountManagementError("INVALID_DOCUMENT")
    binding_venue = _parse_enum(ExecutionVenue, "binding venue", data["venue"])
    if binding_venue is not venue:
        raise AccountManagementError("SCOPE_MISMATCH")
    environment = _parse_enum(ExternalBindingEnvironment, "binding environment", data["environment"])
    status = _parse_enum(ExternalBindingStatus, "binding status", data["status"])
    if status is not ExternalBindingStatus.UNVERIFIED:
        raise AccountManagementError("EXTERNAL_BINDING_UNVERIFIED_REQUIRED")
    binding_key = _opaque("binding_key", data["binding_key"])
    if _FORBIDDEN.search(binding_key):
        raise AccountManagementError("INVALID_DOCUMENT")
    return ExternalAccountBinding(binding_venue, environment, ExternalBindingStatus.UNVERIFIED, binding_key)


def _parse_claimed_context(data: Mapping[str, Any], phase: PropPhase) -> dict[str, Any]:
    present = {key: data.get(key) for key in _CLAIMED_CONTEXT_KEYS if key in data}
    if not present:
        return {}
    if phase is PropPhase.FREE_TRIAL:
        raise AccountManagementError("FREE_TRIAL_MUST_NOT_CARRY_PURCHASED_CONTEXT")
    context: dict[str, Any] = {}
    for key in ("challenge_program", "contract_version", "phase_id"):
        if key in present and present[key] is not None:
            value = _opaque(key, present[key])
            if _FORBIDDEN.search(value):
                raise AccountManagementError("INVALID_DOCUMENT")
            context[key] = value
    if "account_size" in present and present["account_size"] is not None:
        size = present["account_size"]
        if isinstance(size, bool) or not isinstance(size, (int, float)):
            raise AccountManagementError("INVALID_DOCUMENT")
        numeric = float(size)
        if numeric != numeric or numeric in (float("inf"), float("-inf")) or numeric <= 0:
            raise AccountManagementError("INVALID_DOCUMENT")
        context["account_size"] = size
    return context


class AccountRegistrationRequest:
    """Parsed, validated registration input (registry draft + claimed context)."""

    def __init__(self, draft: AccountRegistrationDraft, operation_id: str, claimed_context: dict[str, Any]) -> None:
        self.draft = draft
        self.operation_id = operation_id
        self.claimed_context = claimed_context


_ALLOWED_REGISTRATION_KEYS = frozenset(
    {
        "registration_request_id", "account_type", "execution_mode", "execution_venue",
        "prop_program", "prop_phase", "display_label", "registration_source",
        "external_binding", "predecessor_account_id",
        *_CLAIMED_CONTEXT_KEYS,
    }
)


def parse_registration_request(data: object) -> AccountRegistrationRequest:
    """Strictly parse the FF02 registration payload into a registry draft.

    ``credential_reference`` is deliberately absent from the allowed keys: the
    credential reference is resolved server-side and never accepted from a
    caller.  Unknown keys and purchased-contract context on a free trial are
    rejected.
    """
    if not isinstance(data, Mapping):
        raise AccountManagementError("INVALID_DOCUMENT")
    unknown = set(data) - _ALLOWED_REGISTRATION_KEYS
    if unknown:
        raise AccountManagementError("INVALID_DOCUMENT")

    registration_request_id = _opaque("registration_request_id", data.get("registration_request_id"))
    account_type = _parse_enum(AccountType, "account_type", data.get("account_type"))
    execution_mode = _parse_enum(ExecutionMode, "execution_mode", data.get("execution_mode"))
    execution_venue = _parse_enum(ExecutionVenue, "execution_venue", data.get("execution_venue"))

    prop_program = None
    if data.get("prop_program") is not None:
        prop_program = _parse_enum(PropProgram, "prop_program", data["prop_program"])
    prop_phase = None
    if data.get("prop_phase") is not None:
        prop_phase = _parse_enum(PropPhase, "prop_phase", data["prop_phase"])

    display_label = data.get("display_label", "Unnamed account")
    if not isinstance(display_label, str) or not display_label.strip() or len(display_label.strip()) > 100:
        raise AccountManagementError("INVALID_DOCUMENT")
    if any(ord(char) < 32 for char in display_label.strip()):
        raise AccountManagementError("INVALID_DOCUMENT")

    registration_source = RegistrationSource.EXPLICIT_OPERATOR
    if data.get("registration_source") is not None:
        registration_source = _parse_enum(RegistrationSource, "registration_source", data["registration_source"])

    external_binding = None
    if data.get("external_binding") is not None:
        external_binding = _parse_external_binding(data["external_binding"], execution_venue)

    claimed_context = _parse_claimed_context(data, prop_phase) if prop_phase is not None else {}
    if prop_phase is not None and claimed_context and prop_phase is not PropPhase.FREE_TRIAL and prop_phase not in _PAID_PHASES:
        raise AccountManagementError("INVALID_DOCUMENT")

    draft = AccountRegistrationDraft(
        registration_request_id=registration_request_id,
        account_type=account_type,
        execution_mode=execution_mode,
        execution_venue=execution_venue,
        prop_program=prop_program,
        prop_phase=prop_phase,
        display_label=display_label.strip(),
        registration_source=registration_source,
        external_binding=external_binding,
        credential_reference=None,
        predecessor_account_id=None,
    )
    return AccountRegistrationRequest(draft, registration_request_id, claimed_context)


class VerificationResolution(str, Enum):
    VERIFIED = "VERIFIED"
    NOT_VERIFIED = "NOT_VERIFIED"
    UNAVAILABLE = "UNAVAILABLE"


@dataclass(frozen=True)
class ProviderVerificationEvidence:
    verified_fingerprint: str
    verification_source: str
    verified_at: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.verified_fingerprint, str) or not self.verified_fingerprint:
            raise TypeError("verified_fingerprint must be a non-empty string")
        if not isinstance(self.verification_source, str) or not self.verification_source:
            raise TypeError("verification_source must be a non-empty string")
        if not isinstance(self.verified_at, datetime) or self.verified_at.tzinfo is None:
            raise TypeError("verified_at must be timezone-aware")
        object.__setattr__(self, "verified_at", self.verified_at.astimezone(timezone.utc))


@dataclass(frozen=True)
class VerificationOutcome:
    resolution: VerificationResolution
    evidence: ProviderVerificationEvidence | None = None

    def __post_init__(self) -> None:
        try:
            resolution = VerificationResolution(self.resolution)
        except (TypeError, ValueError):
            raise ValueError("unknown verification resolution") from None
        object.__setattr__(self, "resolution", resolution)
        if self.evidence is not None and not isinstance(self.evidence, ProviderVerificationEvidence):
            raise TypeError("evidence must be ProviderVerificationEvidence or None")
        if resolution is VerificationResolution.VERIFIED and self.evidence is None:
            raise ValueError("VERIFIED resolution requires evidence")
        if resolution is not VerificationResolution.VERIFIED and self.evidence is not None:
            raise ValueError("non-VERIFIED resolution must not carry evidence")


class AccountVerifier(Protocol):
    def verify(
        self,
        account_id: AccountId,
        binding_key: str,
        *,
        expected_program: PropProgram | None = None,
        expected_phase: PropPhase | None = None,
    ) -> VerificationOutcome: ...


class UnavailableAccountVerifier:
    """Fail-closed default: provider verification is never available offline."""

    def verify(
        self,
        account_id: AccountId,
        binding_key: str,
        *,
        expected_program: PropProgram | None = None,
        expected_phase: PropPhase | None = None,
    ) -> VerificationOutcome:
        return VerificationOutcome(VerificationResolution.UNAVAILABLE)


_LIFECYCLE_ACTIONS = {
    "DISABLE": (AccountLifecycleState.DISABLED, "disable"),
    "ENABLE": (AccountLifecycleState.REGISTERED, "enable"),
    "RETIRE": (AccountLifecycleState.RETIRED, "retire"),
    # ``ARCHIVE`` is an accepted verb for the same terminal transition as
    # ``RETIRE``: it reuses the existing authority and state (no second
    # terminal state is created).  Revival from the terminal state is
    # rejected identically.
    "ARCHIVE": (AccountLifecycleState.RETIRED, "retire"),
}


@dataclass(frozen=True)
class _RecordView:
    record: AccountRegistryRecord
    registry_revision: int


class AccountManagementService:
    """Reusable service boundary; contains no FastAPI or runtime authority."""

    def __init__(
        self,
        registry: DurableAccountRegistry,
        *,
        observation_index: AccountObservationIndex | None = None,
        universe_authority: AccountUniverseAuthority | None = None,
        verifier: AccountVerifier | None = None,
        observation_refresher: "AccountObservationRefresher | None" = None,
    ) -> None:
        if not isinstance(registry, DurableAccountRegistry):
            raise TypeError("registry must be DurableAccountRegistry")
        self.registry = registry
        self.observation_index = observation_index or UnavailableAccountObservationIndex()
        self.universe_authority = universe_authority or FailClosedAccountUniverseAuthority()
        self.verifier = verifier or UnavailableAccountVerifier()
        self.observation_refresher = observation_refresher

    # ---------------------------------------------------------------- listing
    def list_accounts(self) -> dict[str, Any]:
        result = self.registry.list()
        if result.status is RegistryListStatus.NOT_INITIALIZED:
            return {
                "accounts": [],
                "registry_revision": 0,
                "status": "NOT_INITIALIZED",
            }
        if result.status is not RegistryListStatus.AVAILABLE:
            raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)
        accounts = [self._project(record) for record in result.records]
        return {
            "accounts": accounts,
            "registry_revision": result.registry_revision,
            "status": "AVAILABLE",
        }

    # ---------------------------------------------------------------- detail
    def detail(self, account_id_text: str) -> dict[str, Any]:
        """Single-account projection; identical shape to a list item, unfiltered."""
        account_id = self._account_id(account_id_text)
        view = self._find_record(account_id)
        return {"ok": True, **self._project(view.record)}

    # ------------------------------------------------------------ registration
    def register(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        request = parse_registration_request(payload)
        self._ensure_initialized()
        current = self.registry.list()
        if current.status is not RegistryListStatus.AVAILABLE:
            raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)
        if request.draft.external_binding is not None:
            duplicate = next(
                (
                    record
                    for record in current.records
                    if record.external_binding
                    and record.external_binding.venue is request.draft.external_binding.venue
                    and record.external_binding.binding_key == request.draft.external_binding.binding_key
                    and record.registration_request_id != request.draft.registration_request_id
                ),
                None,
            )
            if duplicate is not None:
                raise AccountManagementError("DUPLICATE_ACCOUNT", 409)
        result = self.registry.register(
            request.draft,
            expected_registry_revision=current.registry_revision,
            operation_id=request.operation_id,
        )
        return self._project_registration(result, request.claimed_context)

    # ------------------------------------------------------------ verification
    def verify(self, account_id_text: str) -> dict[str, Any]:
        account_id = self._account_id(account_id_text)
        view = self._find_record(account_id)
        record = view.record
        if record.external_binding is None:
            return {"ok": False, "code": "EXTERNAL_BINDING_MISSING", "account_id": account_id.value, "verified": False}
        outcome = self.verifier.verify(
            account_id,
            record.external_binding.binding_key,
            expected_program=record.identity.prop_program,
            expected_phase=record.identity.prop_phase,
        )
        if outcome.resolution is VerificationResolution.UNAVAILABLE:
            raise AccountManagementError("ACCOUNT_VERIFICATION_UNAVAILABLE", 503)
        if outcome.resolution is VerificationResolution.NOT_VERIFIED:
            return {"ok": False, "code": "EXTERNAL_BINDING_UNVERIFIED", "account_id": account_id.value, "verified": False}
        evidence = outcome.evidence
        binding = ExternalAccountBinding(
            record.external_binding.venue,
            record.external_binding.environment,
            ExternalBindingStatus.VERIFIED,
            record.external_binding.binding_key,
            verified_fingerprint=evidence.verified_fingerprint,
            verified_at=evidence.verified_at,
            verification_source=evidence.verification_source,
        )
        operation_id = f"op-verify-{account_id.value}"
        mutation = self.registry.update_external_binding(
            account_id,
            binding,
            expected_registry_revision=view.registry_revision,
            expected_record_revision=record.record_revision,
            operation_id=operation_id,
        )
        self._raise_on_mutation_failure(mutation)
        return {"ok": True, "status": "VERIFIED", "account_id": account_id.value, "verified": True}

    # --------------------------------------------------------------- refresh
    def refresh(self, account_id_text: str) -> dict[str, Any]:
        account_id = self._account_id(account_id_text)
        self._find_record(account_id)
        if self.observation_refresher is not None:
            freshness, record = self.observation_refresher.refresh(account_id)
        else:
            observation = self.observation_index.latest(account_id)
            freshness, record = freshness_for(account_id, observation)
        return {
            "ok": True,
            "account_id": account_id.value,
            "freshness": freshness.value,
            "observation": self._project_observation(record, freshness),
        }

    # ------------------------------------------------- credential rotation
    def rotate_credential(
        self,
        account_id_text: str,
        credential_reference: CredentialBundleReference | None,
    ) -> dict[str, Any]:
        """Rotate the server-resolved credential reference for an account.

        The new reference is supplied internally (never parsed from a request);
        raw credentials are never accepted.  A rotation invalidates any prior
        ``VERIFIED`` external binding so downstream execution authority is
        re-evaluated before any further authority can be granted.  The caller
        still holds a fail-closed verification requirement.
        """
        if credential_reference is not None and not isinstance(
            credential_reference, CredentialBundleReference
        ):
            raise AccountManagementError("INVALID_DOCUMENT")
        account_id = self._account_id(account_id_text)
        view = self._find_record(account_id)
        record = view.record
        mutation = self.registry.rotate_credential_reference(
            account_id,
            credential_reference,
            expected_registry_revision=view.registry_revision,
            expected_record_revision=record.record_revision,
            operation_id=f"op-rotate-credential-{account_id.value}",
        )
        self._raise_on_mutation_failure(mutation)
        binding_invalidated = False
        if (
            record.external_binding is not None
            and record.external_binding.status is ExternalBindingStatus.VERIFIED
        ):
            self._invalidate_verification(account_id)
            binding_invalidated = True
        return {
            "ok": True,
            "account_id": account_id.value,
            "verification": "RE_EVALUATION_REQUIRED" if binding_invalidated else "UNVERIFIED",
        }

    def _invalidate_verification(self, account_id: AccountId) -> None:
        """Downgrade a VERIFIED binding back to UNVERIFIED after a rotation."""
        refreshed = self.registry.list()
        if refreshed.status is not RegistryListStatus.AVAILABLE:
            raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)
        record = next(
            (item for item in refreshed.records if item.identity.account_id == account_id),
            None,
        )
        if record is None or record.external_binding is None:
            raise AccountManagementError("ACCOUNT_NOT_FOUND", 404)
        binding = record.external_binding
        if binding.status is not ExternalBindingStatus.VERIFIED:
            return
        downgraded = ExternalAccountBinding(
            binding.venue,
            binding.environment,
            ExternalBindingStatus.UNVERIFIED,
            binding.binding_key,
        )
        mutation = self.registry.update_external_binding(
            account_id,
            downgraded,
            expected_registry_revision=refreshed.registry_revision,
            expected_record_revision=record.record_revision,
            operation_id=f"op-invalidate-verification-{account_id.value}",
        )
        self._raise_on_mutation_failure(mutation)

    # -------------------------------------------------------------- discovery
    def discover(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": "ACCOUNT_DISCOVERY_UNAVAILABLE",
            "capability": "PROVIDER_CAPABILITY_UNVERIFIED",
        }

    # -------------------------------------------------------------- lifecycle
    def lifecycle(self, account_id_text: str, action: str) -> dict[str, Any]:
        account_id = self._account_id(account_id_text)
        if action not in _LIFECYCLE_ACTIONS:
            raise AccountManagementError("INVALID_TRANSITION")
        target, method_name = _LIFECYCLE_ACTIONS[action]
        view = self._find_record(account_id)
        record = view.record
        current = record.identity.lifecycle_state
        if current is target:
            return {
                "ok": True,
                "account_id": account_id.value,
                "lifecycle_state": current.value,
                "status": "UNCHANGED",
            }
        method = getattr(self.registry, method_name)
        mutation = method(
            account_id,
            expected_registry_revision=view.registry_revision,
            expected_record_revision=record.record_revision,
            operation_id=f"op-{action.lower()}-{account_id.value}",
        )
        self._raise_on_mutation_failure(mutation)
        return {
            "ok": True,
            "account_id": account_id.value,
            "lifecycle_state": target.value,
            "status": mutation.status.value,
        }

    # --------------------------------------------------------------- universe
    def universe(self, account_id_text: str) -> dict[str, Any]:
        account_id = self._account_id(account_id_text)
        view = self._find_record(account_id)
        result: AccountUniverseResult = self.universe_authority.universe_for(
            account_id, view.record.identity.execution_venue
        )
        return {"ok": True, "universe": result.to_dict()}

    # --------------------------------------------------------------- context
    def context(self, account_id_text: str) -> dict[str, Any]:
        """Assemble the integrated account context threading one AccountId.

        The immutable ``AccountId`` is threaded end-to-end: registry -> verifier
        -> observation -> universe.  Execution authority is never granted here
        and is always reported ``false``; downstream authority (Money Management
        and PROP rule evaluation) are represented as external dependencies that
        a caller must resolve against the account id, never the display label.
        """
        account_id = self._account_id(account_id_text)
        view = self._find_record(account_id)
        record = view.record
        identity = record.identity
        observation = self.observation_index.latest(account_id)
        universe: AccountUniverseResult = self.universe_authority.universe_for(
            account_id, identity.execution_venue
        )
        binding = record.external_binding
        verification = (
            binding.status.value
            if binding is not None
            else ExternalBindingStatus.UNAVAILABLE.value
        )
        # Cross-check the integrated context: any account/venue mismatch raises
        # instead of silently selecting another account or venue.
        integrated = build_integrated_account_context(
            account_id,
            identity=identity,
            verification=verification,
            observation=observation,
            universe=universe,
        )
        payload = integrated.to_dict()
        payload.update(
            {
                "ok": True,
                "displayLabel": record.display_label,
                "observation": self._project_observation(
                    observation, freshness_for(account_id, observation)[0]
                ),
                "universe": universe.to_dict(),
            }
        )
        return payload

    # ---------------------------------------------------------------- helpers
    def _account_id(self, text: str) -> AccountId:
        if not isinstance(text, str):
            raise AccountManagementError("ACCOUNT_ID_REQUIRED")
        try:
            return AccountId(text)
        except ValueError:
            raise AccountManagementError("INVALID_DOCUMENT") from None

    def _ensure_initialized(self) -> None:
        current = self.registry.list()
        if current.status is RegistryListStatus.AVAILABLE:
            return
        if current.status is RegistryListStatus.INVALID:
            raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)
        mutation = self.registry.initialize()
        if mutation.status not in {
            RegistryMutationStatus.SAVED,
            RegistryMutationStatus.ALREADY_INITIALIZED,
        }:
            raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)

    def _find_record(self, account_id: AccountId) -> _RecordView:
        result = self.registry.list()
        if result.status is RegistryListStatus.INVALID:
            raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)
        # A NOT_INITIALIZED registry has zero records: report NOT_FOUND rather
        # than unavailable so an operator can distinguish "no such account"
        # from "storage is broken".
        record = next(
            (item for item in result.records if item.identity.account_id == account_id),
            None,
        )
        if record is None:
            raise AccountManagementError("ACCOUNT_NOT_FOUND", 404)
        return _RecordView(record, result.registry_revision)

    @staticmethod
    def _raise_on_mutation_failure(mutation: Any) -> None:
        if mutation.status is RegistryMutationStatus.SAVED:
            return
        if mutation.status is RegistryMutationStatus.CONFLICT:
            raise AccountManagementError("REVISION_MISMATCH", 409)
        if mutation.status is RegistryMutationStatus.NOT_FOUND:
            raise AccountManagementError("ACCOUNT_NOT_FOUND", 404)
        if mutation.status is RegistryMutationStatus.INVALID:
            raise AccountManagementError("INVALID_TRANSITION", 409)
        if mutation.status is RegistryMutationStatus.COMMIT_STATE_UNKNOWN:
            raise AccountManagementError("COMMIT_STATE_UNKNOWN", 503)
        raise AccountManagementError("ACCOUNT_REGISTRY_UNAVAILABLE", 503)

    def _project_registration(
        self, result: AccountRegistrationResult, claimed_context: dict[str, Any]
    ) -> dict[str, Any]:
        identity = result.identity
        payload: dict[str, Any] = {
            "ok": result.status in {
                RegistryRegistrationStatus.REGISTERED,
                RegistryRegistrationStatus.IDEMPOTENT_REPLAY,
            },
            "status": result.status.value,
            "identity": identity.to_dict() if identity else None,
            "account_id": identity.account_id.value if identity else None,
            "registry_revision": result.registry_revision,
            "verification": "UNVERIFIED",
        }
        if result.status is RegistryRegistrationStatus.CONFLICT:
            payload["code"] = "DUPLICATE_ACCOUNT"
        elif result.status is RegistryRegistrationStatus.ALREADY_EXISTS:
            payload["code"] = "DUPLICATE_ACCOUNT"
        elif result.status is RegistryRegistrationStatus.NOT_INITIALIZED:
            payload["code"] = "REGISTRY_NOT_INITIALIZED"
        elif not payload["ok"]:
            payload["code"] = "REGISTRATION_FAILED"
        if claimed_context:
            payload["claimed_context"] = {
                **claimed_context,
                "verified": False,
                "authority": "OPERATOR_SUPPLIED",
            }
        return payload

    def _project(self, record: AccountRegistryRecord) -> dict[str, Any]:
        identity = record.identity
        binding = record.external_binding
        account_id = identity.account_id
        observation = self.observation_index.latest(account_id)
        freshness, _ = freshness_for(account_id, observation)
        program = identity.prop_program.value if identity.prop_program else None
        phase = identity.prop_phase.value if identity.prop_phase else None
        external_ref = binding.binding_key if binding else None
        return {
            "accountId": account_id.value,
            "label": record.display_label,
            "program": program,
            "phase": phase,
            "accountType": identity.account_type.value,
            "executionMode": identity.execution_mode.value,
            "executionVenue": identity.execution_venue.value,
            "lifecycleState": identity.lifecycle_state.value,
            "verified": bool(binding and binding.status is ExternalBindingStatus.VERIFIED),
            "historical": freshness is ObservationFreshness.STALE,
            "connection": {"state": "NOT_CONNECTED"},
            "externalBinding": (
                {
                    "venue": binding.venue.value,
                    "environment": binding.environment.value,
                    "status": binding.status.value,
                }
                if binding else None
            ),
            "observation": self._project_observation(observation, freshness),
            "accountSummary": {
                "accountId": account_id.value,
                "label": record.display_label,
                "program": program,
                "phase": phase,
                "externalAccountRef": external_ref,
                "alias": None,
            },
        }

    @staticmethod
    def _project_observation(record: AccountObservationRecord | None, freshness) -> dict[str, Any] | None:
        if record is None:
            return None
        stale = freshness is ObservationFreshness.STALE
        return {
            "observedAt": record.observed_at.isoformat().replace("+00:00", "Z"),
            "freshness": freshness.value,
            "stale": stale,
            "balance": str(record.balance) if record.balance is not None else None,
            "equity": str(record.equity) if record.equity is not None else None,
            "availableBalance": str(record.available_balance) if record.available_balance is not None else None,
            "availableMargin": str(record.available_margin) if record.available_margin is not None else None,
            "marginBalance": str(record.margin_balance) if record.margin_balance is not None else None,
            "usedMargin": str(record.used_margin) if record.used_margin is not None else None,
            "realizedPnl": str(record.realized_pnl) if record.realized_pnl is not None else None,
            "unrealizedPnl": str(record.unrealized_pnl) if record.unrealized_pnl is not None else None,
            "currentLoss": str(record.current_loss) if record.current_loss is not None else None,
            "dailyLoss": str(record.daily_loss) if record.daily_loss is not None else None,
            "totalLoss": str(record.total_loss) if record.total_loss is not None else None,
            "positionState": record.position_state,
            "openOrders": record.open_orders,
            "conditionalOrders": record.conditional_orders,
            "tradingDays": record.trading_days,
            "challengeProgress": record.challenge_progress,
            "ruleViolations": record.rule_violations,
            "challengeFingerprint": record.challenge_fingerprint,
            "lifecycle": record.lifecycle,
            "connection": record.connection,
            "verification": record.verification,
            "stage": record.stage,
            "currency": record.currency,
            "completeness": record.completeness,
            "provenance": record.provenance,
            "sourceRef": record.source_ref,
        }
