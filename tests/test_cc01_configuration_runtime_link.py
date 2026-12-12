"""CC01 FIX-R1/R2/R3/R5/R7: configuration-runtime link, staleness and auth.

Everything is offline: temporary stores, a fake registry projection, and a
manager whose engine is a stub.  No provider is contacted, no order is sent.
"""

from __future__ import annotations

import multiprocessing
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.bot_api import router as bot_router
from backend.api.prop_configuration import create_prop_configuration_router
from backend.auth.csrf import CSRF_TOKEN_HEADER
from backend.auth.dependencies import require_csrf, require_operator_session
from backend.bot_manager.bot_manager import BotManager
from backend.prop_trading.configuration import (
    ContractVerificationStatus,
    PropConfiguration,
    PropConfigurationStatus,
    RuntimeConnectionStatus,
    default_user_preferences,
)
from backend.prop_trading.configuration_store import PropConfigurationStore
from backend.prop_trading.prop_runtime_application import (
    ApplicationMutationStatus,
    PropRuntimeApplicationError,
    PropRuntimeApplicationStore,
    contract_sha256,
)
from backend.prop_trading.execution_account_binding import (
    BindingMutationStatus,
    ExecutionAccountBindingStore,
)

ACCOUNT_A = "acc_20000000000040008000000000000002"
NOW = datetime(2026, 12, 12, tzinfo=timezone.utc)
RULES = {"profitTarget": "10"}
PREFERENCES = default_user_preferences()


# --------------------------------------------------------------------------- #
# Fixtures / helpers
# --------------------------------------------------------------------------- #


def _configuration(
    revision: int = 3,
    *,
    account_id: str = "UNLINKED",
    verified: bool = True,
    status: str = PropConfigurationStatus.VALIDATED.value,
) -> PropConfiguration:
    return PropConfiguration(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=account_id,
        configuration_revision=revision,
        configuration_status=status,
        contract_rules=RULES,
        user_preferences=PREFERENCES,
        contract_version="core-v1",
        contract_source="reference",
        contract_verification_status=(
            ContractVerificationStatus.VERIFIED.value
            if verified
            else ContractVerificationStatus.UNVERIFIED.value
        ),
        contract_verified_at="2026-12-01T00:00:00Z" if verified else None,
        contract_effective_date="2026-01-01",
        created_at=NOW,
        updated_at=NOW,
    )


APPLY_ACCOUNT = ACCOUNT_A


def _apply_configuration(revision: int = 3) -> PropConfiguration:
    """FIX-U2: only a formally bound account can adopt a contract.

    ``apply`` refuses an ``UNLINKED`` draft outright, so every test that
    exercises application state (not the draft path) files the contract
    against a registry-issued account.
    """

    return _configuration(revision, account_id=APPLY_ACCOUNT)


def _bound_registry() -> "_Registry":
    return _Registry(known=(APPLY_ACCOUNT,))


class _Registry:
    def __init__(self, known=()) -> None:
        self.known = set(known)

    def detail(self, account_id):
        from backend.accounts.account_management_service import (
            AccountManagementError,
        )

        if account_id not in self.known:
            raise AccountManagementError("ACCOUNT_NOT_FOUND", 404)
        return {"accountId": account_id, "accountType": "PROP"}


class _FakeConfigStore:
    """Minimal store surface used by the router (no persistence)."""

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


def _client(*, config_store, registry=None, applications=None, authenticated=True,
            csrf=True):
    app = FastAPI()
    app.include_router(
        create_prop_configuration_router(
            store=config_store,
            account_service=registry,
            application_store=applications,
        )
    )
    if authenticated:
        app.dependency_overrides[require_operator_session] = lambda: "operator"
    if csrf:
        app.dependency_overrides[require_csrf] = lambda: "fixture"
    return TestClient(app)


def _body(**overrides):
    body = {
        "providerId": "HYROTRADER",
        "challengeId": "CORE",
        "phaseId": "PHASE_1",
        "accountId": "UNLINKED",
        "expectedRevision": 0,
        "contractRules": dict(RULES),
        "userPreferences": dict(PREFERENCES),
    }
    body.update(overrides)
    return body


def _headers():
    return {CSRF_TOKEN_HEADER: "fixture"}


# --------------------------------------------------------------------------- #
# FIX-R3: a linked account must exist in the registry
# --------------------------------------------------------------------------- #


