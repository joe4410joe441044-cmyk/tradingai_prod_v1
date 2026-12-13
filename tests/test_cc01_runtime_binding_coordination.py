"""CC01 FIX-R4 / FIX-R6: runtime lease, binding gate and reader contract.

Everything runs against ``tmp_path``.  No provider is contacted, no credential
is read, and no real order is attempted: the only transport is an in-memory
fake whose calls are counted.

The defect under test (CC01-M7) is a display/execution divergence: a binding
document could be rewritten while the route kept executing against the identity
captured at START, so ``status`` described an account that was not receiving
orders.  The fix is threefold and each part is asserted here:

1. a durable runtime lease makes "is a runtime live, and which account did it
   capture" answerable across processes;
2. a binding mutation is a whitelist decision -- stopped *and* unbound only;
3. the send boundary re-checks the capture and refuses before the journal
   marker, so a blocked entry leaves no durable residue.
"""

from __future__ import annotations

import pytest

pytest.importorskip(
    "backend.prop_trading.hyro_automation_service",
    reason="Hyro execution authority is excluded from this release (DC-PRES)",
)

import multiprocessing
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.accounts.models import (
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.api.execution_binding import create_execution_binding_router
from backend.auth.csrf import CSRF_TOKEN_HEADER
from backend.auth.dependencies import require_csrf, require_operator_session
from backend.execution.adapter_contracts import AdapterCapabilities, CapabilityState
from backend.execution.hyro_mcp_trading_adapter import (
    HyroFillState,
    HyroOrderResult,
    HyroOrderState,
    HyroRuntimeState,
    HyroStrategyOrder,
    HyroTradingConfig,
    HyroTradingError,
)
from backend.prop_trading.configuration import UNLINKED_ACCOUNT_ID
from backend.prop_trading.execution_account_binding import (
    BINDING_PATH_ENV,
    BindingState,
    ExecutionAccountBindingStore,
    resolve_store,
)
from backend.prop_trading.hyro_automation_service import HyroAutomationService
from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal
from backend.prop_trading.hyro_runtime_coordination import (
    LEASE_FILE_NAME,
    LEASE_PATH_ENV,
    HyroRuntimeLeaseStore,
    RuntimeLeaseError,
    RuntimeLeaseSnapshot,
    RuntimeLeaseState,
    binding_mutation_block,
    coordination_lock,
)
from backend.prop_trading.hyro_venue_reader import (
    FILL_CONTRACT_UNCONFIRMED,
    READ_PARTIAL,
    VENUE_ID_UNCONFIRMED,
    validate_observation,
)
from backend.runtime.governance_runtime import EMERGENCY_READY, governance_state

ACCOUNT_A = "acc_20000000000040008000000000000002"
ACCOUNT_B = "acc_20000000000040008000000000000003"
TRIAL = "trial-cc01-r4"


# --------------------------------------------------------------------------- #
# Fixtures
# --------------------------------------------------------------------------- #


@pytest.fixture()
def state_root(tmp_path, monkeypatch) -> Path:
    root = tmp_path / "hyro-state"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(root))
    monkeypatch.delenv(BINDING_PATH_ENV, raising=False)
    monkeypatch.delenv(LEASE_PATH_ENV, raising=False)
    return root


@pytest.fixture(autouse=True)
def _governance():
    previous = dict(governance_state)
    governance_state["emergency_state"] = EMERGENCY_READY
    governance_state["emergency_stop"] = False
    governance_state["execution_enabled"] = False
    yield
    governance_state.clear()
    governance_state.update(previous)


def confirmed_capabilities() -> AdapterCapabilities:
    return AdapterCapabilities(
        account_read=CapabilityState.SUPPORTED,
        positions_read=CapabilityState.SUPPORTED,
        orders_read=CapabilityState.SUPPORTED,
        fills_read=CapabilityState.SUPPORTED,
        order_submit=CapabilityState.SUPPORTED,
        order_cancel=CapabilityState.SUPPORTED,
        reduce_only=CapabilityState.SUPPORTED,
        stop_order=CapabilityState.SUPPORTED,
        client_order_id_lookup=CapabilityState.SUPPORTED,
        idempotent_submit=CapabilityState.SUPPORTED,
        instrument_rules=CapabilityState.SUPPORTED,
        server_time=CapabilityState.SUPPORTED,
        rule_snapshot_read=CapabilityState.SUPPORTED,
    )


def _bind(
    account_id: str = ACCOUNT_A,
    *,
    expected_revision: int = 0,
    phase: PropPhase = PropPhase.FREE_TRIAL,
):
    store = resolve_store()
    return store.bind(
        account_id=account_id,
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=phase,
        expected_revision=expected_revision,
    )


