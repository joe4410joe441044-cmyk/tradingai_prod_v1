"""CC01 E2: trial product, contract/account binding, verification freshness.

The free trial publishes its own rule set (5% target, 5% daily, 10% maximum
loss), which is not any paid programme's rule set.  These tests pin three
properties of the boundary:

* the trial is representable as its own challenge id, with the published
  values and no borrowed paid figures;
* a contract may not be filed against an account of the other product family;
* a verification that has aged past the accepted window cannot be applied.

Everything is offline: temporary stores, a fake registry projection, and a fake
application store.  No provider is contacted and no order exists on this path.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.accounts.account_management_service import AccountManagementError
from backend.api.prop_configuration import create_prop_configuration_router
from backend.auth.csrf import CSRF_TOKEN_HEADER
from backend.auth.dependencies import require_csrf, require_operator_session
from backend.prop_trading.configuration import (
    default_user_preferences,
    CONTRACT_NONE,
    CONTRACT_UNKNOWN,
    CONTRACT_VERIFICATION_MAX_AGE_DAYS,
    ContractVerificationStatus,
    PropChallenge,
    PropChallengePhase,
    PropConfigurationStatus,
    challenge_ids,
    contract_verification_age_days,
    contract_verification_is_fresh,
    default_configuration,
    phase_ids,
    reference_contract_rules,
)
from backend.prop_trading.configuration_store import PropConfigurationStore
from backend.prop_trading.prop_runtime_application import (
    PropRuntimeApplicationStore,
)

TRIAL_ACCOUNT = "acc_20000000000040008000000000000002"
PAID_ACCOUNT = "acc_20000000000040008000000000000003"
NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)


class _Registry:
    """Read-only registry projection: an account id and its claimed phase."""

    def __init__(self, phases: dict[str, str]) -> None:
        self.phases = dict(phases)

    def detail(self, account_id: str) -> dict:
        if account_id not in self.phases:
            raise AccountManagementError("ACCOUNT_NOT_FOUND", 404)
        return {
            "accountId": account_id,
            "accountType": "PROP",
            "program": "HYROTRADER",
            "phase": self.phases[account_id],
        }


class _FakeConfigStore:
    """Minimal store surface; records ``save`` calls instead of persisting."""

    def __init__(self, configuration=None) -> None:
        self.configuration = configuration
        self.saved: list[dict] = []

    def get(self, provider_id, challenge_id, phase_id, account_id):
        return self.configuration

    def load(self):
        configurations = (
            {self.configuration.key: self.configuration}
            if self.configuration is not None
            else {}
        )
        return SimpleNamespace(
            count=len(configurations),
            accounts=lambda: (),
            configurations=configurations,
        )

    def save(self, **kwargs):
        self.saved.append(kwargs)
        return self.configuration


class _Applications:
    """In-memory application store: the apply write only, no lease involved."""

    def __init__(self) -> None:
        self.records: dict[str, dict] = {}

    def get(self, key):
        return self.records.get(key)

    def apply(self, *, configuration_key, expected_revision, account_id, contract_sha256_value):
        record = {
            "state": "APPLIED",
            "key": configuration_key,
            "appliedRevision": expected_revision,
            "accountId": account_id,
            "grantsAuthority": False,
        }
        self.records[configuration_key] = record
        return SimpleNamespace(value="APPLIED"), SimpleNamespace(to_dict=lambda: record)


def _client(*, config_store, registry, applications) -> TestClient:
    app = FastAPI()
    app.include_router(
        create_prop_configuration_router(
            store=config_store,
            account_service=registry,
            application_store=applications,
        )
    )
    app.dependency_overrides[require_operator_session] = lambda: "operator"
    app.dependency_overrides[require_csrf] = lambda: "fixture"
    return TestClient(app)


def _headers() -> dict[str, str]:
    return {CSRF_TOKEN_HEADER: "fixture"}


def _save_body(**overrides):
    body = {
        "providerId": "HYROTRADER",
        "challengeId": PropChallenge.FREE_TRIAL.value,
        "phaseId": PropChallengePhase.PHASE_1.value,
        "accountId": TRIAL_ACCOUNT,
        "expectedRevision": 0,
        "contractRules": {},
        "userPreferences": default_user_preferences(),
    }
    body.update(overrides)
    return body


def _verified(
    *,
    challenge_id: str = PropChallenge.FREE_TRIAL.value,
    account_id: str = TRIAL_ACCOUNT,
    verified_days_ago: int = 10,
):
    configuration = default_configuration(
        "HYROTRADER",
        challenge_id,
        PropChallengePhase.PHASE_1.value,
        account_id,
        now=NOW,
    )
    verified_at = NOW - timedelta(days=verified_days_ago)
    return replace(
        configuration,
        configuration_revision=3,
        configuration_status=PropConfigurationStatus.VALIDATED.value,
        contract_verification_status=ContractVerificationStatus.VERIFIED.value,
        contract_verified_at=verified_at.isoformat().replace("+00:00", "Z"),
    )


# --------------------------------------------------------------------------- #
# 1. The trial is a product of its own
# --------------------------------------------------------------------------- #


def test_free_trial_is_a_selectable_challenge_with_one_phase():
    assert PropChallenge.FREE_TRIAL.value in challenge_ids("HYROTRADER")
    assert phase_ids("HYROTRADER", "FREE_TRIAL") == ("PHASE_1",)


def test_free_trial_reference_uses_the_published_trial_values():
    rules = reference_contract_rules("HYROTRADER", "FREE_TRIAL", "PHASE_1")
    assert rules["profitTarget"] == "5"
    assert rules["dailyLossLimit"] == "5"
    assert rules["maximumLossLimit"] == "10"
    assert rules["maximumLossPerTrade"] == CONTRACT_NONE
    assert rules["fundedFromDayOne"] == "NO"


def test_free_trial_does_not_borrow_unpublished_paid_figures():
    rules = reference_contract_rules("HYROTRADER", "FREE_TRIAL", "PHASE_1")
    # The trial publishes no minimum-trading-day count, profit split or
    # distribution rule, so those must stay unconfirmed rather than inherit
    # Hyro Core's numbers.
    assert rules["minimumTradingDays"] == CONTRACT_UNKNOWN
    assert rules["profitSplit"] == CONTRACT_UNKNOWN
    assert rules["profitDistribution"] == CONTRACT_UNKNOWN
    core = reference_contract_rules("HYROTRADER", "CORE", "PHASE_1")
    assert core["dailyLossLimit"] != rules["dailyLossLimit"]
    assert core["profitTarget"] != rules["profitTarget"]


# --------------------------------------------------------------------------- #
# 2. Contract / account binding
# --------------------------------------------------------------------------- #


def test_saving_a_paid_contract_for_a_trial_account_is_refused():
    store = _FakeConfigStore()
    client = _client(
        config_store=store,
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=_Applications(),
    )
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_save_body(challengeId="CORE"),
        headers=_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_CONFIGURATION_CHALLENGE_ACCOUNT_MISMATCH"
    assert response.json()["fields"]["accountPhase"] == "FREE_TRIAL"
    assert store.saved == []


def test_saving_a_trial_contract_for_a_paid_account_is_refused():
    store = _FakeConfigStore()
    client = _client(
        config_store=store,
        registry=_Registry({PAID_ACCOUNT: "CHALLENGE"}),
        applications=_Applications(),
    )
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_save_body(accountId=PAID_ACCOUNT),
        headers=_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_CONFIGURATION_CHALLENGE_ACCOUNT_MISMATCH"
    assert store.saved == []


def test_saving_a_trial_contract_for_a_trial_account_is_accepted(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    client = _client(
        config_store=store,
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=_Applications(),
    )
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_save_body(),
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    saved = response.json()["configuration"]
    assert saved["challengeId"] == "FREE_TRIAL"
    assert saved["contractRules"]["dailyLossLimit"] == "5"


def test_an_unlinked_configuration_still_saves_without_a_binding(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    client = _client(
        config_store=store,
        registry=_Registry({}),
        applications=_Applications(),
    )
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_save_body(accountId="UNLINKED"),
        headers=_headers(),
    )
    assert response.status_code == 200, response.text


def test_get_configuration_reports_the_account_phase(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    store.save(
        provider_id="HYROTRADER",
        challenge_id="FREE_TRIAL",
        phase_id="PHASE_1",
        account_id=TRIAL_ACCOUNT,
        expected_revision=0,
        contract_rules={},
        user_preferences=default_user_preferences(),
    )
    client = _client(
        config_store=store,
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=_Applications(),
    )
    response = client.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "FREE_TRIAL",
            "phaseId": "PHASE_1",
            "accountId": TRIAL_ACCOUNT,
        },
    )
    assert response.status_code == 200, response.text
    resolution = response.json()["accountResolution"]
    assert resolution["state"] == "RESOLVED"
    assert resolution["phase"] == "FREE_TRIAL"


# --------------------------------------------------------------------------- #
# 3. Recording a verification does not keep it fresh forever
# --------------------------------------------------------------------------- #


def test_age_days_reads_the_recorded_timestamp():
    configuration = _verified(verified_days_ago=40)
    assert contract_verification_age_days(configuration, now=NOW) == 40


def test_missing_timestamp_is_never_fresh():
    configuration = replace(_verified(), contract_verified_at=None)
    assert contract_verification_age_days(configuration, now=NOW) is None
    assert contract_verification_is_fresh(configuration, now=NOW) is False


def test_malformed_timestamp_is_never_fresh():
    configuration = replace(_verified(), contract_verified_at="not-a-timestamp")
    assert contract_verification_is_fresh(configuration, now=NOW) is False


def test_offset_less_timestamp_is_never_fresh():
    configuration = replace(
        _verified(), contract_verified_at="2026-12-01T00:00:00"
    )
    assert contract_verification_is_fresh(configuration, now=NOW) is False


def test_future_timestamp_is_never_fresh():
    configuration = replace(
        _verified(), contract_verified_at="2027-01-01T00:00:00Z"
    )
    assert contract_verification_is_fresh(configuration, now=NOW) is False


def test_unverified_configuration_is_never_fresh():
    configuration = replace(
        _verified(),
        contract_verification_status=ContractVerificationStatus.UNVERIFIED.value,
    )
    assert contract_verification_is_fresh(configuration, now=NOW) is False


def test_the_window_boundary_is_inclusive_then_stale():
    boundary = replace(
        _verified(),
        contract_verified_at=(NOW - timedelta(days=CONTRACT_VERIFICATION_MAX_AGE_DAYS))
        .isoformat()
        .replace("+00:00", "Z"),
    )
    stale = replace(
        _verified(),
        contract_verified_at=(
            NOW - timedelta(days=CONTRACT_VERIFICATION_MAX_AGE_DAYS + 1)
        )
        .isoformat()
        .replace("+00:00", "Z"),
    )
    assert contract_verification_is_fresh(boundary, now=NOW) is True
    assert contract_verification_is_fresh(stale, now=NOW) is False


# --------------------------------------------------------------------------- #
# 4. apply enforces both properties
# --------------------------------------------------------------------------- #


def test_apply_refuses_an_aged_verification():
    configuration = _verified(verified_days_ago=CONTRACT_VERIFICATION_MAX_AGE_DAYS + 5)
    applications = _Applications()
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=applications,
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={
            "providerId": "HYROTRADER",
            "challengeId": "FREE_TRIAL",
            "phaseId": "PHASE_1",
            "accountId": TRIAL_ACCOUNT,
            "expectedRevision": 3,
        },
        headers=_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_CONFIGURATION_CONTRACT_VERIFICATION_STALE"
    assert response.json()["fields"]["maxAgeDays"] == str(
        CONTRACT_VERIFICATION_MAX_AGE_DAYS
    )
    assert applications.records == {}


def test_apply_refuses_a_paid_contract_for_a_trial_account():
    configuration = _verified(challenge_id="CORE")
    applications = _Applications()
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=applications,
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
            "accountId": TRIAL_ACCOUNT,
            "expectedRevision": 3,
        },
        headers=_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_CONFIGURATION_CHALLENGE_ACCOUNT_MISMATCH"
    assert applications.records == {}


def test_apply_accepts_a_fresh_trial_verification(tmp_path):
    configuration = _verified(verified_days_ago=10)
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=applications,
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={
            "providerId": "HYROTRADER",
            "challengeId": "FREE_TRIAL",
            "phaseId": "PHASE_1",
            "accountId": TRIAL_ACCOUNT,
            "expectedRevision": 3,
        },
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    assert response.json()["applied"]["state"] == "APPLIED"
    assert applications.get(configuration.key)["state"] == "APPLIED"


def test_apply_refuses_when_the_registry_cannot_be_read():
    configuration = _verified()
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=None,
        applications=_Applications(),
    )

    import backend.api.account_registry as registry_module

    def boom():
        raise RuntimeError("registry down")

    previous = registry_module.build_default_account_management_service
    registry_module.build_default_account_management_service = boom
    try:
        response = client.post(
            "/api/prop-configuration/configuration/apply",
            json={
                "providerId": "HYROTRADER",
                "challengeId": "FREE_TRIAL",
                "phaseId": "PHASE_1",
                "accountId": TRIAL_ACCOUNT,
                "expectedRevision": 3,
            },
            headers=_headers(),
        )
    finally:
        registry_module.build_default_account_management_service = previous
    assert response.status_code == 503, response.text
    assert response.json()["code"] == "ACCOUNT_REGISTRY_UNAVAILABLE"


# --------------------------------------------------------------------------- #
# 5. The validation record names the identity it was recorded for
# --------------------------------------------------------------------------- #


def test_the_evidence_sidecar_records_identity_and_the_freshness_window(tmp_path):
    import json

    store = PropConfigurationStore(path=tmp_path / "config.json")
    saved = store.save(
        provider_id="HYROTRADER",
        challenge_id="FREE_TRIAL",
        phase_id="PHASE_1",
        account_id=TRIAL_ACCOUNT,
        expected_revision=0,
        contract_rules={},
        user_preferences=default_user_preferences(),
    )
    store.record_official_contract_verification(
        provider_id="HYROTRADER",
        challenge_id="FREE_TRIAL",
        phase_id="PHASE_1",
        account_id=TRIAL_ACCOUNT,
        expected_revision=saved.configuration_revision,
        contract_rules=reference_contract_rules("HYROTRADER", "FREE_TRIAL", "PHASE_1"),
        evidence={
            "sourceKind": "OFFICIAL_DOCUMENT",
            "sourceReference": "https://www.hyrotrader.com/free-trial/",
            "documentSha256": "c" * 64,
            "observedAt": (NOW - timedelta(days=1)).isoformat(),
            "verifiedBy": "operator",
            "confirmation": "RECORD_OFFICIAL_CONTRACT_VERIFICATION",
        },
    )
    record = json.loads(store.evidence_path.read_text(encoding="utf-8"))
    assert record["providerId"] == "HYROTRADER"
    assert record["challengeId"] == "FREE_TRIAL"
    assert record["phaseId"] == "PHASE_1"
    assert record["accountId"] == TRIAL_ACCOUNT
    assert record["verificationMaxAgeDays"] == CONTRACT_VERIFICATION_MAX_AGE_DAYS
    assert record["configurationRevision"] == saved.configuration_revision + 1
    assert record["grantsExecutionAuthority"] is False
    assert record["evidence"]["documentSha256"] == "c" * 64


def test_an_unknown_challenge_is_a_400_not_a_binding_mismatch():
    store = _FakeConfigStore()
    client = _client(
        config_store=store,
        registry=_Registry({TRIAL_ACCOUNT: "FREE_TRIAL"}),
        applications=_Applications(),
    )
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_save_body(challengeId="NOPE"),
        headers=_headers(),
    )
    assert response.status_code == 400, response.text
    assert store.saved == []