def test_configuration_rejects_an_unknown_account(tmp_path):
    client = _client(
        config_store=PropConfigurationStore(path=tmp_path / "config.json"),
        registry=_Registry(),
    )
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_body(accountId=ACCOUNT_A),
        headers=_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_CONFIGURATION_ACCOUNT_UNKNOWN"


def test_configuration_accepts_a_registered_account(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    client = _client(config_store=store, registry=_Registry({ACCOUNT_A}))
    response = client.put(
        "/api/prop-configuration/configuration",
        json=_body(accountId=ACCOUNT_A),
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    assert response.json()["configuration"]["accountId"] == ACCOUNT_A


def test_configuration_still_accepts_the_unlinked_sentinel(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    client = _client(config_store=store, registry=_Registry())
    response = client.put(
        "/api/prop-configuration/configuration", json=_body(), headers=_headers()
    )
    assert response.status_code == 200, response.text
    assert response.json()["configuration"]["accountId"] == "UNLINKED"


def test_configuration_fails_closed_when_the_registry_is_unreachable(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    client = _client(config_store=store, registry=None)
    # Force the default registry resolver to blow up.
    import backend.api.prop_configuration as module

    def boom():
        raise RuntimeError("registry down")

    original = module.create_prop_configuration_router
    app = FastAPI()
    app.dependency_overrides[require_operator_session] = lambda: "operator"
    router = original(store=store, account_service=None)
    app.include_router(router)
    import backend.api.account_registry as registry_module

    previous = registry_module.build_default_account_management_service
    registry_module.build_default_account_management_service = boom
    try:
        response = TestClient(app).put(
            "/api/prop-configuration/configuration",
            json=_body(accountId=ACCOUNT_A),
        )
    finally:
        registry_module.build_default_account_management_service = previous
    assert response.status_code == 503
    assert response.json()["code"] == "ACCOUNT_REGISTRY_UNAVAILABLE"


def test_get_configuration_reports_account_resolution(tmp_path):
    store = PropConfigurationStore(path=tmp_path / "config.json")
    store.save(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT_A,
        expected_revision=0,
        contract_rules=RULES,
        user_preferences=PREFERENCES,
    )
    client = _client(config_store=store, registry=_Registry({ACCOUNT_A}))
    payload = client.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
            "accountId": ACCOUNT_A,
        },
    ).json()
    assert payload["accountResolution"]["state"] == "RESOLVED"
    assert payload["accountResolution"]["known"] is True

    unknown_client = _client(config_store=store, registry=_Registry())
    unknown = unknown_client.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
            "accountId": ACCOUNT_A,
        },
    ).json()
    assert unknown["accountResolution"]["state"] == "UNKNOWN_ACCOUNT"
    assert unknown["accountResolution"]["known"] is False


# --------------------------------------------------------------------------- #
# FIX-R1: saved != applied
# --------------------------------------------------------------------------- #


def test_saved_configuration_is_not_reported_as_effective():
    configuration = _configuration(revision=3)
    projection = configuration.authority()
    assert projection["saved"] is True
    assert projection["runtimeEffective"] == RuntimeConnectionStatus.NOT_CONNECTED.value


def test_an_applied_matching_revision_is_effective():
    configuration = _configuration(revision=3)
    projection = configuration.authority(
        {"state": "APPLIED", "appliedRevision": 3}
    )
    assert projection["runtimeEffective"] == RuntimeConnectionStatus.APPLIED.value


def test_a_newer_saved_revision_makes_the_application_stale():
    configuration = _configuration(revision=4)
    projection = configuration.authority(
        {"state": "APPLIED", "appliedRevision": 3}
    )
    assert (
        projection["runtimeEffective"]
        == RuntimeConnectionStatus.APPLICATION_STALE.value
    )


def test_an_application_ahead_of_the_saved_revision_is_never_guessed():
    configuration = _configuration(revision=2)
    projection = configuration.authority(
        {"state": "APPLIED", "appliedRevision": 5}
    )
    assert projection["runtimeEffective"] == RuntimeConnectionStatus.UNKNOWN.value