class FakeMcpAdapter:
    """Minimal stand-in for the MCP transport; counts, never connects."""

    def __init__(self) -> None:
        self.state = HyroRuntimeState.STOPPED
        self.orders: list[HyroStrategyOrder] = []

    def start(self):
        self.state = HyroRuntimeState.RUNNING
        return self.status()

    def stop(self):
        self.state = HyroRuntimeState.STOPPED
        return self.status()

    def status(self):
        return {
            "runtimeState": self.state.value,
            "entryAllowed": self.state is HyroRuntimeState.RUNNING,
        }

    def submit_strategy_order(self, order: HyroStrategyOrder):
        self.orders.append(order)
        return HyroOrderResult(
            client_order_id=order.client_order_id,
            state=HyroOrderState.SUBMITTED,
            safe_code="OK",
            observed_at=datetime.now(timezone.utc),
            order_accepted=True,
            venue_order_id="venue-fixture-1",
            fill_state=HyroFillState.UNKNOWN,
        )


class FakeManager:
    def __init__(self) -> None:
        self.lifecycle_state = "RUNNING"
        self.loop_state = "STOPPED"
        self.control_authority = "MANUAL"
        self.engine = SimpleNamespace(mode="paper", symbol="BTCUSDT")
        self.execution_enabled = False

    def start_loop(self):
        self.loop_state = "RUNNING"
        return {"success": True}

    def stop_loop(self):
        self.loop_state = "STOPPED"
        return {"success": True}

    def set_execution_enabled(self, value):
        self.execution_enabled = value
        return {"success": True}

    def set_execution_control(self, authority, expected_revision=None):
        self.control_authority = authority
        return {"success": True}


def _service(
    root: Path,
    *,
    configuration_account: str = ACCOUNT_A,
    configuration_revision: int = 1,
) -> tuple[HyroAutomationService, FakeMcpAdapter]:
    adapter = FakeMcpAdapter()
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        adapter=adapter,
        capabilities=confirmed_capabilities(),
        journal=HyroExecutionJournal(root / "hyro_execution"),
        # FIX-U1: a runtime cannot arm without a governing configuration, so
        # every helper that expects a successful START wires one.  Tests that
        # exercise the refusal clear the provider instead.
        configuration_authority=lambda: {
            "key": f"HYROTRADER|CORE|PHASE_1|{configuration_account}",
            "revision": configuration_revision,
        },
    )
    return service, adapter


# --------------------------------------------------------------------------- #
# 1. Durable runtime lease
# --------------------------------------------------------------------------- #


def test_absent_lease_is_reported_as_absent(state_root):
    store = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    snapshot = store.read()
    assert snapshot.state is RuntimeLeaseState.ABSENT
    assert snapshot.active is False
    assert snapshot.to_dict()["grantsAuthority"] is False


def test_acquire_writes_owner_only_permissions_and_refuses_a_second_runtime(
    state_root,
):
    store = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    first = store.acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one"
    )
    assert first.state is RuntimeLeaseState.ACTIVE
    assert first.lease.account_id == ACCOUNT_A
    assert oct(store.path.stat().st_mode & 0o777) == "0o600"
    with pytest.raises(RuntimeLeaseError) as raised:
        store.acquire(
            account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-two"
        )
    assert raised.value.safe_code == "HYRO_EXECUTION_RUNTIME_LEASE_ACTIVE"


