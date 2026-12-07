"""CC-DEV-009-R1 targeted tests: account registry HTTP + service boundary.

Everything is offline: isolated registry store under ``tmp_path``, Fake
verifier / observation index / universe authority, and the FastAPI TestClient
with an injected operator session.  No external request is made and no secret
is read or written.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import json
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.accounts.account_management_service import (
    AccountManagementError,
    AccountManagementService,
    ProviderVerificationEvidence,
    VerificationOutcome,
    VerificationResolution,
)
from backend.accounts.account_observation import (
    AccountObservationRecord,
    OBSERVATION_SCHEMA_VERSION,
)
from backend.accounts.account_universe import (
    AccountUniverseResult,
    UniverseCompleteness,
)
from backend.accounts.registry_store import AccountRegistryStore, DurableAccountRegistry
from backend.api.account_registry import create_account_registry_router
from backend.auth.csrf import CSRF_TOKEN_COOKIE, CSRF_TOKEN_HEADER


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


def paid_challenge(**changes) -> dict:
    payload = {
        "registration_request_id": "reg-paid-1",
        "account_type": "PROP",
        "execution_mode": "EXTERNAL_SIMULATION",
        "execution_venue": "HYRO_MCP",
        "prop_program": "HYROTRADER",
        "prop_phase": "CHALLENGE",
        "display_label": "Paid Challenge",
        "external_binding": {
            "venue": "HYRO_MCP",
            "environment": "DEMO",
            "status": "UNVERIFIED",
            "binding_key": "ext-pc-1",
        },
        "challenge_program": "hyro-prog",
        "contract_version": "v1",
        "account_size": 50000,
        "phase_id": "challenge",
    }
    payload.update(changes)
    return payload


def make_service(tmp_path: Path, **kwargs) -> AccountManagementService:
    registry = DurableAccountRegistry(AccountRegistryStore(tmp_path))
    return AccountManagementService(registry, **kwargs)


class FakeVerifier:
    def __init__(self, resolution: VerificationResolution) -> None:
        self.resolution = resolution

    def verify(self, account_id, binding_key, *, expected_program=None, expected_phase=None):
        if self.resolution is not VerificationResolution.VERIFIED:
            return VerificationOutcome(self.resolution)
        return VerificationOutcome(
            VerificationResolution.VERIFIED,
            ProviderVerificationEvidence("fp-verified", "fake-provider", datetime(2026, 12, 7, tzinfo=timezone.utc)),
        )


class DictObservationIndex:
    def __init__(self, records) -> None:
        self.records = {record.account_id: record for record in records}

    def latest(self, account_id):
        return self.records.get(account_id)


def observation_for(account_id) -> AccountObservationRecord:
    # Wall-clock independent: a "just observed" record is FRESH relative to now.
    return AccountObservationRecord(
        OBSERVATION_SCHEMA_VERSION,
        account_id,
        datetime.now(timezone.utc),
        "HYRO_OFFICIAL_WALLET_READ_OBSERVATION",
        Decimal("25000"),
        Decimal("25000"),
        Decimal("25000"),
        None,
        Decimal("25000"),
        Decimal("0"),
        None,
        Decimal("0"),
        "USDT",
        "PARTIAL",
        "src-anonymized",
    )


class FakeUniverse:
    def universe_for(self, account_id, venue):
        return AccountUniverseResult(
            account_id,
            venue,
            UniverseCompleteness.RESTRICTED_REGISTERED_UNIVERSE,
            "rev-1",
            ("BTCUSDT", "ETHUSDT"),
            "CONFIRMED_SYMBOLS",
        )


# --------------------------------------------------------------------------- #
# Service-level tests
# --------------------------------------------------------------------------- #

def test_free_trial_registration_issues_unverified_identity(tmp_path):
    service = make_service(tmp_path)
    result = service.register(FREE_TRIAL)
    assert result["ok"] is True
    assert result["status"] == "REGISTERED"
    assert result["identity"]["account_type"] == "PROP"
    assert result["identity"]["prop_phase"] == "FREE_TRIAL"
    assert result["identity"]["lifecycle_state"] == "REGISTERED"
    assert result["verification"] == "UNVERIFIED"
    assert result["identity"]["account_id"].startswith("acc_")


def test_paid_challenge_registration_keeps_claimed_context_unverified(tmp_path):
    service = make_service(tmp_path)
    result = service.register(paid_challenge())
    assert result["status"] == "REGISTERED"
    context = result["claimed_context"]
    assert context["challenge_program"] == "hyro-prog"
    assert context["account_size"] == 50000
    assert context["verified"] is False
    assert context["authority"] == "OPERATOR_SUPPLIED"


def test_free_trial_rejects_purchased_context(tmp_path):
    service = make_service(tmp_path)
    payload = dict(FREE_TRIAL, challenge_program="hyro-prog", account_size=50000)
    with pytest.raises(AccountManagementError) as exc:
        service.register(payload)
    assert exc.value.safe_code == "FREE_TRIAL_MUST_NOT_CARRY_PURCHASED_CONTEXT"


def test_duplicate_registration_replay_and_conflict(tmp_path):
    service = make_service(tmp_path)
    first = service.register(FREE_TRIAL)
    replay = service.register(FREE_TRIAL)
    assert replay["status"] == "IDEMPOTENT_REPLAY"
    assert replay["account_id"] == first["account_id"]

    conflict = service.register(dict(FREE_TRIAL, display_label="Different label"))
    assert conflict["status"] == "CONFLICT"
    assert conflict["code"] == "DUPLICATE_ACCOUNT"


def test_registration_persists_across_service_instances(tmp_path):
    first = make_service(tmp_path)
    registered = first.register(FREE_TRIAL)

    second = make_service(tmp_path)
    accounts = second.list_accounts()["accounts"]
    assert len(accounts) == 1
    assert accounts[0]["accountId"] == registered["account_id"]


def test_duplicate_external_account_rejected_but_idempotent_replay_allowed(tmp_path):
    service = make_service(tmp_path)
    first = service.register(FREE_TRIAL)
    # Same external ref, different registration id -> duplicate blocked.
    duplicate = dict(FREE_TRIAL, registration_request_id="reg-free-2")
    with pytest.raises(AccountManagementError) as exc:
        service.register(duplicate)
    assert exc.value.safe_code == "DUPLICATE_ACCOUNT"
    # Same registration id (idempotent replay) still returns the same identity.
    replay = service.register(FREE_TRIAL)
    assert replay["status"] == "IDEMPOTENT_REPLAY"
    assert replay["account_id"] == first["account_id"]


def test_credential_reference_rejected_from_request(tmp_path):
    service = make_service(tmp_path)
    payload = dict(FREE_TRIAL, credential_reference={"source": "INJECTED_TEST", "credential_id": "x"})
    with pytest.raises(AccountManagementError) as exc:
        service.register(payload)
    assert exc.value.safe_code == "INVALID_DOCUMENT"


def test_no_secret_material_in_any_response(tmp_path):
    service = make_service(tmp_path)
    service.register(paid_challenge())
    blob = json.dumps(service.list_accounts(), sort_keys=True)
    lowered = blob.lower()
    for forbidden in ("token", "secret", "credential", "password", "authorization"):
        assert forbidden not in lowered


def test_list_separates_active_and_retired(tmp_path):
    service = make_service(tmp_path)
    active = service.register(FREE_TRIAL)
    retired = service.register(paid_challenge(registration_request_id="reg-paid-2", external_binding={
        "venue": "HYRO_MCP", "environment": "DEMO", "status": "UNVERIFIED", "binding_key": "ext-pc-2",
    }))
    service.lifecycle(retired["account_id"], "RETIRE")

    accounts = {item["accountId"]: item for item in service.list_accounts()["accounts"]}
    assert accounts[active["account_id"]]["lifecycleState"] == "REGISTERED"
    assert accounts[retired["account_id"]]["lifecycleState"] == "RETIRED"


def test_verify_unavailable_without_verifier(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(FREE_TRIAL)["account_id"]
    with pytest.raises(AccountManagementError) as exc:
        service.verify(account_id)
    assert exc.value.safe_code == "ACCOUNT_VERIFICATION_UNAVAILABLE"


def test_verify_marks_verified_without_leaking_evidence(tmp_path):
    service = make_service(tmp_path, verifier=FakeVerifier(VerificationResolution.VERIFIED))
    account_id = service.register(FREE_TRIAL)["account_id"]
    result = service.verify(account_id)
    assert result["ok"] is True
    assert result["verified"] is True

    projected = next(a for a in service.list_accounts()["accounts"] if a["accountId"] == account_id)
    assert projected["verified"] is True
    assert projected["externalBinding"]["status"] == "VERIFIED"
    assert "verified_fingerprint" not in json.dumps(projected, sort_keys=True)
    assert "verification_source" not in json.dumps(projected, sort_keys=True)


def test_verify_not_verified_keeps_unverified(tmp_path):
    service = make_service(tmp_path, verifier=FakeVerifier(VerificationResolution.NOT_VERIFIED))
    account_id = service.register(FREE_TRIAL)["account_id"]
    result = service.verify(account_id)
    assert result["ok"] is False
    assert result["code"] == "EXTERNAL_BINDING_UNVERIFIED"


def test_refresh_without_observation_is_fail_closed(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(FREE_TRIAL)["account_id"]
    result = service.refresh(account_id)
    assert result["freshness"] == "NO_OBSERVATION"
    assert result["observation"] is None


def test_observation_is_keyed_by_account_not_provider(tmp_path):
    account_id = None
    from backend.accounts.models import AccountId

    service = make_service(tmp_path)
    first_id = AccountId(service.register(FREE_TRIAL)["account_id"])
    second_id = AccountId(service.register(paid_challenge(registration_request_id="reg-paid-3", external_binding={
        "venue": "HYRO_MCP", "environment": "DEMO", "status": "UNVERIFIED", "binding_key": "ext-pc-3",
    }))["account_id"])

    index = DictObservationIndex([observation_for(first_id)])
    service = make_service(tmp_path, observation_index=index)
    assert service.refresh(first_id.value)["freshness"] == "FRESH"
    assert service.refresh(second_id.value)["freshness"] == "NO_OBSERVATION"


def test_discovery_fail_closed(tmp_path):
    service = make_service(tmp_path)
    assert service.discover()["ok"] is False
    assert service.discover()["capability"] == "PROVIDER_CAPABILITY_UNVERIFIED"


def test_lifecycle_retire_is_final_and_no_revival(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(FREE_TRIAL)["account_id"]
    retired = service.lifecycle(account_id, "RETIRE")
    assert retired["lifecycle_state"] == "RETIRED"
    with pytest.raises(AccountManagementError) as exc:
        service.lifecycle(account_id, "ENABLE")
    assert exc.value.safe_code == "INVALID_TRANSITION"


def test_lifecycle_archive_aliases_retire_and_is_final(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(FREE_TRIAL)["account_id"]
    archived = service.lifecycle(account_id, "ARCHIVE")
    assert archived["lifecycle_state"] == "RETIRED"
    with pytest.raises(AccountManagementError) as exc:
        service.lifecycle(account_id, "ENABLE")
    assert exc.value.safe_code == "INVALID_TRANSITION"


def test_detail_returns_single_account_projection(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(paid_challenge())["account_id"]
    detail = service.detail(account_id)
    assert detail["ok"] is True
    assert detail["accountId"] == account_id
    assert detail["phase"] == "CHALLENGE"
    assert detail["verified"] is False


def test_detail_unknown_account_returns_not_found(tmp_path):
    from backend.accounts.models import AccountId

    service = make_service(tmp_path)
    with pytest.raises(AccountManagementError) as exc:
        service.detail(AccountId.new().value)
    assert exc.value.safe_code == "ACCOUNT_NOT_FOUND"


def test_observation_projection_surfaces_margin_fields_without_zero_fill(tmp_path):
    from backend.accounts.models import AccountId

    service = make_service(tmp_path)
    account_id = AccountId(service.register(FREE_TRIAL)["account_id"])
    index = DictObservationIndex([observation_for(account_id)])
    service = make_service(tmp_path, observation_index=index)
    detail = service.detail(account_id.value)
    observation = detail["observation"]
    assert observation["availableMargin"] is None  # never estimated
    assert observation["marginBalance"] == "25000"
    assert observation["usedMargin"] == "0"
    assert observation["realizedPnl"] is None
    assert observation["unrealizedPnl"] == "0"


def test_universe_fail_closed_by_default(tmp_path):
    service = make_service(tmp_path)
    account_id = service.register(FREE_TRIAL)["account_id"]
    universe = service.universe(account_id)["universe"]
    assert universe["completeness"] == "UNCONFIRMED_NOT_CALLED"
    assert universe["symbols"] == []


def test_universe_with_authority_returns_confirmed_symbols(tmp_path):
    service = make_service(tmp_path, universe_authority=FakeUniverse())
    account_id = service.register(FREE_TRIAL)["account_id"]
    universe = service.universe(account_id)["universe"]
    assert universe["completeness"] == "RESTRICTED_REGISTERED_UNIVERSE"
    assert universe["symbols"] == ["BTCUSDT", "ETHUSDT"]


def test_registration_never_grants_execution_authority(tmp_path):
    service = make_service(tmp_path)
    result = service.register(FREE_TRIAL)
    blob = json.dumps(result, sort_keys=True).lower()
    assert "order_authority" not in blob
    assert "execution_authority" not in blob
    assert "neworderallowed" not in blob


# --------------------------------------------------------------------------- #
# Router-level tests (TestClient + injected operator session + CSRF)
# --------------------------------------------------------------------------- #

def build_app(tmp_path: Path, service=None) -> FastAPI:
    subject = FastAPI()

    @subject.middleware("http")
    async def inject_operator(request: Request, call_next):
        request.scope["operator_session"] = {
            "identity": "operator",
            "session_id": "fixture",
            "created_at": 1,
            "expires_at": 9999999999,
        }
        return await call_next(request)

    subject.include_router(create_account_registry_router(service or make_service(tmp_path)))
    return subject


def csrf_headers(token: str = "fixture-csrf-token") -> dict:
    return {CSRF_TOKEN_HEADER: token}


def test_list_requires_operator_session(tmp_path):
    subject = FastAPI()
    subject.include_router(create_account_registry_router(make_service(tmp_path)))
    client = TestClient(subject)
    assert client.get("/api/accounts/registry/list").status_code == 401


def test_mutation_requires_csrf(tmp_path):
    client = TestClient(build_app(tmp_path))
    response = client.post("/api/accounts/registry/register", json=FREE_TRIAL)
    assert response.status_code == 403


def test_register_requires_csrf_cookie_and_header_match(tmp_path):
    client = TestClient(build_app(tmp_path))
    response = client.post(
        "/api/accounts/registry/register",
        json=FREE_TRIAL,
        headers={CSRF_TOKEN_HEADER: "a"},
        cookies={CSRF_TOKEN_COOKIE: "b"},
    )
    assert response.status_code == 403


def test_register_success_over_http(tmp_path):
    client = TestClient(build_app(tmp_path))
    response = client.post(
        "/api/accounts/registry/register",
        json=FREE_TRIAL,
        headers=csrf_headers(),
        cookies={CSRF_TOKEN_COOKIE: "fixture-csrf-token"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "REGISTERED"
    assert body["identity"]["account_id"].startswith("acc_")


def test_list_over_http_returns_accounts(tmp_path):
    client = TestClient(build_app(tmp_path))
    client.post(
        "/api/accounts/registry/register",
        json=FREE_TRIAL,
        headers=csrf_headers(),
        cookies={CSRF_TOKEN_COOKIE: "fixture-csrf-token"},
    )
    response = client.get("/api/accounts/registry/list")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert len(body["accounts"]) == 1
    account = body["accounts"][0]
    assert account["accountId"].startswith("acc_")
    assert account["phase"] == "FREE_TRIAL"
    assert account["program"] == "HYROTRADER"


def test_discover_returns_501(tmp_path):
    client = TestClient(build_app(tmp_path))
    response = client.get("/api/accounts/registry/discover")
    assert response.status_code == 501
    assert response.json()["capability"] == "PROVIDER_CAPABILITY_UNVERIFIED"


def test_verify_unknown_account_returns_404(tmp_path):
    from backend.accounts.models import AccountId

    client = TestClient(build_app(tmp_path))
    response = client.post(
        "/api/accounts/registry/verify",
        json={"account_id": AccountId.new().value},
        headers=csrf_headers(),
        cookies={CSRF_TOKEN_COOKIE: "fixture-csrf-token"},
    )
    assert response.status_code == 404


def test_detail_over_http_returns_account(tmp_path):
    from backend.accounts.models import AccountId

    client = TestClient(build_app(tmp_path))
    registered = client.post(
        "/api/accounts/registry/register",
        json=FREE_TRIAL,
        headers=csrf_headers(),
        cookies={CSRF_TOKEN_COOKIE: "fixture-csrf-token"},
    ).json()
    account_id = registered["identity"]["account_id"]
    response = client.get(f"/api/accounts/registry/detail?account_id={account_id}")
    assert response.status_code == 200
    assert response.json()["accountId"] == account_id
    assert response.json()["phase"] == "FREE_TRIAL"


def test_detail_over_http_unknown_returns_404(tmp_path):
    from backend.accounts.models import AccountId

    client = TestClient(build_app(tmp_path))
    response = client.get(
        f"/api/accounts/registry/detail?account_id={AccountId.new().value}"
    )
    assert response.status_code == 404