def test_application_store_is_cas_and_idempotent(tmp_path):
    store = PropRuntimeApplicationStore(tmp_path / "application.json")
    digest = contract_sha256(RULES)
    status, record = store.apply(
        configuration_key="k",
        expected_revision=3,
        account_id=ACCOUNT_A,
        contract_sha256_value=digest,
    )
    assert status is ApplicationMutationStatus.APPLIED
    assert record.applied_revision == 3
    replay, again = store.apply(
        configuration_key="k",
        expected_revision=3,
        account_id=ACCOUNT_A,
        contract_sha256_value=digest,
    )
    assert replay is ApplicationMutationStatus.IDEMPOTENT_REPLAY
    assert again.applied_revision == 3
    projection = store.get("k")
    assert projection["state"] == "APPLIED"
    assert projection["grantsAuthority"] is False
    assert store.get("missing")["state"] == "ABSENT"


def test_application_store_rejects_a_tampered_document(tmp_path):
    store = PropRuntimeApplicationStore(tmp_path / "application.json")
    store.apply(
        configuration_key="k",
        expected_revision=1,
        account_id=ACCOUNT_A,
        contract_sha256_value=contract_sha256(RULES),
    )
    store.path.write_text("{}", encoding="utf-8")
    projection = store.get("k")
    assert projection["state"] in {"CORRUPT", "INCOMPATIBLE"}
    with pytest.raises(PropRuntimeApplicationError):
        store.apply(
            configuration_key="k",
            expected_revision=2,
            account_id=ACCOUNT_A,
            contract_sha256_value=contract_sha256(RULES),
        )


def test_apply_endpoint_refuses_an_unverified_contract(tmp_path):
    configuration = _configuration(revision=3, verified=False)
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_Registry(),
        applications=applications,
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={"providerId": "HYROTRADER", "challengeId": "CORE",
              "phaseId": "PHASE_1", "expectedRevision": 3},
        headers=_headers(),
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_CONFIGURATION_CONTRACT_UNVERIFIED"
    assert applications.get(configuration.key)["state"] == "ABSENT"


def test_apply_endpoint_records_a_verified_revision(tmp_path):
    configuration = _apply_configuration(3)
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_bound_registry(),
        applications=applications,
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={"providerId": "HYROTRADER", "challengeId": "CORE",
              "phaseId": "PHASE_1", "expectedRevision": 3},
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mutation"] == "APPLIED"
    assert body["runtimeApplication"]["appliedRevision"] == 3
    assert (
        body["configuration"]["configurationAuthority"]["runtimeEffective"]
        == "APPLIED"
    )
    # The record grants nothing.
    assert body["applied"]["grantsAuthority"] is False


def test_apply_endpoint_rejects_a_stale_expected_revision(tmp_path):
    configuration = _apply_configuration(3)
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_bound_registry(),
        applications=PropRuntimeApplicationStore(tmp_path / "application.json"),
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={"providerId": "HYROTRADER", "challengeId": "CORE",
              "phaseId": "PHASE_1", "expectedRevision": 2},
        headers=_headers(),
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PROP_CONFIGURATION_REVISION_CONFLICT"


def test_apply_endpoint_refuses_while_a_runtime_is_live(tmp_path, monkeypatch):
    """FIX-R1: an applied revision cannot be re-pointed under a live runtime."""

    from backend.prop_trading import hyro_automation_service as service_module

    class _LiveRuntime:
        runtime_bound = True

        def binding_mutation_block(self, manager=None):
            return "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"

    monkeypatch.setattr(
        service_module,
        "get_existing_hyro_automation_service",
        lambda: _LiveRuntime(),
    )
    configuration = _apply_configuration(3)
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_bound_registry(),
        applications=PropRuntimeApplicationStore(tmp_path / "application.json"),
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={"providerId": "HYROTRADER", "challengeId": "CORE",
              "phaseId": "PHASE_1", "expectedRevision": 3},
        headers=_headers(),
    )
    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "PROP_RUNTIME_APPLICATION_RUNTIME_ACTIVE"
    assert body["fields"]["block"] == "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"


def test_get_configuration_projects_the_application(tmp_path):
    configuration = _apply_configuration(3)
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    applications.apply(
        configuration_key=configuration.key,
        expected_revision=3,
        account_id=configuration.account_id,
        contract_sha256_value=contract_sha256(configuration.contract_rules),
    )
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_bound_registry(),
        applications=applications,
    )
    payload = client.get(
        "/api/prop-configuration/configuration",
        params={
            "providerId": "HYROTRADER",
            "challengeId": "CORE",
            "phaseId": "PHASE_1",
        },
    ).json()
    assert payload["configuration"]["configurationAuthority"]["runtimeEffective"] == (
        "APPLIED"
    )
    assert payload["runtimeApplication"]["appliedRevision"] == 3