def test_only_the_owning_runtime_id_may_release(state_root):
    store = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    store.acquire(account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one")
    assert store.release(runtime_id="runtime-other") is False
    assert store.read().state is RuntimeLeaseState.ACTIVE
    assert store.release(runtime_id="runtime-one") is True
    assert store.read().state is RuntimeLeaseState.ABSENT


def test_a_dead_owner_is_orphaned_not_absent(state_root):
    store = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    store.acquire(account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one")
    probe = HyroRuntimeLeaseStore(
        state_root / LEASE_FILE_NAME, process_alive=lambda _pid: False
    )
    snapshot = probe.read()
    assert snapshot.state is RuntimeLeaseState.ORPHANED
    assert snapshot.active is False
    # An orphan is only cleared by an explicit reconciliation.
    assert probe.clear_orphan(expected_runtime_id="runtime-other")[0] == (
        "RUNTIME_ID_MISMATCH"
    )
    status, cleared = probe.clear_orphan(expected_runtime_id="runtime-one")
    assert status == "CLEARED"
    assert cleared.state is RuntimeLeaseState.ABSENT


def test_a_lease_from_another_host_is_treated_as_active(state_root):
    foreign = HyroRuntimeLeaseStore(
        state_root / LEASE_FILE_NAME, host="other-host"
    )
    foreign.acquire(account_id=ACCOUNT_A, binding_revision=1, runtime_id="remote")
    local = HyroRuntimeLeaseStore(
        state_root / LEASE_FILE_NAME, process_alive=lambda _pid: False
    )
    assert local.read().state is RuntimeLeaseState.ACTIVE


def test_a_tampered_lease_is_corrupt_not_absent(state_root):
    store = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    store.acquire(account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one")
    store.path.write_text('{"schemaVersion":"other"}', encoding="utf-8")
    assert store.read().state is RuntimeLeaseState.INCOMPATIBLE
    with pytest.raises(RuntimeLeaseError):
        store.acquire(
            account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-two"
        )


def test_coordination_lock_is_reentrant_across_the_same_process(state_root):
    with coordination_lock(state_root):
        with pytest.raises(RuntimeLeaseError) as raised:
            with coordination_lock(state_root, timeout=0.2):
                pass
        assert raised.value.safe_code == "COORDINATION_LOCK_TIMEOUT"


# --------------------------------------------------------------------------- #
# 2. Binding mutation whitelist
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("lease_state", "expected"),
    [
        (RuntimeLeaseState.ABSENT, None),
        (RuntimeLeaseState.ACTIVE, "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"),
        (RuntimeLeaseState.ORPHANED, "HYRO_EXECUTION_RUNTIME_LEASE_ORPHANED"),
        (RuntimeLeaseState.CORRUPT, "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"),
        (RuntimeLeaseState.UNSAFE, "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"),
        (RuntimeLeaseState.INCOMPATIBLE, "HYRO_EXECUTION_RUNTIME_LEASE_UNTRUSTED"),
    ],
)
def test_binding_mutation_is_a_whitelist(lease_state, expected):
    snapshot = RuntimeLeaseSnapshot(lease_state)
    assert binding_mutation_block(lease=snapshot, in_process_bound=False) == expected


def test_an_in_process_runtime_blocks_a_mutation_even_without_a_lease():
    assert (
        binding_mutation_block(
            lease=RuntimeLeaseSnapshot(RuntimeLeaseState.ABSENT),
            in_process_bound=True,
        )
        == "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
    )


def test_no_coordination_placeholder_blocks_the_mutation():
    assert (
        binding_mutation_block(lease=None, in_process_bound=False)
        == "HYRO_EXECUTION_BINDING_COORDINATION_UNAVAILABLE"
    )


# --------------------------------------------------------------------------- #
# 3. HTTP boundary
# --------------------------------------------------------------------------- #


class _Accounts:
    def __init__(self) -> None:
        self.rows = {
            ACCOUNT_A: {
                "accountId": ACCOUNT_A,
                "accountType": "PROP",
                "executionVenue": "HYRO_MCP",
                "executionMode": "EXTERNAL_SIMULATION",
                "lifecycleState": "REGISTERED",
                "program": "HYROTRADER",
                "phase": "FREE_TRIAL",
                "verified": False,
            },
            ACCOUNT_B: {
                "accountId": ACCOUNT_B,
                "accountType": "PROP",
                "executionVenue": "HYRO_MCP",
                "executionMode": "EXTERNAL_SIMULATION",
                "lifecycleState": "REGISTERED",
                "program": "HYROTRADER",
                "phase": "FREE_TRIAL",
                "verified": False,
            },
        }

    def detail(self, account_id):
        return dict(self.rows[account_id])


def _app(store: ExecutionAccountBindingStore) -> FastAPI:
    app = FastAPI()
    app.dependency_overrides[require_operator_session] = lambda: "operator"
    app.dependency_overrides[require_csrf] = lambda: "fixture"
    app.include_router(
        create_execution_binding_router(store=store, account_service=_Accounts())
    )
    return app


def _headers():
    return {CSRF_TOKEN_HEADER: "fixture"}


def test_http_bind_is_409_while_a_runtime_lease_is_active(state_root):
    store = ExecutionAccountBindingStore(state_root / "binding.json")
    client = TestClient(_app(store))
    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one"
    )
    response = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": ACCOUNT_B, "expectedRevision": 0},
        headers=_headers(),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == (
        "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
    )
    # The document was never written.
    assert store.read().state is BindingState.ABSENT


def test_http_clear_is_409_while_a_runtime_lease_is_active(state_root):
    store = ExecutionAccountBindingStore(state_root / "binding.json")
    store.bind(
        account_id=ACCOUNT_A,
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
        expected_revision=0,
    )
    client = TestClient(_app(store))
    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one"
    )
    response = client.post(
        "/api/prop-accounts/execution-binding/clear",
        json={"expectedRevision": 1},
        headers=_headers(),
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == (
        "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"
    )
    assert store.read().bound is True


def test_http_get_reports_that_mutation_is_blocked(state_root):
    store = ExecutionAccountBindingStore(state_root / "binding.json")
    client = TestClient(_app(store))
    open_state = client.get("/api/prop-accounts/execution-binding").json()["binding"]
    assert open_state["mutationAllowed"] is True
    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one"
    )
    blocked = client.get("/api/prop-accounts/execution-binding").json()["binding"]
    assert blocked["mutationAllowed"] is False
    assert blocked["mutationBlock"] == "HYRO_EXECUTION_BINDING_RUNTIME_ACTIVE"


