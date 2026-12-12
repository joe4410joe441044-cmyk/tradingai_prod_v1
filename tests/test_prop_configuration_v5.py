"""V5 PROP Challenge configuration authority and persistence tests.

No test starts a runtime, connects to an exchange, or mutates a real PROP
account. Everything is isolated to a temporary store.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.accounts.models import AccountId
from backend.api.prop_configuration import create_prop_configuration_router
from backend.auth.dependencies import require_operator_session
from backend.prop_trading.configuration import (
    CONTRACT_NONE,
    CONTRACT_UNKNOWN,
    ContractVerificationStatus,
    PropConfigurationError,
    RuntimeConnectionStatus,
    default_configuration,
    default_user_preferences,
    normalize_account_id,
    provider_catalog,
    validate_profile,
)
from backend.prop_trading.configuration_store import (
    PropConfigurationConflictError,
    PropConfigurationCorruptError,
    PropConfigurationStore,
)


NOW = datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc)


def store(tmp_path, name="prop_configuration.json") -> PropConfigurationStore:
    clone = [NOW]

    def clock():
        value = clone[0]
        clone[0] = value + timedelta(microseconds=1)
        return value

    return PropConfigurationStore(path=tmp_path / name, timestamp_source=clock)


def save(store, *, provider="HYROTRADER", challenge="CORE", phase="PHASE_1", account="UNLINKED", expected=0, contract=None, preferences=None):
    return store.save(
        provider_id=provider,
        challenge_id=challenge,
        phase_id=phase,
        account_id=account,
        expected_revision=expected,
        contract_rules=contract if contract is not None else {},
        user_preferences=(
            preferences if preferences is not None else default_user_preferences()
        ),
    )


# ---------------------------------------------------------------------------
# Model / catalogue
# ---------------------------------------------------------------------------


def test_catalog_separates_provider_challenge_and_phase():
    catalog = provider_catalog()
    assert [entry["providerId"] for entry in catalog["providers"]] == ["HYROTRADER"]
    hyro = catalog["providers"][0]
    challenge_ids = {entry["challengeId"] for entry in hyro["challenges"]}
    assert challenge_ids == {"CORE", "ONE_STEP", "TWO_STEP", "INSTANT", "FREE_TRIAL"}
    two_step = next(
        entry for entry in hyro["challenges"] if entry["challengeId"] == "TWO_STEP"
    )
    assert two_step["phases"] == ["PHASE_1", "PHASE_2", "FUNDED"]
    instant = next(
        entry for entry in hyro["challenges"] if entry["challengeId"] == "INSTANT"
    )
    assert instant["phases"] == ["FUNDED"]


def test_invalid_provider_challenge_phase_combinations_are_rejected():
    with pytest.raises(PropConfigurationError):
        validate_profile("UNKNOWN", "CORE", "PHASE_1")
    with pytest.raises(PropConfigurationError):
        validate_profile("HYROTRADER", "NOPE", "PHASE_1")
    with pytest.raises(PropConfigurationError):
        validate_profile("HYROTRADER", "INSTANT", "PHASE_1")


def test_reference_contracts_keep_none_unknown_and_zero_distinct():
    core = default_configuration("HYROTRADER", "CORE", "PHASE_1", now=NOW)
    assert core.contract_rules["maximumLossPerTrade"] == CONTRACT_NONE
    assert core.contract_rules["maximumLossLimit"] == "5"
    assert core.contract_rules["profitDistribution"] == "YES"

    instant = default_configuration("HYROTRADER", "INSTANT", "FUNDED", now=NOW)
    assert instant.contract_rules["fundedFromDayOne"] == "YES"
    assert instant.contract_rules["maximumLossLimit"] == CONTRACT_UNKNOWN

    two_step = default_configuration("HYROTRADER", "TWO_STEP", "PHASE_2", now=NOW)
    assert two_step.contract_rules["profitTarget"] == "5"
    assert two_step.contract_rules["minimumTradingDays"] == "4"


def test_contract_rules_and_user_preferences_are_separate():
    configuration = default_configuration("HYROTRADER", "CORE", "PHASE_1", now=NOW)
    assert "riskBudget" in configuration.user_preferences
    assert "riskBudget" not in configuration.contract_rules
    assert "maximumLossLimit" in configuration.contract_rules
    assert "maximumLossLimit" not in configuration.user_preferences
    payload = configuration.to_dict()
    assert payload["contract"]["verificationStatus"] == "UNVERIFIED"
    assert payload["configurationAuthority"]["runtimeEffective"] == "NOT_CONNECTED"


def test_account_identity_is_explicit_and_never_inferred():
    assert normalize_account_id(None) == "UNLINKED"
    assert normalize_account_id("") == "UNLINKED"
    assert normalize_account_id("UNLINKED") == "UNLINKED"
    real = str(AccountId.new())
    assert normalize_account_id(real) == real
    with pytest.raises(PropConfigurationError):
        normalize_account_id("acc_not-a-uuid")
    with pytest.raises(PropConfigurationError):
        normalize_account_id("my-real-account")


# ---------------------------------------------------------------------------
# Store
# ---------------------------------------------------------------------------


def test_save_reload_and_restart_recovery(tmp_path):
    first = store(tmp_path)
    saved = save(first, contract={"profitTarget": "12"})
    assert saved.configuration_revision == 1
    assert saved.configuration_status == "VALIDATED"
    assert saved.contract_rules["profitTarget"] == "12"
    # Reference-only contract facts remain available after an operator edit.
    assert saved.contract_rules["profitSplit"] == "80"
    assert saved.is_contract_verified is False

    restarted = PropConfigurationStore(path=tmp_path / "prop_configuration.json")
    reloaded = restarted.get("HYROTRADER", "CORE", "PHASE_1", "UNLINKED")
    assert reloaded is not None
    assert reloaded.configuration_revision == 1
    assert reloaded.user_preferences == saved.user_preferences


def test_revision_increment_and_conflict_detection(tmp_path):
    current = store(tmp_path)
    save(current)
    updated = save(current, expected=1, contract={"profitTarget": "11"})
    assert updated.configuration_revision == 2
    with pytest.raises(PropConfigurationConflictError) as error:
        save(current, expected=1, contract={"profitTarget": "9"})
    assert error.value.current_revision == 2
    assert current.get("HYROTRADER", "CORE", "PHASE_1", "UNLINKED").contract_rules[
        "profitTarget"
    ] == "11"


def test_account_and_profile_isolation(tmp_path):
    current = store(tmp_path)
    account_a = str(AccountId.new())
    account_b = str(AccountId.new())
    save(current, account=account_a, contract={"profitTarget": "10"})
    save(current, account=account_b, contract={"profitTarget": "20"})
    save(current, challenge="TWO_STEP", phase="PHASE_2", contract={"profitTarget": "5"})
    assert current.get("HYROTRADER", "CORE", "PHASE_1", account_a).contract_rules[
        "profitTarget"
    ] == "10"
    assert current.get("HYROTRADER", "CORE", "PHASE_1", account_b).contract_rules[
        "profitTarget"
    ] == "20"
    assert current.get("HYROTRADER", "TWO_STEP", "PHASE_2", "UNLINKED").contract_rules[
        "profitTarget"
    ] == "5"
    assert set(current.load().accounts()) == {account_a, account_b, "UNLINKED"}
    assert current.load().count == 3


def test_invalid_preferences_and_contract_values_are_rejected(tmp_path):
    current = store(tmp_path)
    bad_preferences = default_user_preferences()
    bad_preferences["budgetProtectionThreshold"] = "10"
    bad_preferences["budgetWarningThreshold"] = "70"
    with pytest.raises(PropConfigurationError):
        save(current, preferences=bad_preferences)
    with pytest.raises(PropConfigurationError):
        save(current, contract={"profitTarget": "not-a-number"})
    with pytest.raises(PropConfigurationError):
        save(current, contract={"unknownContractFact": "1"})


def test_corrupt_store_fails_safe(tmp_path):
    path = tmp_path / "prop_configuration.json"
    path.write_text("{not-json", encoding="utf-8")
    current = PropConfigurationStore(path=path)
    with pytest.raises(PropConfigurationCorruptError):
        current.load()


def test_prop_store_never_touches_normal_mm_file(tmp_path):
    normal = tmp_path / "money_management_config.json"
    normal.write_text('{"sentinel":true}', encoding="utf-8")
    current = store(tmp_path, name="prop_configuration.json")
    save(current)
    assert normal.read_text(encoding="utf-8") == '{"sentinel":true}'
    assert (tmp_path / "prop_configuration.json").exists()


# ---------------------------------------------------------------------------
# HTTP boundary
# ---------------------------------------------------------------------------


def client(tmp_path, *, authenticated: bool = True) -> TestClient:
    app = FastAPI()
    app.include_router(create_prop_configuration_router(store=store(tmp_path)))
    if authenticated:
        app.dependency_overrides[require_operator_session] = lambda: "operator"
    return TestClient(app)


def payload(**overrides):
    body = {
        "providerId": "HYROTRADER",
        "challengeId": "CORE",
        "phaseId": "PHASE_1",
        "accountId": "UNLINKED",
        "expectedRevision": 0,
        "contractRules": {"profitTarget": "10"},
        "userPreferences": default_user_preferences(),
    }
    body.update(overrides)
    return body


def test_read_endpoints(tmp_path):
    api = client(tmp_path)
    providers = api.get("/api/prop-configuration/providers")
    assert providers.status_code == 200
    assert providers.json()["providers"] == ["HYROTRADER"]
    challenges = api.get(
        "/api/prop-configuration/challenges", params={"providerId": "HYROTRADER"}
    )
    assert challenges.json()["challenges"] == [
        "CORE",
        "ONE_STEP",
        "TWO_STEP",
        "INSTANT",
        "FREE_TRIAL",
    ]
    phases = api.get(
        "/api/prop-configuration/phases",
        params={"providerId": "HYROTRADER", "challengeId": "TWO_STEP"},
    )
    assert phases.json()["phases"] == ["PHASE_1", "PHASE_2", "FUNDED"]
    defaulted = api.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
        },
    )
    assert defaulted.status_code == 200
    assert defaulted.json()["configuration"]["configurationStatus"] == "NOT_CONFIGURED"
    status = api.get("/api/prop-configuration/status")
    assert status.status_code == 200
    assert status.json()["runtimeConnection"] == "NOT_CONNECTED"


def test_invalid_read_combinations_are_rejected(tmp_path):
    api = client(tmp_path)
    response = api.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "INSTANT",
            "phaseId": "PHASE_1",
        },
    )
    assert response.status_code == 400
    invalid_account = api.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
            "accountId": "not-an-account",
        },
    )
    assert invalid_account.status_code == 400


def test_write_requires_operator_session(tmp_path):
    api = client(tmp_path, authenticated=False)
    response = api.put("/api/prop-configuration/configuration", json=payload())
    assert response.status_code == 401


def test_write_persists_and_increments_revision(tmp_path):
    shared = store(tmp_path)
    app = FastAPI()
    app.include_router(create_prop_configuration_router(store=shared))
    app.dependency_overrides[require_operator_session] = lambda: "operator"
    api = TestClient(app)

    first = api.put("/api/prop-configuration/configuration", json=payload())
    assert first.status_code == 200
    body = first.json()
    assert body["saved"] is True
    assert body["configuration"]["configurationRevision"] == 1
    authority = body["configuration"]["configurationAuthority"]
    assert authority["runtimeEffective"] == "NOT_CONNECTED"
    assert authority["contractVerified"] is False

    second = api.put(
        "/api/prop-configuration/configuration",
        json=payload(expectedRevision=1, contractRules={"profitTarget": "11"}),
    )
    assert second.status_code == 200
    assert second.json()["configuration"]["configurationRevision"] == 2

    reloaded = api.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
        },
    )
    assert reloaded.json()["configuration"]["configurationRevision"] == 2
    assert reloaded.json()["configuration"]["contractRules"]["profitTarget"] == "11"


def test_write_revision_conflict_returns_409(tmp_path):
    shared = store(tmp_path)
    app = FastAPI()
    app.include_router(create_prop_configuration_router(store=shared))
    app.dependency_overrides[require_operator_session] = lambda: "operator"
    api = TestClient(app)
    assert api.put("/api/prop-configuration/configuration", json=payload()).status_code == 200
    conflict = api.put(
        "/api/prop-configuration/configuration",
        json=payload(expectedRevision=0),
    )
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "PROP_CONFIGURATION_REVISION_CONFLICT"


def test_write_rejects_invalid_provider_challenge_phase_account(tmp_path):
    api = client(tmp_path)
    for override in (
        {"providerId": "NOPE"},
        {"challengeId": "NOPE"},
        {"phaseId": "PHASE_2"},
        {"accountId": "not-an-account"},
    ):
        response = api.put(
            "/api/prop-configuration/configuration", json=payload(**override)
        )
        assert response.status_code == 400, override


def test_write_requires_json_content_type(tmp_path):
    api = client(tmp_path)
    response = api.put(
        "/api/prop-configuration/configuration",
        content="not-json",
        headers={"Content-Type": "text/plain"},
    )
    assert response.status_code == 415