def test_status_reports_the_derived_runtime_connection(tmp_path):
    """FIX-R1: /status must never emit a literal NOT_CONNECTED."""

    # FIX-U2: the store-wide projection only counts a formally bound contract;
    # an UNLINKED draft is not adoptable, so it is not used here.
    configuration = _apply_configuration(2)
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_bound_registry(),
        applications=applications,
    )
    unapplied = client.get("/api/prop-configuration/status").json()
    assert unapplied["runtimeConnection"] == "NOT_CONNECTED"

    applications.apply(
        configuration_key=configuration.key,
        expected_revision=2,
        account_id=configuration.account_id,
        contract_sha256_value=contract_sha256(configuration.contract_rules),
    )
    assert client.get("/api/prop-configuration/status").json()[
        "runtimeConnection"
    ] == "APPLIED"

    applications.apply(
        configuration_key=configuration.key,
        expected_revision=3,
        account_id=configuration.account_id,
        contract_sha256_value=contract_sha256(configuration.contract_rules),
    )
    assert client.get("/api/prop-configuration/status").json()[
        "runtimeConnection"
    ] == "APPLICATION_STALE"


# --------------------------------------------------------------------------- #
# FIX-R2: MANUAL intent is bound to a configuration revision
# --------------------------------------------------------------------------- #


def _hyro_engine():
    return SimpleNamespace(mode="paper", external_execution_venue="HYRO_MCP")


def test_normal_route_does_not_require_configuration_context():
    manager = BotManager()
    engine = SimpleNamespace(mode="paper", external_execution_venue=None)
    assert manager._manual_trade_configuration_block(engine, {}) is None


def test_hyro_route_without_a_provider_fails_closed():
    manager = BotManager()
    result = manager._manual_trade_configuration_block(_hyro_engine(), {})
    assert result["reason"] == "CONFIGURATION_CONTEXT_UNAVAILABLE"


def test_hyro_route_requires_the_context_fields():
    manager = BotManager()
    manager.set_configuration_authority_provider(
        lambda: {"key": "k", "revision": 2}
    )
    missing = manager._manual_trade_configuration_block(_hyro_engine(), {})
    assert missing["reason"] == "CONFIGURATION_CONTEXT_REQUIRED"
    partial = manager._manual_trade_configuration_block(
        _hyro_engine(), {"expectedConfigurationKey": "k"}
    )
    assert partial["reason"] == "CONFIGURATION_CONTEXT_REQUIRED"


def test_hyro_route_rejects_a_stale_revision():
    manager = BotManager()
    manager.set_configuration_authority_provider(
        lambda: {"key": "k", "revision": 5}
    )
    result = manager._manual_trade_configuration_block(
        _hyro_engine(),
        {"expectedConfigurationKey": "k", "expectedConfigurationRevision": 4},
    )
    assert result["reason"] == "DENY_STALE_CONFIGURATION_REVISION"
    assert result["currentConfigurationRevision"] == 5


def test_hyro_route_rejects_a_different_configuration_key():
    manager = BotManager()
    manager.set_configuration_authority_provider(
        lambda: {"key": "k", "revision": 5}
    )
    result = manager._manual_trade_configuration_block(
        _hyro_engine(),
        {"expectedConfigurationKey": "other", "expectedConfigurationRevision": 5},
    )
    assert result["reason"] == "CONFIGURATION_CONTEXT_MISMATCH"


def test_hyro_route_accepts_a_matching_context():
    manager = BotManager()
    manager.set_configuration_authority_provider(
        lambda: {"key": "k", "revision": 5}
    )
    assert (
        manager._manual_trade_configuration_block(
            _hyro_engine(),
            {"expectedConfigurationKey": "k", "expectedConfigurationRevision": 5},
        )
        is None
    )