def test_http_bind_succeeds_once_the_runtime_is_proven_stopped(state_root):
    store = ExecutionAccountBindingStore(state_root / "binding.json")
    client = TestClient(_app(store))
    lease = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    lease.acquire(account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-one")
    lease.release(runtime_id="runtime-one")
    response = client.post(
        "/api/prop-accounts/execution-binding",
        json={"accountId": ACCOUNT_B, "expectedRevision": 0},
        headers=_headers(),
    )
    assert response.status_code == 200, response.text
    assert response.json()["binding"]["accountId"] == ACCOUNT_B


# --------------------------------------------------------------------------- #
# 4. Runtime effective account projection + entry block
# --------------------------------------------------------------------------- #


def test_start_takes_the_lease_and_stop_releases_it(state_root):
    _bind()
    service, adapter = _service(state_root)
    manager = FakeManager()
    status = service.start(manager=manager)
    assert adapter.state is HyroRuntimeState.RUNNING
    assert status["runtimeLease"]["state"] == "ACTIVE"
    assert status["effectiveExecutionAccount"]["state"] == "RUNNING"
    assert status["effectiveExecutionAccount"]["accountId"] == ACCOUNT_A
    assert status["effectiveExecutionAccount"]["source"] == "CAPTURED_AT_START"
    assert status["configuredExecutionAccount"]["accountId"] == ACCOUNT_A
    assert status["executionAccountDivergence"] == "NONE"
    assert status["entryAuthorityBlock"] is None
    assert status["bindingMutationAllowed"] is False

    stopped = service.stop()
    assert stopped["runtimeLease"]["state"] == "ABSENT"
    assert stopped["effectiveExecutionAccount"]["state"] == "UNBOUND"
    assert stopped["executionAccountDivergence"] == "NOT_RUNNING"
    assert stopped["bindingMutationAllowed"] is True


def test_rebinding_under_a_live_route_is_detected_and_blocked_at_the_send_boundary(
    state_root,
):
    _bind()
    service, adapter = _service(state_root)
    service.start(manager=FakeManager())
    sink = service._bound_sink
    assert sink is not None

    # Simulate a write that bypassed the API (direct store use / file edit).
    _bind(ACCOUNT_B, expected_revision=1)

    status = service.status()
    assert status["executionAccountDivergence"] == "ACCOUNT_MISMATCH"
    assert status["entryAuthorityBlock"] == "HYRO_ENTRY_ACCOUNT_MISMATCH"
    # ``executionAccountId`` still names the configured document, but the
    # effective projection names the captured account.
    assert status["executionAccountId"] == ACCOUNT_B
    assert status["effectiveExecutionAccount"]["accountId"] == ACCOUNT_A
    assert status["configuredExecutionAccount"]["accountId"] == ACCOUNT_B

    outcome = sink.submit_entry(
        symbol="BTCUSDT", side="BUY", quantity=0.001, price=None,
        trace_id="trace-r4", signal_id="signal-r4",
    )
    assert outcome["orderAttempted"] is False
    assert outcome["orderAccepted"] is False
    assert outcome["reason"] == "HYRO_ENTRY_ACCOUNT_MISMATCH"
    assert adapter.orders == []
    # The refusal happened before the pre-send marker, so the journal stayed
    # clean and a later legitimate entry is not blocked by it.
    assert service._journal.entries() == ()
    assert service._journal.blocker() is None


def test_revision_change_without_account_change_is_detected(state_root):
    _bind()
    service, _adapter = _service(state_root)
    service.start(manager=FakeManager())
    # Re-binding the same account with a different phase advances the durable
    # revision while leaving the account id unchanged.
    _bind(ACCOUNT_A, expected_revision=1, phase=PropPhase.CHALLENGE)
    status = service.status()
    assert status["executionAccountDivergence"] == "BINDING_REVISION_CHANGED"
    assert status["entryAuthorityBlock"] == "HYRO_ENTRY_BINDING_REVISION_CHANGED"


def test_clearing_the_binding_under_a_live_route_blocks_the_entry(state_root):
    _bind()
    service, adapter = _service(state_root)
    service.start(manager=FakeManager())
    resolve_store().clear(expected_revision=1)
    status = service.status()
    assert status["executionAccountDivergence"] == "RUNTIME_ACCOUNT_UNRESOLVED"
    outcome = service._bound_sink.submit_entry(
        symbol="BTCUSDT", side="BUY", quantity=0.001, price=None,
        trace_id="trace-clear", signal_id="signal-clear",
    )
    assert outcome["reason"] == "HYRO_ENTRY_ACCOUNT_UNRESOLVED"
    assert adapter.orders == []


def test_internal_ingress_enforces_the_same_capture_check(state_root):
    _bind()
    service, adapter = _service(state_root)
    service.start(manager=FakeManager())
    _bind(ACCOUNT_B, expected_revision=1)
    result = service.submit_strategy_order(
        HyroStrategyOrder(
            client_order_id="hyro-internal-1",
            symbol="BTCUSDT",
            side="BUY",
            order_type="MARKET",
            quantity=Decimal("0.001"),
        )
    )
    assert result.state is HyroOrderState.REJECTED
    assert result.safe_code == "HYRO_ENTRY_ACCOUNT_MISMATCH"
    assert adapter.orders == []


def test_a_second_service_cannot_start_while_a_runtime_is_live(state_root):
    _bind()
    first, _adapter = _service(state_root)
    first.start(manager=FakeManager())
    second, _adapter2 = _service(state_root)
    with pytest.raises(HyroTradingError) as raised:
        second.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_EXECUTION_RUNTIME_LEASE_ACTIVE"


def test_start_failure_releases_the_lease(state_root):
    _bind()
    service, adapter = _service(state_root)
    manager = FakeManager()
    manager.lifecycle_state = "STOPPED"

    with pytest.raises(HyroTradingError):
        service.start(manager=manager)
    assert adapter.state is HyroRuntimeState.STOPPED
    assert service.runtime_lease().state is RuntimeLeaseState.ABSENT
    assert service.status()["bindingMutationAllowed"] is True


def test_status_projection_survives_a_restart(state_root):
    """After a restart the durable lease, not client memory, names the account."""

    _bind()
    first, _adapter = _service(state_root)
    first.start(manager=FakeManager())
    restarted, _adapter2 = _service(state_root)
    status = restarted.status()
    assert status["runtimeLease"]["state"] == "ACTIVE"
    assert status["effectiveExecutionAccount"]["accountId"] == ACCOUNT_A
    assert status["effectiveExecutionAccount"]["source"] == "DURABLE_LEASE"
    # Another process owns the runtime, so this one cannot bind.
    assert status["bindingMutationAllowed"] is False
    assert status["executionAccountDivergence"] == "RUNTIME_NOT_IN_THIS_PROCESS"


# --------------------------------------------------------------------------- #
# 5. Cross-process contention
# --------------------------------------------------------------------------- #


def _lease_worker(root: str, runtime_id: str, ready, start, results):
    store = HyroRuntimeLeaseStore(Path(root) / LEASE_FILE_NAME)
    ready.put(True)
    start.wait()
    try:
        store.acquire(
            account_id=ACCOUNT_A, binding_revision=1, runtime_id=runtime_id
        )
        results.put("ACQUIRED")
    except RuntimeLeaseError:
        results.put("DENIED")


def test_process_concurrent_lease_acquisition_has_one_winner(state_root):
    ctx = multiprocessing.get_context("spawn")
    ready, start, results = ctx.Queue(), ctx.Event(), ctx.Queue()
    workers = [
        ctx.Process(
            target=_lease_worker,
            args=(str(state_root), f"runtime-{index}", ready, start, results),
        )
        for index in (1, 2)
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
    assert values == ["ACQUIRED", "DENIED"]
    # The winning owner has exited, so the surviving record is ORPHANED rather
    # than ABSENT: it still blocks a mutation until reconciliation.
    snapshot = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).read()
    assert snapshot.state is RuntimeLeaseState.ORPHANED
    assert snapshot.lease.runtime_id in {"runtime-1", "runtime-2"}


# --------------------------------------------------------------------------- #
# 6. FIX-R6 reader contract
# --------------------------------------------------------------------------- #


def test_a_string_read_complete_is_not_a_complete_read():
    observation, code = validate_observation(
        {"readComplete": "true", "observed": True, "venueOrderId": "venue-1"}
    )
    assert observation is None
    assert code == READ_PARTIAL


def test_observed_without_a_venue_id_cannot_be_resolved():
    observation, code = validate_observation(
        {"readComplete": True, "observed": True}
    )
    assert observation is None
    assert code == VENUE_ID_UNCONFIRMED


def test_a_partial_fill_claim_needs_an_explicit_fill_contract():
    partial, code = validate_observation(
        {
            "readComplete": True,
            "observed": True,
            "venueOrderId": "venue-1",
            "fillState": "PARTIALLY_FILLED",
        }
    )
    assert partial is None
    assert code == FILL_CONTRACT_UNCONFIRMED
    confirmed, code = validate_observation(
        {
            "readComplete": True,
            "observed": True,
            "venueOrderId": "venue-1",
            "fillState": "PARTIALLY_FILLED",
            "fillContract": "CONFIRMED",
        }
    )
    assert code is None
    assert confirmed.fill_state == "PARTIALLY_FILLED"


def test_a_non_boolean_observed_flag_is_not_a_resolution():
    observation, code = validate_observation(
        {"readComplete": True, "observed": "yes", "venueOrderId": "venue-1"}
    )
    assert observation is None
    assert code == READ_PARTIAL


def test_journal_leaves_a_malformed_observation_unresolved(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    journal.record_started(
        client_order_id="hyro-r6-attempt",
        binding="binding-r6",
        symbol="BTCUSDT",
        side="BUY",
        quantity="0.001",
        order_type="MARKET",
        recorded_at=datetime.now(timezone.utc),
    )
    report = journal.reconcile(
        lambda _cid: {
            "readComplete": True,
            "observed": True,
            "fillState": "PARTIALLY_FILLED",
        },
        binding="binding-r6",
    )
    assert report.unresolved_count == 1
    assert report.entries[0].code == VENUE_ID_UNCONFIRMED
    assert journal.blocker(binding="binding-r6") is not None


def test_journal_resolves_a_complete_read(tmp_path):
    journal = HyroExecutionJournal(tmp_path / "journal")
    journal.record_started(
        client_order_id="hyro-r6-ok",
        binding="binding-r6",
        symbol="BTCUSDT",
        side="BUY",
        quantity="0.001",
        order_type="MARKET",
        recorded_at=datetime.now(timezone.utc),
    )
    report = journal.reconcile(
        lambda _cid: {
            "readComplete": True,
            "observed": True,
            "venueOrderId": "venue-9",
            "fillState": "UNKNOWN",
        },
        binding="binding-r6",
    )
    assert report.unresolved_count == 0
    assert report.entries[0].code == "CONFIRMED_OPEN"
    assert journal.blocker(binding="binding-r6") is None
    entry = journal.entries()[0]
    assert entry["venueOrderId"] == "venue-9"
    assert entry["observedFillState"] == "UNKNOWN"


# --------------------------------------------------------------------------- #
# 7. FIX-R9 orphaned lease ownership + explicit operator reconciliation
# --------------------------------------------------------------------------- #


def _automation_app(service: HyroAutomationService, *, csrf: bool = True) -> FastAPI:
    from backend.api.hyro_automation import create_hyro_automation_router
    from backend.auth.dependencies import (
        require_csrf as csrf_dependency,
        require_operator_session as session_dependency,
    )

    app = FastAPI()
    app.dependency_overrides[session_dependency] = lambda: "operator"
    if csrf:
        app.dependency_overrides[csrf_dependency] = lambda: "fixture"
    app.include_router(create_hyro_automation_router(service))
    return app


def test_stop_never_releases_a_lease_this_process_does_not_own(state_root):
    """A bare STOP must not clear a dead runtime's lease.

    ``release(runtime_id=None)`` removes whatever document is present, so a
    STOP from a process that never started (a second worker, or the process that
    came up after a crash) used to destroy the ``ORPHANED`` evidence that an
    ambiguous prior execution requires an operator decision for.
    """

    _bind()
    service, _adapter = _service(state_root)
    lease = HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME)
    lease.acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-elsewhere"
    )

    stopped = service.stop()

    snapshot = lease.read()
    assert snapshot.state is RuntimeLeaseState.ACTIVE
    assert snapshot.lease.runtime_id == "runtime-elsewhere"
    assert stopped["leaseRelease"] == "NOT_OWNED_BY_THIS_PROCESS"
    # The route still refuses to open because the slot is held elsewhere.
    assert stopped["bindingMutationAllowed"] is False


