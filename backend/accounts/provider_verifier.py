"""Hyro provider verifier over the canonical registry (fail-closed).

This bridges an immutable ``AccountId`` + its registered external binding to a
provider-side identity probe.  It never stores or returns credentials, never
fabricates a fingerprint, and never calls a provider unless an explicit probe
is supplied.

A verification is only granted when *all* of the following hold:

* the provider-confirmed challenge public id exactly equals the registered
  external account reference (``binding_key``);
* the provider-confirmed program/phase exactly matches the account's declared
  scope (Free Trial vs Paid Challenge vs funded stage), when declared;
* the probe produced a real, non-empty opaque fingerprint + source.

Any probe failure or an unconfirmed declared scope degrades to ``NOT_VERIFIED``
or ``UNAVAILABLE`` — verification is never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from typing import Callable, Optional, Protocol

from .account_management_service import (
    ProviderVerificationEvidence,
    UnavailableAccountVerifier,
    VerificationOutcome,
    VerificationResolution,
)
from .models import AccountId, PropPhase, PropProgram

# Keep the module import-time dependency on the service one-directional; the
# protocol + outcome types are defined there and reused here without a cycle.

_PHASE_BY_STAGE = {
    "FREE_TRIAL": PropPhase.FREE_TRIAL,
    "TRIAL": PropPhase.FREE_TRIAL,
    "EVALUATION": PropPhase.CHALLENGE,
    "CHALLENGE": PropPhase.CHALLENGE,
    "VERIFICATION": PropPhase.VERIFICATION,
    "FUNDED": PropPhase.FUNDED,
}


class ProbeUnavailable(RuntimeError):
    """The provider probe could not produce a confirmed, complete answer."""


def challenge_fingerprint(public_id: str) -> str:
    """Non-reversible opaque fingerprint of a challenge public id.

    The fingerprint (not the raw public id) is the only identity material that
    may be stored as verification evidence.  ``public_id`` is never retained.
    """
    digest = hashlib.sha256(public_id.encode("utf-8")).hexdigest()
    return digest[:16]


def phase_for_stage_type(stage_type: str | None) -> PropPhase | None:
    """Map an observed Hyro stage type to a canonical phase, or None if unknown."""
    if not isinstance(stage_type, str):
        return None
    key = stage_type.strip().upper()
    if not key:
        return None
    return _PHASE_BY_STAGE.get(key)


@dataclass(frozen=True)
class ChallengeVerificationFacts:
    """Provider-confirmed, secret-free challenge identity facts."""

    public_id: str
    opaque_key: str
    source: str
    status: str
    stage_type: str | None = None
    program: PropProgram | None = None
    phase: PropPhase | None = None

    def __post_init__(self) -> None:
        for name in ("public_id", "opaque_key", "source", "status"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        object.__setattr__(self, "public_id", self.public_id.strip())
        object.__setattr__(self, "opaque_key", self.opaque_key.strip())
        object.__setattr__(self, "source", self.source.strip())
        object.__setattr__(self, "status", self.status.strip().upper())
        if self.program is not None and not isinstance(self.program, PropProgram):
            raise TypeError("program must be PropProgram or None")
        if self.phase is not None and not isinstance(self.phase, PropPhase):
            raise TypeError("phase must be PropPhase or None")


class ChallengeIdentityProbe(Protocol):
    """Read-only provider identity probe keyed by the external account reference."""

    def probe(self, binding_key: str) -> ChallengeVerificationFacts: ...


class HyroProviderVerifier:
    """Match provider-confirmed identity to a registered external binding.

    The probe is injected; the verifier has no network, credential, or store
    access of its own.  Declared program/phase are compared fail-closed: if the
    account declares a scope but the probe does not confirm it, verification is
    refused rather than assumed.
    """

    def __init__(
        self,
        probe: ChallengeIdentityProbe,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        if probe is None:
            raise TypeError("probe must be provided")
        self._probe = probe
        self._clock = clock

    def verify(
        self,
        account_id: AccountId,
        binding_key: str,
        *,
        expected_program: PropProgram | None = None,
        expected_phase: PropPhase | None = None,
    ) -> VerificationOutcome:
        del account_id  # identity binding is enforced by the caller/service
        try:
            facts = self._probe.probe(binding_key)
        except ProbeUnavailable:
            return VerificationOutcome(VerificationResolution.UNAVAILABLE)
        except Exception:
            # A broken or non-conforming probe is indistinguishable from a
            # failed provider read; fail closed rather than trust the outcome.
            return VerificationOutcome(VerificationResolution.UNAVAILABLE)
        if facts.public_id != binding_key:
            return VerificationOutcome(VerificationResolution.NOT_VERIFIED)
        if expected_program is not None and facts.program is not expected_program:
            return VerificationOutcome(VerificationResolution.NOT_VERIFIED)
        if expected_phase is not None and facts.phase is not expected_phase:
            return VerificationOutcome(VerificationResolution.NOT_VERIFIED)
        if (
            (expected_program is not None and facts.program is None)
            or (expected_phase is not None and facts.phase is None)
        ):
            # Declared scope could not be confirmed: fail closed.
            return VerificationOutcome(VerificationResolution.NOT_VERIFIED)
        return VerificationOutcome(
            VerificationResolution.VERIFIED,
            ProviderVerificationEvidence(
                verified_fingerprint=facts.opaque_key,
                verification_source=facts.source,
                verified_at=self._clock().astimezone(timezone.utc),
            ),
        )


def build_hyro_provider_verifier(
    probe: ChallengeIdentityProbe | None = None,
    *,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> object:
    """Return a verifier, or the fail-closed default when no probe is supplied.

    The production path never supplies a probe without explicit operator
    authorization, so the offline default remains ``UnavailableAccountVerifier``
    (every verification reports ``UNAVAILABLE``).
    """
    if probe is None:
        return UnavailableAccountVerifier()
    return HyroProviderVerifier(probe, clock=clock)