def test_manual_trade_is_denied_before_any_send_on_a_stale_context():
    manager = BotManager()
    manager.lifecycle_state = "RUNNING"
    manager.control_authority = "MANUAL"
    manager.config = {"mode": "paper", "dry_run": True}
    manager.engine = _hyro_engine()
    manager.set_configuration_authority_provider(
        lambda: {"key": "k", "revision": 9}
    )
    result = manager.execute_manual_trade(
        {
            "action": "BUY",
            "requestId": "manual-stale-config",
            "expectedMode": "paper",
            "expectedSymbol": "BTCUSDT",
            "expectedControlRevision": manager.control_revision,
            "expectedConfigurationKey": "k",
            "expectedConfigurationRevision": 8,
        }
    )
    assert result["success"] is False
    assert result["denied"] is True
    assert result["reason"] == "DENY_STALE_CONFIGURATION_REVISION"


# --------------------------------------------------------------------------- #
# FIX-R5 / FIX-R7: authentication boundary
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    "path,params",
    [
        ("/api/prop-configuration/providers", {}),
        ("/api/prop-configuration/challenges", {"providerId": "HYROTRADER"}),
        (
            "/api/prop-configuration/phases",
            {"providerId": "HYROTRADER", "challengeId": "CORE"},
        ),
        (
            "/api/prop-configuration/configuration",
            {"providerId": "HYROTRADER", "challengeId": "CORE", "phaseId": "PHASE_1"},
        ),
        ("/api/prop-configuration/status", {}),
    ],
)
def test_configuration_gets_require_an_operator_session(tmp_path, path, params):
    client = _client(
        config_store=PropConfigurationStore(path=tmp_path / "config.json"),
        registry=_bound_registry(),
        authenticated=False,
        csrf=False,
    )
    response = client.get(path, params=params)
    assert response.status_code == 401, response.text


def test_bot_status_requires_an_operator_session():
    app = FastAPI()
    app.include_router(bot_router, prefix="/api/bot")
    client = TestClient(app)
    assert client.get("/api/bot/status").status_code == 401
    assert client.get("/api/bot/manual-trade/preparation").status_code == 401


def test_apply_endpoint_requires_csrf(tmp_path):
    client = _client(
        config_store=_FakeConfigStore(_apply_configuration(3)),
        registry=_bound_registry(),
        applications=PropRuntimeApplicationStore(tmp_path / "application.json"),
        csrf=False,
    )
    response = client.post(
        "/api/prop-configuration/configuration/apply",
        json={"providerId": "HYROTRADER", "challengeId": "CORE",
              "phaseId": "PHASE_1", "expectedRevision": 3},
    )
    assert response.status_code == 403


# --------------------------------------------------------------------------- #
# FIX-R7: cross-process flock on the binding document
# --------------------------------------------------------------------------- #


def _bind_worker(path: str, label: str, ready, start, results):
    store = ExecutionAccountBindingStore(Path(path))
    from backend.accounts.models import (
        AccountType,
        ExecutionMode,
        ExecutionVenue,
        PropPhase,
        PropProgram,
    )

    ready.put(True)
    start.wait()
    status, snapshot = store.bind(
        account_id="acc_2000000000004000800000000000000"
        + ("2" if label == "one" else "3"),
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
        expected_revision=0,
    )
    results.put(status.value)


def test_process_concurrent_bind_has_one_winner(tmp_path):
    ctx = multiprocessing.get_context("spawn")
    ready, start, results = ctx.Queue(), ctx.Event(), ctx.Queue()
    workers = [
        ctx.Process(
            target=_bind_worker,
            args=(str(tmp_path / "binding.json"), label, ready, start, results),
        )
        for label in ("one", "two")
    ]
    for worker in workers:
        worker.start()
    ready.get(timeout=30)
    ready.get(timeout=30)
    start.set()
    values = sorted(results.get(timeout=30) for _ in workers)
    for worker in workers:
        worker.join(30)
        assert worker.exitcode == 0
    assert values == [BindingMutationStatus.REVISION_MISMATCH.value, "SAVED"]
    snapshot = ExecutionAccountBindingStore(tmp_path / "binding.json").read()
    assert snapshot.bound is True
    assert snapshot.binding_revision == 1


# --------------------------------------------------------------------------- #
# FIX-R8: START and configuration apply are one critical section
# --------------------------------------------------------------------------- #