def test_operator_reconciliation_requires_an_explicit_confirmation(state_root):
    service, _adapter = _service(state_root)
    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-dead"
    )
    for confirm in (None, "", "clear", "CLEAR_LEASE"):
        result = service.reconcile_runtime_lease(confirm=confirm)
        assert result["ok"] is False
        assert result["error"]["code"] == (
            "HYRO_RUNTIME_LEASE_CONFIRMATION_REQUIRED"
        )
    assert (
        HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).read().state
        is RuntimeLeaseState.ACTIVE
    )


def test_operator_reconciliation_clears_only_an_orphaned_lease(
    state_root, monkeypatch
):
    from backend.prop_trading import hyro_runtime_coordination as coordination

    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-dead"
    )
    # The owning process is gone from the service's point of view.
    monkeypatch.setattr(
        coordination, "_default_process_alive", lambda _pid: False
    )
    service, _adapter = _service(state_root)
    assert service.runtime_lease().state is RuntimeLeaseState.ORPHANED
    assert service.binding_mutation_block() == (
        "HYRO_EXECUTION_RUNTIME_LEASE_ORPHANED"
    )

    mismatched = service.reconcile_runtime_lease(
        confirm="CLEAR_ORPHANED_LEASE", expected_runtime_id="runtime-other"
    )
    assert mismatched["ok"] is False
    assert mismatched["error"]["code"] == "HYRO_RUNTIME_LEASE_ID_MISMATCH"
    assert service.runtime_lease().state is RuntimeLeaseState.ORPHANED

    cleared = service.reconcile_runtime_lease(
        confirm="CLEAR_ORPHANED_LEASE", expected_runtime_id="runtime-dead"
    )
    assert cleared["ok"] is True
    assert cleared["mutation"] == "CLEARED"
    assert cleared["unresolvedExecutionCount"] == 0
    assert cleared["runtimeLease"]["state"] == "ABSENT"
    assert service.binding_mutation_block() is None


