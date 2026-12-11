"""CC01 targeted tests: explicit Hyro execution-account binding.

Everything is offline.  The registry, the binding document and the API all run
against ``tmp_path``.  No provider is contacted, no credential is read, and no
order is ever attempted.
"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.accounts.account_management_service import AccountManagementService
from backend.accounts.models import (
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.accounts.registry_store import AccountRegistryStore, DurableAccountRegistry
from backend.api.execution_binding import create_execution_binding_router
from backend.auth.csrf import CSRF_TOKEN_HEADER
from backend.auth.dependencies import require_csrf, require_operator_session
from backend.prop_trading.execution_account_binding import (
    BINDING_PATH_ENV,
    BindingMutationStatus,
    BindingState,
    ExecutionAccountBinding,
    ExecutionAccountBindingError,
    ExecutionAccountBindingStore,
    registry_eligibility,
    resolve_binding_path,
    resolve_store,
    unconfigured_snapshot,
)

LEGACY_ACCOUNT_ID = "acc_20000000000040008000000000000002"

FREE_TRIAL = {
    "registration_request_id": "reg-cc01-free-1",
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
        "binding_key": "cc01-ext-free-1",
    },
}


def _state_root(tmp_path: Path) -> Path:
    root = tmp_path / "hyro-state"
    root.mkdir(mode=0o700, exist_ok=True)
    return root


def _store(tmp_path: Path) -> ExecutionAccountBindingStore:
    return ExecutionAccountBindingStore(_state_root(tmp_path) / "binding.json")


def _bind(store, **overrides):
    values = {
        "account_id": LEGACY_ACCOUNT_ID,
        "account_type": AccountType.PROP,
        "execution_mode": ExecutionMode.EXTERNAL_SIMULATION,
        "execution_venue": ExecutionVenue.HYRO_MCP,
        "prop_program": PropProgram.HYROTRADER,
        "prop_phase": PropPhase.FREE_TRIAL,
        "expected_revision": 0,
    }
    values.update(overrides)
    return store.bind(**values)


# --------------------------------------------------------------------------- #
# Document durability
# --------------------------------------------------------------------------- #

def test_absent_store_is_unbound_and_creates_nothing(tmp_path):
    store = _store(tmp_path)
    snapshot = store.read()
    assert snapshot.state is BindingState.ABSENT
    assert snapshot.bound is False
    assert snapshot.binding_revision == 0
    assert not store.path.exists()


def test_bind_persists_with_owner_only_permissions(tmp_path):
    store = _store(tmp_path)
    status, snapshot = _bind(store)
    assert status is BindingMutationStatus.SAVED
    assert snapshot.state is BindingState.BOUND
    assert snapshot.binding.account_id == LEGACY_ACCOUNT_ID
    assert snapshot.binding_revision == 1
    info = os.stat(store.path)
    assert stat.S_IMODE(info.st_mode) == 0o600
    directory_mode = stat.S_IMODE(os.stat(store.path.parent).st_mode)
    assert directory_mode == 0o700
    # A previous snapshot is kept for forensics; it is not the live document.
    assert store.previous_path.exists()


def test_document_is_digest_sealed(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    envelope = json.loads(store.path.read_text(encoding="utf-8"))
    assert envelope["digestAlgorithm"] == "SHA256"
    assert len(envelope["payloadSha256"]) == 64


def test_tampered_document_is_corrupt_not_bound(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    envelope = json.loads(store.path.read_text(encoding="utf-8"))
    envelope["payload"]["propPhase"] = "CHALLENGE"
    store.path.write_text(json.dumps(envelope), encoding="utf-8")
    snapshot = store.read()
    assert snapshot.state is BindingState.CORRUPT
    assert snapshot.bound is False
    with pytest.raises(ExecutionAccountBindingError):
        _bind(store, expected_revision=1)


def test_loose_permissions_are_unsafe(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    os.chmod(store.path, 0o644)
    snapshot = store.read()
    assert snapshot.state is BindingState.UNSAFE
    assert snapshot.detail == "BINDING_PERMISSIONS_UNSAFE"


def test_symlinked_document_is_unsafe(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    target = tmp_path / "elsewhere.json"
    target.write_bytes(store.path.read_bytes())
    store.path.unlink()
    store.path.symlink_to(target)
    snapshot = store.read()
    assert snapshot.state is BindingState.UNSAFE
    assert snapshot.detail == "BINDING_NOT_REGULAR_FILE"


def test_missing_parent_directory_is_refused(tmp_path):
    store = ExecutionAccountBindingStore(tmp_path / "not-created" / "binding.json")
    with pytest.raises(ExecutionAccountBindingError) as exc_info:
        _bind(store)
    assert exc_info.value.safe_code == "BINDING_DIRECTORY_UNAVAILABLE"


# --------------------------------------------------------------------------- #
# Revision discipline
# --------------------------------------------------------------------------- #

def test_revision_cas_rejects_a_stale_bind(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    status, snapshot = _bind(store, prop_phase=PropPhase.CHALLENGE, expected_revision=0)
    assert status is BindingMutationStatus.REVISION_MISMATCH
    assert snapshot.binding.prop_phase is PropPhase.FREE_TRIAL
    assert snapshot.binding_revision == 1


def test_same_binding_is_an_idempotent_replay(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    status, snapshot = _bind(store, expected_revision=1)
    assert status is BindingMutationStatus.IDEMPOTENT_REPLAY
    assert snapshot.binding_revision == 1


def test_rebinding_increments_the_revision(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    status, snapshot = _bind(store, prop_phase=PropPhase.CHALLENGE, expected_revision=1)
    assert status is BindingMutationStatus.SAVED
    assert snapshot.binding_revision == 2
    assert snapshot.binding.prop_phase is PropPhase.CHALLENGE


def test_clear_is_monotonic_and_stale_clear_conflicts(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    status, snapshot = store.clear(expected_revision=1)
    assert status is BindingMutationStatus.SAVED
    assert snapshot.state is BindingState.CLEARED
    assert snapshot.binding_revision == 2
    assert snapshot.bound is False
    assert snapshot.cleared_at

    stale, _ = store.clear(expected_revision=1)
    assert stale is BindingMutationStatus.REVISION_MISMATCH

    replay, again = store.clear(expected_revision=2)
    assert replay is BindingMutationStatus.IDEMPOTENT_REPLAY
    assert again.binding_revision == 2


def test_two_store_instances_cannot_both_win_the_cas(tmp_path):
    """flock between two open file descriptions, not just one RLock."""

    import threading

    path = _state_root(tmp_path) / "binding.json"
    first = ExecutionAccountBindingStore(path)
    second = ExecutionAccountBindingStore(path)
    results = []
    barrier = threading.Barrier(2)

    def attempt(store):
        barrier.wait()
        try:
            status, _snapshot = _bind(store, expected_revision=0)
        except ExecutionAccountBindingError as error:
            results.append(error.safe_code)
            return
        results.append(status.value)

    threads = [
        threading.Thread(target=attempt, args=(first,)),
        threading.Thread(target=attempt, args=(second,)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count("SAVED") == 1
    assert results.count("REVISION_MISMATCH") == 1
    final = ExecutionAccountBindingStore(path).read()
    assert final.binding_revision == 1


def test_stale_bind_cannot_resurrect_a_cleared_account(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    store.clear(expected_revision=1)
    status, snapshot = _bind(store, expected_revision=1)
    assert status is BindingMutationStatus.REVISION_MISMATCH
    assert snapshot.state is BindingState.CLEARED


# --------------------------------------------------------------------------- #
# Identity rules
# --------------------------------------------------------------------------- #

def test_a_normal_account_cannot_be_bound(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ExecutionAccountBindingError) as exc_info:
        _bind(store, account_type=AccountType.NORMAL)
    assert exc_info.value.safe_code == "BINDING_ACCOUNT_NOT_PROP"
    assert not store.path.exists()


def test_a_non_hyro_venue_cannot_be_bound(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ExecutionAccountBindingError) as exc_info:
        _bind(store, execution_venue=ExecutionVenue.KUCOIN_FUTURES)
    assert exc_info.value.safe_code == "BINDING_VENUE_INVALID"


def test_a_live_mode_cannot_be_bound(tmp_path):
    store = _store(tmp_path)
    with pytest.raises(ExecutionAccountBindingError) as exc_info:
        _bind(store, execution_mode=ExecutionMode.LIVE)
    assert exc_info.value.safe_code == "BINDING_MODE_INVALID"


def test_identity_projection_is_prop_external_simulation(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    identity = store.read().binding.identity()
    assert identity.account_type is AccountType.PROP
    assert identity.execution_mode is ExecutionMode.EXTERNAL_SIMULATION
    assert identity.execution_venue is ExecutionVenue.HYRO_MCP
    assert identity.prop_program is PropProgram.HYROTRADER


def test_binding_never_reports_authority(tmp_path):
    store = _store(tmp_path)
    _bind(store)
    payload = store.read().to_dict()
    assert payload["grantsAuthority"] is False
    assert payload["displaySelectionBound"] is False


# --------------------------------------------------------------------------- #
# Path resolution
# --------------------------------------------------------------------------- #

def test_unconfigured_path_is_unconfigured(tmp_path, monkeypatch):
    monkeypatch.delenv(BINDING_PATH_ENV, raising=False)
    monkeypatch.delenv("TRADINGAI_HYRO_STATE_DIR", raising=False)
    assert resolve_binding_path() is None
    assert resolve_store() is None
    payload = unconfigured_snapshot().to_dict()
    assert payload["state"] == "UNCONFIGURED"
    assert payload["bound"] is False


def test_relative_env_value_is_ignored(tmp_path, monkeypatch):
    monkeypatch.delenv("TRADINGAI_HYRO_STATE_DIR", raising=False)
    monkeypatch.setenv(BINDING_PATH_ENV, "relative/binding.json")
    assert resolve_binding_path() is None


def test_absolute_env_value_wins(tmp_path, monkeypatch):
    target = tmp_path / "explicit" / "binding.json"
    monkeypatch.setenv(BINDING_PATH_ENV, str(target))
    assert resolve_binding_path() == target


def test_configured_state_root_supplies_the_default_path(tmp_path, monkeypatch):
    monkeypatch.delenv(BINDING_PATH_ENV, raising=False)
    root = _state_root(tmp_path)
    monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(root))
    assert resolve_binding_path() == root / "hyro_execution_account_binding.json"


# --------------------------------------------------------------------------- #
# Registry cross-check
# --------------------------------------------------------------------------- #

def _binding() -> ExecutionAccountBinding:
    return ExecutionAccountBinding(
        account_id=LEGACY_ACCOUNT_ID,
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
        binding_revision=1,
        bound_at="2026-12-12T00:00:00Z",
    )


def _projection(**overrides):
    payload = {
        "accountType": "PROP",
        "executionVenue": "HYRO_MCP",
        "lifecycleState": "REGISTERED",
        "program": "HYROTRADER",
        "phase": "FREE_TRIAL",
    }
    payload.update(overrides)
    return payload


def test_eligibility_accepts_a_matching_record():
    assert registry_eligibility(_binding(), _projection()) is None


@pytest.mark.parametrize(
    "override,expected",
    [
        ({"accountType": "NORMAL"}, "HYRO_EXECUTION_ACCOUNT_NOT_PROP"),
        ({"executionVenue": "KUCOIN_FUTURES"}, "HYRO_EXECUTION_VENUE_MISMATCH"),
        ({"lifecycleState": "RETIRED"}, "HYRO_EXECUTION_ACCOUNT_INACTIVE"),
        ({"lifecycleState": "DISABLED"}, "HYRO_EXECUTION_ACCOUNT_INACTIVE"),
        ({"program": "OTHER"}, "HYRO_EXECUTION_ACCOUNT_PROGRAM_MISMATCH"),
        ({"phase": "CHALLENGE"}, "HYRO_EXECUTION_ACCOUNT_PHASE_MISMATCH"),
    ],
)
def test_eligibility_blocks_every_mismatch(override, expected):
    assert registry_eligibility(_binding(), _projection(**override)) == expected


# --------------------------------------------------------------------------- #
# HTTP boundary
# --------------------------------------------------------------------------- #

def _service(tmp_path: Path) -> AccountManagementService:
    (tmp_path / "registry").mkdir(mode=0o700, exist_ok=True)
    registry = DurableAccountRegistry(AccountRegistryStore(tmp_path / "registry"))
    return AccountManagementService(registry)


def _app(tmp_path: Path, *, store=None, service=None) -> FastAPI:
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

    subject.dependency_overrides[require_operator_session] = lambda: "operator"
    subject.dependency_overrides[require_csrf] = lambda: "csrf"
    subject.include_router(
        create_execution_binding_router(
            store=store if store is not None else _store(tmp_path),
            account_service=service if service is not None else _service(tmp_path),
        )
    )
    return subject


def _headers() -> dict:
    return {CSRF_TOKEN_HEADER: "fixture"}


def test_http_reports_unbound_then_bound(tmp_path):
    service = _service(tmp_path)
    registered = service.register(FREE_TRIAL)
    account_id = registered["identity"]["account_id"]
    client = TestClient(_app(tmp_path, service=service))

    initial = client.get("/api/prop-accounts/execution-binding")
    assert initial.status_code == 200
    assert initial.json()["binding"]["bound"] is False
    assert initial.json()["binding"]["grantsAuthority"] is False

    bound = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": account_id, "expectedRevision": 0},
        headers=_headers(),
    )
    assert bound.status_code == 200, bound.text
    payload = bound.json()["binding"]
    assert payload["bound"] is True
    assert payload["accountId"] == account_id
    assert payload["eligibility"]["state"] == "READY"


def test_http_rejects_a_normal_account(tmp_path):
    service = _service(tmp_path)
    normal = {
        "registration_request_id": "reg-cc01-normal-1",
        "account_type": "NORMAL",
        "execution_mode": "PAPER",
        "execution_venue": "INTERNAL_PAPER",
        "display_label": "Normal paper",
    }
    account_id = service.register(normal)["identity"]["account_id"]
    client = TestClient(_app(tmp_path, service=service))
    response = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": account_id, "expectedRevision": 0},
        headers=_headers(),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "HYRO_EXECUTION_ACCOUNT_NOT_PROP"


def test_http_rejects_an_unknown_account(tmp_path):
    client = TestClient(_app(tmp_path))
    response = client.post(
        "/api/prop-accounts/execution-binding",
        json={
            "accountId": "acc_00000000000040008000000000000009",
            "expectedRevision": 0,
        },
        headers=_headers(),
    )
    assert response.status_code in {404, 409}
    assert response.json()["ok"] is False


def test_http_revision_conflict_is_409(tmp_path):
    service = _service(tmp_path)
    account_id = service.register(FREE_TRIAL)["identity"]["account_id"]
    client = TestClient(_app(tmp_path, service=service))
    first = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": account_id, "expectedRevision": 0},
        headers=_headers(),
    )
    assert first.status_code == 200
    stale = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": account_id, "expectedRevision": 0},
        headers=_headers(),
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "HYRO_EXECUTION_BINDING_REVISION_CONFLICT"


def test_http_unconfigured_store_fails_closed(tmp_path, monkeypatch):
    monkeypatch.delenv(BINDING_PATH_ENV, raising=False)
    monkeypatch.delenv("TRADINGAI_HYRO_STATE_DIR", raising=False)
    unconfigured = FastAPI()
    unconfigured.dependency_overrides[require_operator_session] = lambda: "operator"
    unconfigured.dependency_overrides[require_csrf] = lambda: "csrf"
    unconfigured.include_router(
        create_execution_binding_router(store=None, account_service=_service(tmp_path))
    )
    client = TestClient(unconfigured)
    response = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": LEGACY_ACCOUNT_ID, "expectedRevision": 0},
        headers=_headers(),
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "HYRO_EXECUTION_BINDING_UNCONFIGURED"

    read = client.get("/api/prop-accounts/execution-binding")
    assert read.status_code == 200
    assert read.json()["binding"]["state"] == "UNCONFIGURED"


def test_http_clear_returns_the_cleared_revision(tmp_path):
    service = _service(tmp_path)
    account_id = service.register(FREE_TRIAL)["identity"]["account_id"]
    client = TestClient(_app(tmp_path, service=service))
    client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": account_id, "expectedRevision": 0},
        headers=_headers(),
    )
    cleared = client.post(
        "/api/prop-accounts/execution-binding/clear",
        json={"expectedRevision": 1},
        headers=_headers(),
    )
    assert cleared.status_code == 200, cleared.text
    payload = cleared.json()["binding"]
    assert payload["state"] == "CLEARED"
    assert payload["bindingRevision"] == 2
    assert payload["bound"] is False


def test_http_requires_json_content_type(tmp_path):
    client = TestClient(_app(tmp_path))
    response = client.post(
        "/api/prop-accounts/execution-binding",
        content=b"not-json",
        headers={**_headers(), "content-type": "text/plain"},
    )
    assert response.status_code == 400


# --------------------------------------------------------------------------- #
# Automation service integration
# --------------------------------------------------------------------------- #

def _automation_service(tmp_path, *, configured: bool, monkeypatch):
    from backend.execution.hyro_mcp_trading_adapter import HyroTradingConfig
    from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal
    from backend.prop_trading.hyro_automation_service import HyroAutomationService

    journal = HyroExecutionJournal(_state_root(tmp_path) / "hyro_execution")
    if configured:
        monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(_state_root(tmp_path)))
    else:
        monkeypatch.delenv("TRADINGAI_HYRO_STATE_DIR", raising=False)
    monkeypatch.delenv(BINDING_PATH_ENV, raising=False)
    return HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", "trial-cc01"),
        journal=journal,
    )


def test_service_start_refuses_an_unbound_route(tmp_path, monkeypatch):
    from backend.execution.hyro_mcp_trading_adapter import HyroTradingError

    service = _automation_service(tmp_path, configured=True, monkeypatch=monkeypatch)
    assert service.status()["executionAccountResolved"] is False
    assert service.status()["executionAccountSource"] == "ABSENT"
    with pytest.raises(HyroTradingError) as exc_info:
        service.start(manager=object())
    assert exc_info.value.safe_code == "HYRO_EXECUTION_ACCOUNT_UNBOUND"


def test_service_start_resolves_the_bound_account(tmp_path, monkeypatch):
    service = _automation_service(tmp_path, configured=True, monkeypatch=monkeypatch)
    _bind(resolve_store())
    status = service.status()
    assert status["executionAccountResolved"] is True
    assert status["executionAccountSource"] == "EXPLICIT_BINDING"
    assert status["executionAccountId"] == LEGACY_ACCOUNT_ID
    assert status["executionBinding"]["bound"] is True
    assert status["executionBinding"]["grantsAuthority"] is False


def test_service_reports_legacy_source_only_without_a_durable_root(tmp_path, monkeypatch):
    service = _automation_service(tmp_path, configured=False, monkeypatch=monkeypatch)
    status = service.status()
    assert status["executionAccountSource"] == "LEGACY_DEFAULT"
    assert status["executionBinding"]["state"] == "UNCONFIGURED"


def test_service_readiness_reports_the_binding_block(tmp_path, monkeypatch):
    service = _automation_service(tmp_path, configured=True, monkeypatch=monkeypatch)
    readiness = service.manual_entry_readiness()
    codes = {check["name"]: check["code"] for check in readiness["checks"]}
    assert codes["accountIdentity"] == "HYRO_EXECUTION_ACCOUNT_UNBOUND"
    assert readiness["available"] is False
    assert readiness["grantsAuthority"] is False