@pytest.fixture
def lease_root(tmp_path, monkeypatch):
    """A configured durable coordination root for the FIX-R8 race tests."""

    root = tmp_path / "hyro_state"
    root.mkdir()
    monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(root))
    monkeypatch.delenv("TRADINGAI_HYRO_RUNTIME_LEASE_PATH", raising=False)
    monkeypatch.delenv("TRADINGAI_HYRO_EXECUTION_BINDING_PATH", raising=False)
    return root


def _apply_request(client):
    return client.post(
        "/api/prop-configuration/configuration/apply",
        json={"providerId": "HYROTRADER", "challengeId": "CORE",
              "phaseId": "PHASE_1", "expectedRevision": 3},
        headers=_headers(),
    )


def test_apply_is_refused_when_another_process_holds_the_lease(
    tmp_path, lease_root, monkeypatch
):
    """A live lease refuses the apply even with no in-process service."""

    from backend.prop_trading import hyro_automation_service as service_module
    from backend.prop_trading.hyro_runtime_coordination import (
        HyroRuntimeLeaseStore,
    )

    monkeypatch.setattr(
        service_module, "get_existing_hyro_automation_service", lambda: None
    )
    HyroRuntimeLeaseStore(lease_root / "hyro_runtime_lease.json").acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-elsewhere",
    )
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(_apply_configuration(3)),
        registry=_bound_registry(),
        applications=applications,
    )
    response = _apply_request(client)
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "PROP_RUNTIME_APPLICATION_RUNTIME_ACTIVE"
    assert body["fields"]["block"] == "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
    # Nothing was promoted.
    assert applications.get(_apply_configuration(3).key)["state"] == "ABSENT"


def test_apply_is_refused_when_the_lease_appears_while_it_waits(
    tmp_path, lease_root, monkeypatch
):
    """A START that wins the lock first is observed by the re-check."""

    from backend.prop_trading import hyro_automation_service as service_module
    from backend.prop_trading import hyro_runtime_coordination as coordination

    monkeypatch.setattr(
        service_module, "get_existing_hyro_automation_service", lambda: None
    )
    lease_store = coordination.HyroRuntimeLeaseStore(
        lease_root / "hyro_runtime_lease.json"
    )
    real_lock = coordination.coordination_lock
    entered: list[str] = []

    from contextlib import contextmanager

    @contextmanager
    def racing_lock(directory, **kwargs):
        with real_lock(directory, **kwargs):
            if not entered:
                entered.append(str(directory))
                # Another process starts a runtime after our first (unlocked)
                # check but before this request inspects the state again.
                lease_store.acquire(
                    account_id=ACCOUNT_A,
                    binding_revision=1,
                    runtime_id="runtime-racing",
                )
            yield

    monkeypatch.setattr(coordination, "coordination_lock", racing_lock)
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(_apply_configuration(3)),
        registry=_bound_registry(),
        applications=applications,
    )
    response = _apply_request(client)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "PROP_RUNTIME_APPLICATION_RUNTIME_ACTIVE"
    assert applications.get(_apply_configuration(3).key)["state"] == "ABSENT"
    assert entered


def test_apply_is_refused_when_the_lease_is_untrusted(tmp_path, lease_root, monkeypatch):
    """A corrupt lease is never read as "no runtime"."""

    from backend.prop_trading import hyro_automation_service as service_module

    monkeypatch.setattr(
        service_module, "get_existing_hyro_automation_service", lambda: None
    )
    (lease_root / "hyro_runtime_lease.json").write_text("{not json", encoding="utf-8")
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(_apply_configuration(3)),
        registry=_bound_registry(),
        applications=applications,
    )
    response = _apply_request(client)
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "PROP_RUNTIME_APPLICATION_RUNTIME_ACTIVE"
    assert body["fields"]["block"] == "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"
    assert applications.get(_apply_configuration(3).key)["state"] == "ABSENT"


