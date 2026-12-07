"""CC-DEV-010 PHASE A targeted tests: provider verifier + credential rotation.

Everything is offline: a Fake identity probe (no network), an isolated registry
store under ``tmp_path``, and no secret material anywhere.  Real provider
verification is intentionally NOT performed.
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from backend.accounts.account_management_service import (
    AccountManagementService,
    UnavailableAccountVerifier,
    VerificationResolution,
)
from backend.accounts.models import AccountId, PropPhase, PropProgram
from backend.accounts.provider_verifier import (
    ChallengeVerificationFacts,
    HyroProviderVerifier,
    ProbeUnavailable,
    build_hyro_provider_verifier,
    challenge_fingerprint,
    phase_for_stage_type,
)
from backend.accounts.registry_models import (
    CREDENTIAL_REFERENCE_SCHEMA_VERSION,
    CredentialBundleReference,
    CredentialReferenceSource,
)
from backend.accounts.registry_store import AccountRegistryStore, DurableAccountRegistry

FREE_TRIAL = {
    "registration_request_id": "reg-free-1",
    "account_type": "PROP",
    "execution_mode": "EXTERNAL_SIMULATION",
    "execution_venue": "HYRO_MCP",
    "prop_program": "HYROTRADER",
    "prop_phase": "FREE_TRIAL",
    "display_label": "Free Trial",
    "external_binding": {
        "venue": "HYRO_MCP",
        "environment": "DEMO",
        "status": "UNVERIFIED",
        "binding_key": "ext-ft-1",
    },
}


def facts_for(binding_key: str, **overrides) -> ChallengeVerificationFacts:
    values = {
        "public_id": binding_key,
        "opaque_key": challenge_fingerprint(binding_key),
        "source": "fake-hyro-probe",
        "status": "active",
        "stage_type": "evaluation",
        "program": PropProgram.HYROTRADER,
        "phase": PropPhase.FREE_TRIAL,
    }
    values.update(overrides)
    return ChallengeVerificationFacts(**values)


class FakeProbe:
    def __init__(self, facts: ChallengeVerificationFacts | None = None, *, error=None) -> None:
        self.facts = facts
        self.error = error
        self.calls: list[str] = []

    def probe(self, binding_key: str) -> ChallengeVerificationFacts:
        self.calls.append(binding_key)
        if self.error is not None:
            raise self.error
        assert self.facts is not None
        return self.facts


def make_service(tmp_path, verifier):
    registry = DurableAccountRegistry(AccountRegistryStore(tmp_path))
    return AccountManagementService(registry, verifier=verifier)


# --------------------------------------------------------------------------- #
# Verifier unit behavior
# --------------------------------------------------------------------------- #

def test_verifier_confirms_matching_identity():
    probe = FakeProbe(facts_for("ext-ft-1"))
    verifier = HyroProviderVerifier(probe, clock=lambda: datetime(2026, 12, 8, tzinfo=timezone.utc))
    outcome = verifier.verify(
        AccountId.new(), "ext-ft-1",
        expected_program=PropProgram.HYROTRADER, expected_phase=PropPhase.FREE_TRIAL,
    )
    assert outcome.resolution is VerificationResolution.VERIFIED
    assert outcome.evidence.verified_fingerprint == challenge_fingerprint("ext-ft-1")
    assert outcome.evidence.verification_source == "fake-hyro-probe"


def test_verifier_rejects_public_id_mismatch():
    probe = FakeProbe(facts_for("ext-other"))
    verifier = HyroProviderVerifier(probe)
    outcome = verifier.verify(AccountId.new(), "ext-ft-1")
    assert outcome.resolution is VerificationResolution.NOT_VERIFIED
    assert outcome.evidence is None


def test_verifier_rejects_phase_mismatch():
    probe = FakeProbe(facts_for("ext-ft-1", phase=PropPhase.CHALLENGE))
    verifier = HyroProviderVerifier(probe)
    outcome = verifier.verify(
        AccountId.new(), "ext-ft-1",
        expected_program=PropProgram.HYROTRADER, expected_phase=PropPhase.FREE_TRIAL,
    )
    assert outcome.resolution is VerificationResolution.NOT_VERIFIED


def test_verifier_rejects_unconfirmed_declared_scope():
    probe = FakeProbe(facts_for("ext-ft-1", phase=None))
    verifier = HyroProviderVerifier(probe)
    outcome = verifier.verify(
        AccountId.new(), "ext-ft-1", expected_phase=PropPhase.FREE_TRIAL,
    )
    assert outcome.resolution is VerificationResolution.NOT_VERIFIED


def test_verifier_fails_closed_on_unavailable_probe():
    verifier = HyroProviderVerifier(FakeProbe(error=ProbeUnavailable()))
    outcome = verifier.verify(AccountId.new(), "ext-ft-1")
    assert outcome.resolution is VerificationResolution.UNAVAILABLE


def test_verifier_fails_closed_on_probe_exception():
    verifier = HyroProviderVerifier(FakeProbe(error=RuntimeError("boom")))
    outcome = verifier.verify(AccountId.new(), "ext-ft-1")
    assert outcome.resolution is VerificationResolution.UNAVAILABLE


def test_build_verifier_fails_closed_without_probe():
    verifier = build_hyro_provider_verifier()
    assert isinstance(verifier, UnavailableAccountVerifier)


def test_challenge_fingerprint_is_deterministic_and_not_identity():
    digest = challenge_fingerprint("ext-ft-1")
    assert digest == challenge_fingerprint("ext-ft-1")
    assert len(digest) == 16
    assert digest != "ext-ft-1"


def test_phase_for_stage_type_mapping():
    assert phase_for_stage_type("evaluation") is PropPhase.CHALLENGE
    assert phase_for_stage_type("funded") is PropPhase.FUNDED
    assert phase_for_stage_type("FREE_TRIAL") is PropPhase.FREE_TRIAL
    assert phase_for_stage_type("bogus") is None
    assert phase_for_stage_type(None) is None


# --------------------------------------------------------------------------- #
# Service-level verification threading of declared scope
# --------------------------------------------------------------------------- #

def test_service_verify_threads_declared_scope_to_probe(tmp_path):
    probe = FakeProbe(facts_for("ext-ft-1"))
    service = make_service(tmp_path, HyroProviderVerifier(probe))
    account_id = service.register(FREE_TRIAL)["account_id"]
    result = service.verify(account_id)
    assert result["verified"] is True
    assert probe.calls == ["ext-ft-1"]

    projected = next(a for a in service.list_accounts()["accounts"] if a["accountId"] == account_id)
    assert projected["verified"] is True
    assert projected["externalBinding"]["status"] == "VERIFIED"


def test_service_verify_rejects_phase_mismatch(tmp_path):
    probe = FakeProbe(facts_for("ext-ft-1", phase=PropPhase.CHALLENGE))
    service = make_service(tmp_path, HyroProviderVerifier(probe))
    account_id = service.register(FREE_TRIAL)["account_id"]
    result = service.verify(account_id)
    assert result["ok"] is False
    assert result["code"] == "EXTERNAL_BINDING_UNVERIFIED"


# --------------------------------------------------------------------------- #
# Credential rotation invalidates prior verification (re-verification required)
# --------------------------------------------------------------------------- #

def _credential_ref(credential_id: str = "cred-abc") -> CredentialBundleReference:
    return CredentialBundleReference(
        CREDENTIAL_REFERENCE_SCHEMA_VERSION,
        CredentialReferenceSource.INJECTED_TEST,
        credential_id,
        "env-bundle",
    )


def test_credential_rotation_invalidates_verification(tmp_path):
    service = make_service(tmp_path, HyroProviderVerifier(FakeProbe(facts_for("ext-ft-1"))))
    account_id = service.register(FREE_TRIAL)["account_id"]
    assert service.verify(account_id)["verified"] is True

    result = service.rotate_credential(account_id, _credential_ref("cred-rotated"))
    assert result["ok"] is True
    assert result["verification"] == "RE_EVALUATION_REQUIRED"

    projected = next(a for a in service.list_accounts()["accounts"] if a["accountId"] == account_id)
    assert projected["verified"] is False
    assert projected["externalBinding"]["status"] == "UNVERIFIED"


def test_credential_rotation_of_unverified_account_stays_unverified(tmp_path):
    service = make_service(tmp_path, HyroProviderVerifier(FakeProbe(facts_for("ext-ft-1"))))
    account_id = service.register(FREE_TRIAL)["account_id"]
    result = service.rotate_credential(account_id, _credential_ref("cred-new"))
    assert result["ok"] is True
    assert result["verification"] == "UNVERIFIED"