def test_operator_reconciliation_refuses_a_live_lease(state_root):
    service, _adapter = _service(state_root)
    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-live"
    )
    result = service.reconcile_runtime_lease(confirm="CLEAR_ORPHANED_LEASE")
    assert result["ok"] is False
    assert result["error"]["code"] == "HYRO_RUNTIME_LEASE_NOT_ORPHANED"
    assert (
        HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).read().state
        is RuntimeLeaseState.ACTIVE
    )


def test_reconciliation_endpoint_requires_csrf_origin_and_a_body(state_root):
    service, _adapter = _service(state_root)
    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-live"
    )
    client = TestClient(_automation_app(service, csrf=False), base_url="http://testserver")
    blocked = client.post(
        "/api/prop-accounts/hyro-automation/runtime-lease/reconcile",
        json={"confirm": "CLEAR_ORPHANED_LEASE"},
        headers={"origin": "http://testserver"},
    )
    assert blocked.status_code == 403

    client = TestClient(_automation_app(service), base_url="http://testserver")
    refused_origin = client.post(
        "/api/prop-accounts/hyro-automation/runtime-lease/reconcile",
        json={"confirm": "CLEAR_ORPHANED_LEASE"},
        headers={"origin": "https://attacker.invalid"},
    )
    assert refused_origin.status_code == 403
    bad_body = client.post(
        "/api/prop-accounts/hyro-automation/runtime-lease/reconcile",
        content=b"not-json",
        headers={"origin": "http://testserver"},
    )
    assert bad_body.status_code == 400
    live = client.post(
        "/api/prop-accounts/hyro-automation/runtime-lease/reconcile",
        json={"confirm": "CLEAR_ORPHANED_LEASE"},
        headers={"origin": "http://testserver"},
    )
    assert live.status_code == 409
    assert live.json()["error"]["code"] == "HYRO_RUNTIME_LEASE_NOT_ORPHANED"