def test_apply_decides_under_the_coordination_lock(
    tmp_path, lease_root, monkeypatch
):
    """The block check and the promotion happen while the lock is held."""

    from backend.prop_trading import hyro_automation_service as service_module
    from backend.prop_trading import hyro_runtime_coordination as coordination
    from backend.prop_trading.prop_runtime_application import (
        PropRuntimeApplicationStore as Store,
    )

    monkeypatch.setattr(
        service_module, "get_existing_hyro_automation_service", lambda: None
    )
    state = {"held": False, "write_while_held": None}
    real_lock = coordination.coordination_lock
    real_apply = Store.apply

    from contextlib import contextmanager

    @contextmanager
    def watched_lock(directory, **kwargs):
        with real_lock(directory, **kwargs):
            state["held"] = True
            try:
                yield
            finally:
                state["held"] = False

    def watched_apply(self, **kwargs):
        state["write_while_held"] = state["held"]
        return real_apply(self, **kwargs)

    monkeypatch.setattr(coordination, "coordination_lock", watched_lock)
    monkeypatch.setattr(Store, "apply", watched_apply)
    client = _client(
        config_store=_FakeConfigStore(_apply_configuration(3)),
        registry=_bound_registry(),
        applications=PropRuntimeApplicationStore(tmp_path / "application.json"),
    )
    response = _apply_request(client)
    assert response.status_code == 200, response.text
    assert state["write_while_held"] is True


# --------------------------------------------------------------------------- #
# FIX-U2: an UNLINKED draft is saveable, verifiable and never adoptable
# --------------------------------------------------------------------------- #


def test_unlinked_draft_is_still_saved_and_verified(tmp_path):
    """Saving is deliberately kept: the draft is how a contract is prepared."""

    store = PropConfigurationStore(path=tmp_path / "config.json")
    client = _client(config_store=store, registry=_Registry())
    response = client.put(
        "/api/prop-configuration/configuration", json=_body(), headers=_headers()
    )
    assert response.status_code == 200, response.text
    authority = response.json()["configuration"]["configurationAuthority"]
    assert response.json()["configuration"]["accountId"] == "UNLINKED"
    assert authority["accountBinding"] == "UNLINKED"
    assert authority["saved"] is True
    assert authority["runtimeAdopted"] is False


def test_apply_refuses_an_unlinked_draft(tmp_path):
    """FIX-U2: UNLINKED is never adopted as *the* runtime contract."""

    configuration = _configuration(revision=3)  # account_id defaults to UNLINKED
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    client = _client(
        config_store=_FakeConfigStore(configuration),
        registry=_Registry(),
        applications=applications,
    )
    response = _apply_request(client)
    assert response.status_code == 409, response.text
    body = response.json()
    assert body["code"] == "PROP_CONFIGURATION_UNLINKED_NOT_ADOPTABLE"
    assert body["fields"]["accountId"] == "UNLINKED"
    # Nothing was promoted, so the projection cannot claim application.
    assert applications.get(configuration.key)["state"] == "ABSENT"
    assert (
        configuration.authority(applications.get(configuration.key))[
            "runtimeEffective"
        ]
        == "NOT_CONNECTED"
    )


def test_unlinked_projection_separates_recorded_from_adopted():
    """A pre-existing UNLINKED application record is reported, not obeyed."""

    configuration = _configuration(revision=3)  # UNLINKED
    record = {"state": "APPLIED", "appliedRevision": 3}
    authority = configuration.authority(record)
    assert authority["runtimeEffective"] == "APPLIED"
    assert authority["runtimeAdopted"] is False
    assert authority["accountBinding"] == "UNLINKED"
    assert authority["executed"] == "NOT_CONNECTED"

    bound = _apply_configuration(3)
    bound_authority = bound.authority({"state": "APPLIED", "appliedRevision": 3})
    assert bound_authority["runtimeEffective"] == "APPLIED"
    assert bound_authority["runtimeAdopted"] is True
    assert bound_authority["accountBinding"] == "BOUND"


def test_an_unlinked_application_record_cannot_disarm_a_bound_contract():
    """FIX-U2: a leftover draft records is skipped, not counted."""

    from backend.prop_trading.prop_runtime_authority import (
        resolve_governing_configuration,
    )

    bound = _apply_configuration(4)
    draft = _configuration(revision=2)  # UNLINKED
    configurations = {bound.key: bound, draft.key: draft}
    applied = {
        bound.key: {"state": "APPLIED", "appliedRevision": 4},
        draft.key: {"state": "APPLIED", "appliedRevision": 2},
    }
    assert resolve_governing_configuration(configurations, applied) == {
        "key": bound.key,
        "revision": 4,
    }

    # On its own the draft still governs nothing.
    assert (
        resolve_governing_configuration(
            {draft.key: draft}, {draft.key: applied[draft.key]}
        )
        is None
    )


def test_two_bound_accounts_stay_ambiguous_and_never_select_one():
    from backend.prop_trading.prop_runtime_authority import (
        resolve_governing_configuration,
    )

    other = "acc_20000000000040008000000000000009"
    first = _apply_configuration(4)
    second = _configuration(5, account_id=other)
    configurations = {first.key: first, second.key: second}
    applied = {
        first.key: {"state": "APPLIED", "appliedRevision": 4},
        second.key: {"state": "APPLIED", "appliedRevision": 5},
    }
    assert resolve_governing_configuration(configurations, applied) is None

    configurations.pop(second.key)
    applied.pop(second.key)
    assert resolve_governing_configuration(configurations, applied) == {
        "key": first.key,
        "revision": 4,
    }


def test_a_key_without_an_account_segment_never_governs():
    from backend.prop_trading.prop_runtime_authority import (
        resolve_governing_configuration,
    )

    configuration = _apply_configuration(4)
    key = "HYROTRADER|CORE|PHASE_1"
    object.__setattr__(configuration, "account_id", ACCOUNT_A)
    assert (
        resolve_governing_configuration(
            {key: configuration},
            {key: {"state": "APPLIED", "appliedRevision": 4}},
        )
        is None
    )


def test_hyro_route_rejects_an_unlinked_governing_key():
    """BOT and MANUAL answer the same draft the same way."""

    manager = BotManager()
    manager.set_configuration_authority_provider(
        lambda: {"key": "HYROTRADER|CORE|PHASE_1|UNLINKED", "revision": 5}
    )
    result = manager._manual_trade_configuration_block(
        _hyro_engine(),
        {
            "expectedConfigurationKey": "HYROTRADER|CORE|PHASE_1|UNLINKED",
            "expectedConfigurationRevision": 5,
        },
    )
    assert result["reason"] == "CONFIGURATION_CONTEXT_UNAVAILABLE"


def test_the_wired_provider_ignores_a_legacy_unlinked_application_record(tmp_path):
    """FIX-U2 end to end: the provider main.py wires skips the draft.

    A record may already be on disk from before this fix.  It is neither
    deleted nor obeyed: the bound contract is still the single governing
    configuration, which is what keeps START working.
    """

    from backend.prop_trading.prop_runtime_authority import (
        build_configuration_authority_provider,
    )

    configurations = PropConfigurationStore(path=tmp_path / "config.json")
    applications = PropRuntimeApplicationStore(tmp_path / "application.json")
    evidence = {
        "sourceKind": "OFFICIAL_DOCUMENT",
        "sourceReference": "https://hyrotrader.example/rules/CORE",
        "documentSha256": "b" * 64,
        "observedAt": "2026-12-11T00:00:00+00:00",
        "verifiedBy": "fixture-operator",
        "confirmation": "RECORD_OFFICIAL_CONTRACT_VERIFICATION",
    }

    def verified(account_id: str) -> PropConfiguration:
        saved = configurations.save(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=account_id,
            expected_revision=0,
            contract_rules=dict(RULES),
            user_preferences=dict(PREFERENCES),
        )
        return configurations.record_official_contract_verification(
            provider_id="HYROTRADER",
            challenge_id="CORE",
            phase_id="PHASE_1",
            account_id=account_id,
            expected_revision=saved.configuration_revision,
            contract_rules=dict(RULES),
            evidence=evidence,
        )

    bound = verified(ACCOUNT_A)
    draft = verified("UNLINKED")
    for configuration in (bound, draft):
        applications.apply(
            configuration_key=configuration.key,
            expected_revision=configuration.configuration_revision,
            account_id=configuration.account_id,
            contract_sha256_value=contract_sha256(configuration.contract_rules),
        )

    provider = build_configuration_authority_provider(
        configuration_store=configurations, application_store=applications
    )
    assert provider() == {"key": bound.key, "revision": bound.configuration_revision}

    # With only the draft applied, nothing governs.
    draft_only = PropRuntimeApplicationStore(tmp_path / "draft_only.json")
    draft_only.apply(
        configuration_key=draft.key,
        expected_revision=draft.configuration_revision,
        account_id=draft.account_id,
        contract_sha256_value=contract_sha256(draft.contract_rules),
    )
    draft_provider = build_configuration_authority_provider(
        configuration_store=configurations, application_store=draft_only
    )
    assert draft_provider() is None