def test_reconciliation_endpoint_clears_an_orphan_over_http(state_root, monkeypatch):
    from backend.prop_trading import hyro_runtime_coordination as coordination

    HyroRuntimeLeaseStore(state_root / LEASE_FILE_NAME).acquire(
        account_id=ACCOUNT_A, binding_revision=1, runtime_id="runtime-dead"
    )
    monkeypatch.setattr(
        coordination, "_default_process_alive", lambda _pid: False
    )
    service, _adapter = _service(state_root)
    client = TestClient(_automation_app(service), base_url="http://testserver")
    response = client.post(
        "/api/prop-accounts/hyro-automation/runtime-lease/reconcile",
        json={"confirm": "CLEAR_ORPHANED_LEASE", "expectedRuntimeId": "runtime-dead"},
        headers={"origin": "http://testserver"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["mutation"] == "CLEARED"
    assert body["runtimeLease"]["state"] == "ABSENT"
    assert body["automation"]["bindingMutationAllowed"] is True


def test_stop_keeps_the_route_closed_when_authority_revocation_fails(state_root):
    """FIX-R10: a failed revocation is a coded refusal, not a silent 500."""

    from backend.execution.adapter_contracts import (
        BoundExecutionRequest,
        ExecutionIntent,
        ExecutionOperation,
        OrderSide,
        OrderType,
    )

    _bind()
    service, adapter = _service(state_root)
    manager = FakeManager()
    service.start(manager=manager)

    def _refuse(_value):
        raise RuntimeError("manager unavailable")

    manager.set_execution_enabled = _refuse
    with pytest.raises(HyroTradingError) as raised:
        service.stop()
    assert raised.value.safe_code == "HYRO_RUNTIME_STOP_INCOMPLETE"

    # Nothing was lied about: the lease and the capture survive, the adapter is
    # stopped, and the send boundary refuses a new entry.
    assert adapter.state is HyroRuntimeState.STOPPED
    status = service.status()
    assert status["runtimeLease"]["state"] == "ACTIVE"
    assert status["botManagerBinding"] == "BOUND"
    assert status["bindingMutationAllowed"] is False

    sink = service._bound_sink
    assert sink is not None
    execution_adapter = sink.execution_adapter
    intent = ExecutionIntent(
        account_id=execution_adapter.binding.identity.account_id,
        client_order_id="stop-incomplete-probe",
        operation=ExecutionOperation.ENTRY,
        instrument_id="BTCUSDT",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=Decimal("1"),
        reduce_only=False,
        created_at=datetime.now(timezone.utc),
    )
    result = execution_adapter.submit_order(
        BoundExecutionRequest(execution_adapter.binding, intent)
    )
    assert result.result.status.value == "REJECTED"
    assert adapter.orders == []


# --------------------------------------------------------------------------- #
# 8. FIX-R11 BOT configuration binding
# --------------------------------------------------------------------------- #


def _governed_service(state_root, revision: int, *, account_id: str = ACCOUNT_A):
    holder = {
        "current": {
            "key": f"HYROTRADER|CORE|PHASE_1|{account_id}",
            "revision": revision,
        }
    }

    def provider():
        return dict(holder["current"]) if holder["current"] else None

    adapter = FakeMcpAdapter()
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        adapter=adapter,
        capabilities=confirmed_capabilities(),
        journal=HyroExecutionJournal(state_root / "hyro_execution"),
        configuration_authority=provider,
    )
    return service, adapter, holder


def test_start_refuses_when_the_governing_configuration_is_unavailable(state_root):
    _bind()
    service, _adapter = _service(state_root)
    service._configuration_authority_override = lambda: None
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED"
    assert service.runtime_lease().state is RuntimeLeaseState.ABSENT
    assert service._bound_manager is None


def test_start_refuses_a_configuration_for_another_account(state_root):
    _bind()
    service, _adapter, _holder = _governed_service(
        state_root, 3, account_id=ACCOUNT_B
    )
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_ACCOUNT_MISMATCH"
    assert service.runtime_lease().state is RuntimeLeaseState.ABSENT


def test_start_captures_the_governing_configuration(state_root):
    _bind()
    service, _adapter, _holder = _governed_service(state_root, 3)
    status = service.start(manager=FakeManager())
    assert status["configurationBinding"] == "BOUND"
    assert status["boundConfiguration"] == {
        "key": f"HYROTRADER|CORE|PHASE_1|{ACCOUNT_A}",
        "revision": 3,
    }
    assert status["configurationAuthorityGrantsAuthority"] is False
    assert status["entryAuthorityBlock"] is None


def test_a_save_under_a_live_route_blocks_every_entry(state_root):
    _bind()
    service, adapter, holder = _governed_service(state_root, 3)
    service.start(manager=FakeManager())
    sink = service._bound_sink
    assert sink is not None

    # The operator saves (or appliest) a new revision while the BOT is armed.
    holder["current"]["revision"] = 4
    status = service.status()
    assert status["entryAuthorityBlock"] == (
        "HYRO_ENTRY_CONFIGURATION_REVISION_CHANGED"
    )
    # The account itself did not diverge.
    assert status["executionAccountDivergence"] == "NONE"

    outcome = sink.submit_entry(
        symbol="BTCUSDT", side="BUY", quantity=0.001, price=None,
        trace_id="trace-r11", signal_id="signal-r11",
    )
    assert outcome["orderAttempted"] is False
    assert outcome["reason"] == "HYRO_ENTRY_CONFIGURATION_REVISION_CHANGED"
    assert adapter.orders == []
    assert service._journal.entries() == ()


def test_a_different_governing_configuration_blocks_every_entry(state_root):
    _bind()
    service, adapter, holder = _governed_service(state_root, 3)
    service.start(manager=FakeManager())
    holder["current"]["key"] = f"HYROTRADER|CORE|PHASE_1|{ACCOUNT_B}"
    assert service.entry_authority_block() == "HYRO_ENTRY_CONFIGURATION_CHANGED"
    outcome = service._bound_sink.submit_entry(
        symbol="BTCUSDT", side="BUY", quantity=0.001, price=None,
        trace_id="trace-r11b", signal_id="signal-r11b",
    )
    assert outcome["orderAttempted"] is False
    assert adapter.orders == []


def test_losing_the_governing_configuration_blocks_every_entry(state_root):
    _bind()
    service, adapter, holder = _governed_service(state_root, 3)
    service.start(manager=FakeManager())
    holder["current"] = None
    assert service.entry_authority_block() == (
        "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE"
    )
    outcome = service._bound_sink.submit_entry(
        symbol="BTCUSDT", side="BUY", quantity=0.001, price=None,
        trace_id="trace-r11c", signal_id="signal-r11c",
    )
    assert outcome["orderAttempted"] is False
    assert adapter.orders == []


def test_stop_clears_the_configuration_binding(state_root):
    _bind()
    service, _adapter, _holder = _governed_service(state_root, 3)
    service.start(manager=FakeManager())
    stopped = service.stop()
    assert stopped["configurationBinding"] == "NOT_CONFIGURED"
    assert stopped["boundConfiguration"] is None


def test_a_composition_without_the_provider_refuses_to_start(state_root):
    """FIX-U1: no provider wired => no START.

    The real composition wires the provider (``main.py``).  A service built by
    a test or a tool that opted out used to arm anyway and report
    ``NOT_CONFIGURED``, which made "we never wired the authority" and "no
    contract is required" the same reading.  It now refuses, exactly like a
    wired provider that answers with nothing.
    """

    _bind()
    service, _adapter = _service(state_root)
    service._configuration_authority_override = None
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED"
    assert service.runtime_lease().state is RuntimeLeaseState.ABSENT
    assert service._bound_manager is None


def test_an_unlinked_contract_never_governs_start(state_root):
    """FIX-U2: a draft with no account binding cannot arm a runtime."""

    _bind()
    service, _adapter = _service(
        state_root, configuration_account=UNLINKED_ACCOUNT_ID
    )
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED"
    assert service.runtime_lease().state is RuntimeLeaseState.ABSENT


# --------------------------------------------------------------------------- #
# 9. FIX-U1: BOT and MANUAL refuse together when the provider is missing
# --------------------------------------------------------------------------- #


def test_bot_and_manual_refuse_together_when_no_provider_is_wired(state_root):
    """The two entry authorities must not disagree about "not wired".

    MANUAL denied ``CONFIGURATION_CONTEXT_UNAVAILABLE`` while START armed
    anyway, which made BOT the weaker gate.  Both now refuse, and neither
    invents a contract.
    """

    from backend.bot_manager.bot_manager import BotManager

    _bind()
    service, _adapter = _service(state_root)
    service._configuration_authority_override = None
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED"

    manual = BotManager()._manual_trade_configuration_block(
        SimpleNamespace(mode="paper", external_execution_venue="HYRO_MCP"), {}
    )
    assert manual["reason"] == "CONFIGURATION_CONTEXT_UNAVAILABLE"

    # The NORMAL route is untouched: no Hyro venue, no configuration context.
    assert (
        BotManager()._manual_trade_configuration_block(
            SimpleNamespace(mode="paper", external_execution_venue=None), {}
        )
        is None
    )


def test_a_raising_provider_blocks_start_exactly_like_a_missing_one(state_root):
    _bind()
    service, _adapter = _service(state_root)
    service._configuration_authority_override = _raise_provider
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED"
    assert service.runtime_lease().state is RuntimeLeaseState.ABSENT


def test_a_malformed_provider_answer_blocks_start(state_root):
    _bind()
    service, _adapter = _service(state_root)
    service._configuration_authority_override = lambda: {"key": "k", "revision": "3"}
    with pytest.raises(HyroTradingError) as raised:
        service.start(manager=FakeManager())
    assert raised.value.safe_code == "HYRO_RUNTIME_CONFIGURATION_NOT_APPLIED"


def _raise_provider():
    raise RuntimeError("authority unavailable")
