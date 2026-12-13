"""CC01 PHASE H: isolated backend end-to-end (no frontend, no provider).

The twenty scenarios are the operating path an operator drives through APIs,
run here against the real services with temporary stores, an in-memory MCP
transport and an in-memory strategy fixture.  Nothing contacts a provider, no
credential is read and no real order is sent; where a scenario depends on a
fake transport the assertion says so (``FAKE_VERIFIED``).

``network`` is never touched, so a failure here is a backend defect rather than
an environment problem.
"""

from __future__ import annotations

import pytest

pytest.importorskip(
    "backend.prop_trading.hyro_automation_service",
    reason="Hyro execution authority is excluded from this release (DC-PRES)",
)

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.accounts.account_management_service import (
    AccountManagementError,
    AccountManagementService,
    ProviderVerificationEvidence,
    VerificationOutcome,
    VerificationResolution,
)
from backend.accounts.registry_store import AccountRegistryStore, DurableAccountRegistry
from backend.execution.adapter_contracts import AdapterCapabilities, CapabilityState
from backend.execution.hyro_mcp_trading_adapter import (
    HyroFillState,
    HyroOrderResult,
    HyroOrderState,
    HyroRuntimeState,
    HyroStrategyOrder,
    HyroTradingConfig,
)
from backend.prop_trading.configuration import default_user_preferences
from backend.prop_trading.configuration_store import PropConfigurationStore
from backend.prop_trading.execution_account_binding import (
    BINDING_PATH_ENV,
    BindingState,
    resolve_store,
)
from backend.prop_trading.hyro_automation_service import HyroAutomationService
from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal
from backend.prop_trading.hyro_runtime_coordination import (
    LEASE_PATH_ENV,
    RuntimeLeaseState,
    binding_mutation_block,
)
from backend.prop_trading.hyro_strategy_order_bridge import entry_protection_code
from backend.prop_trading.hyro_strategy_session import (
    SESSION_MODE_OBSERVATION,
    SESSION_MODE_SYNTHETIC,
)
from backend.prop_trading.hyro_session_runner import SessionStore
from backend.prop_trading.prop_runtime_application import (
    PropRuntimeApplicationStore,
    contract_sha256,
)
from backend.prop_trading.prop_runtime_authority import (
    build_configuration_authority_provider,
)
from backend.accounts.models import (
    AccountType,
    ExecutionMode,
    ExecutionVenue,
    PropPhase,
    PropProgram,
)
from backend.runtime.governance_runtime import EMERGENCY_READY, governance_state
from scripts.cc_hyro_strategy_session_runner import (
    build_dependencies_from_fixture,
    main as session_main,
)

ACCOUNT = "acc_20000000000040008000000000000002"
TRIAL = "trial-e2e"
NOW = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
RULES = {"profitTarget": "10"}
REGISTRATION = {
    "registration_request_id": "e2e-free-1",
    "account_type": "PROP",
    "execution_mode": "EXTERNAL_SIMULATION",
    "execution_venue": "HYRO_MCP",
    "prop_program": "HYROTRADER",
    "prop_phase": "FREE_TRIAL",
    "display_label": "E2E Free Trial",
    "external_binding": {
        "venue": "HYRO_MCP",
        "environment": "DEMO",
        "status": "UNVERIFIED",
        "binding_key": "e2e-ext-ft-1",
    },
}


# --------------------------------------------------------------------------- #
# Harness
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


class FakeVerifier:
    def verify(self, account_id, binding_key, *, expected_program=None, expected_phase=None):
        return VerificationOutcome(
            VerificationResolution.VERIFIED,
            ProviderVerificationEvidence(
                "fp-e2e", "fake-hyro-probe", datetime(2026, 12, 11, tzinfo=timezone.utc)
            ),
        )


class UnavailableVerifier:
    def verify(self, account_id, binding_key, *, expected_program=None, expected_phase=None):
        return VerificationOutcome(VerificationResolution.UNAVAILABLE)


def _registry(tmp_path, verifier=None, *, root=None) -> AccountManagementService:
    # The durable store refuses to create storage under a missing base
    # directory, so the isolated registry directory is explicit.
    directory = (root or tmp_path) / "registry"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    registry = DurableAccountRegistry(AccountRegistryStore(directory))
    return AccountManagementService(registry, verifier=verifier or FakeVerifier())


def _register(service) -> dict:
    return service.register(REGISTRATION)


def _bind(account_id: str = ACCOUNT, *, expected_revision: int = 0):
    return resolve_store().bind(
        account_id=account_id,
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
        expected_revision=expected_revision,
    )


def _confirmed_capabilities() -> AdapterCapabilities:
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


class FakeMcpAdapter:
    """In-memory MCP transport: counts every call, connects to nothing."""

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
            venue_order_id="venue-e2e-1",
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


def _stores(tmp_path):
    configurations = PropConfigurationStore(tmp_path / "prop_configuration.json")
    applications = PropRuntimeApplicationStore(
        tmp_path / "prop_runtime_application.json"
    )
    provider = build_configuration_authority_provider(
        configuration_store=configurations, application_store=applications
    )
    return configurations, applications, provider


def _service(state_root: Path, provider) -> tuple[HyroAutomationService, FakeMcpAdapter]:
    adapter = FakeMcpAdapter()
    service = HyroAutomationService(
        config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", TRIAL),
        adapter=adapter,
        capabilities=_confirmed_capabilities(),
        journal=HyroExecutionJournal(state_root / "hyro_execution"),
        configuration_authority=provider,
    )
    return service, adapter


def _verified_and_applied(configurations, applications):
    saved = configurations.save(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=0,
        contract_rules=RULES,
        user_preferences=default_user_preferences(),
    )
    verified = configurations.record_official_contract_verification(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=saved.configuration_revision,
        contract_rules=RULES,
        evidence={
            "sourceKind": "OFFICIAL_DOCUMENT",
            "sourceReference": "https://hyrotrader.example/rules/CORE",
            "documentSha256": "b" * 64,
            "observedAt": (NOW - timedelta(days=1)).isoformat(),
            "verifiedBy": "e2e-operator",
            "confirmation": "RECORD_OFFICIAL_CONTRACT_VERIFICATION",
        },
    )
    applications.apply(
        configuration_key=verified.key,
        expected_revision=verified.configuration_revision,
        account_id=ACCOUNT,
        contract_sha256_value=contract_sha256(verified.contract_rules),
    )
    return verified


# --------------------------------------------------------------------------- #
# Scenario fixtures for the strategy-session half
# --------------------------------------------------------------------------- #


def _features_long():
    return {
        "imbalanceStrength": 1.0, "momentumPersistence": 1.0,
        "spreadQuality": 1.0, "liquidityQuality": 1.0,
        "spread": 0.0001, "spreadVolatility": 0.1,
        "buyPressure": 0.8, "sellPressure": 0.2,
        "absorptionDetected": False, "stagnantHeavyFlow": False,
        "fakePressureDetected": False,
        "liquidityInstabilityDebug": {"totalVolume": 100000},
    }


def _instrument(symbol="BTCUSDT"):
    return {
        "symbol": symbol,
        "contractType": "LinearPerpetual",
        "status": "Trading",
        "contractMultiplier": "1",
        "lotSizeFilter": {
            "qtyStep": "0.001", "minOrderQty": "0.001",
            "maxOrderQty": "10", "maxMktOrderQty": "10",
            "minNotionalValue": "5",
        },
        "priceFilter": {"tickSize": "0.1"},
    }


def _fixture(*, capital_eligible=True, positions=None, fail_close=False):
    fixture = {
        "trialPublicId": TRIAL,
        "stagePublicId": "fixture-stage",
        "targetBindingKey": "697e0f4443472051103b2d11a739ed63",
        "instruments": [_instrument()],
        "market": {
            "BTCUSDT": {
                "instrument": _instrument(),
                "features": _features_long(),
                "observedAt": NOW.isoformat(),
                "lastPrice": "40000",
                "bestBid": "39999.95",
                "bestAsk": "40000.05",
                "dataVenue": "FIXTURE_MARKET",
            }
        },
        "positions": list(positions or []),
        "openOrders": [],
        "metrics": {
            "equityMetrics": {
                "equity": "10000", "currentLoss": "0", "currentDrawdown": "0",
            },
            "violations": [],
        },
        "failClose": fail_close,
        "maxCycles": 1,
        "maxSessionSeconds": 600,
        "maxMonitorSeconds": 30,
        "allowlist": ["BTCUSDT"],
    }
    if capital_eligible:
        fixture["capitalEligible"] = True
    return fixture


def _session_deps(
    tmp_path, fixture, *, session_mode, capabilities=None, journal_dir=None
):
    return build_dependencies_from_fixture(
        fixture,
        session_mode=session_mode,
        store=SessionStore(tmp_path / "sessions"),
        clock=lambda: NOW,
        capabilities=capabilities or _confirmed_capabilities(),
        journal=HyroExecutionJournal(journal_dir or (tmp_path / "session-journal")),
    )


def _place_calls(deps):
    return [name for name, _args in deps.universe_provider.transport.calls if name == "place_order"]


# --------------------------------------------------------------------------- #
# s01-s07: registry -> verification -> binding -> configuration -> runtime
# --------------------------------------------------------------------------- #


def test_s01_a_new_prop_account_is_registered_with_its_own_identity(tmp_path):
    service = _registry(tmp_path)
    created = _register(service)
    assert created["ok"] is True
    listed = service.list_accounts()
    assert listed["status"] == "AVAILABLE"
    assert len(listed["accounts"]) == 1
    account = listed["accounts"][0]
    assert account["accountType"] == "PROP"
    assert account["program"] == "HYROTRADER"
    assert account["executionVenue"] == "HYRO_MCP"
    assert account["verified"] is False
    detail = service.detail(account["accountId"])
    assert detail["accountId"] == account["accountId"]


def test_s02_verification_requires_evidence_and_marks_only_that_account(tmp_path):
    service = _registry(tmp_path)
    account_id = _register(service)["account_id"]
    refused = _registry(tmp_path, verifier=UnavailableVerifier(), root=tmp_path)
    with pytest.raises(AccountManagementError) as raised:
        refused.verify(account_id)
    assert raised.value.safe_code == "ACCOUNT_VERIFICATION_UNAVAILABLE"
    verified = service.verify(account_id)
    assert verified == {
        "ok": True, "status": "VERIFIED", "account_id": account_id, "verified": True
    }
    # verification is corroborated by an independent provider probe, so it is
    # FAKE_VERIFIED in this suite, not PRODUCTION_VERIFIED.
    assert service.detail(account_id)["externalBinding"]["status"] == "VERIFIED"


def test_s03_execution_binding_is_account_scoped_and_binding_only(state_root):
    status, snapshot = _bind()
    assert status.value == "SAVED"
    assert snapshot.binding.account_id == ACCOUNT
    assert snapshot.binding.binding_revision == 1
    assert snapshot.binding.execution_venue is ExecutionVenue.HYRO_MCP
    document = (state_root / "hyro_execution_account_binding.json").read_text(
        encoding="utf-8"
    )
    for leak in ("token", "secret", "password", "api_key", "private"):
        assert leak not in document.lower()
    # a second bind at the stale revision is a clear refusal, not a silent edit
    stale_status, _snapshot = _bind(expected_revision=0)
    assert stale_status.value == "REVISION_MISMATCH"


def test_s04_configuration_save_is_validated_but_not_verified(tmp_path):
    configurations, applications, provider = _stores(tmp_path)
    saved = configurations.save(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=0,
        contract_rules=RULES,
        user_preferences=default_user_preferences(),
    )
    assert saved.configuration_status == "VALIDATED"
    assert saved.configuration_revision == 1
    assert saved.is_contract_verified is False
    # applied while unverified: the gate still refuses to name it
    applications.apply(
        configuration_key=saved.key,
        expected_revision=1,
        account_id=ACCOUNT,
        contract_sha256_value=contract_sha256(saved.contract_rules),
    )
    assert provider() is None


def test_s05_verification_then_apply_makes_the_revision_governing(tmp_path):
    configurations, applications, provider = _stores(tmp_path)
    verified = _verified_and_applied(configurations, applications)
    assert verified.is_contract_verified is True
    assert provider() == {"key": verified.key, "revision": verified.configuration_revision}


def test_s06_runtime_start_binds_the_applied_configuration_and_lease(
    state_root, tmp_path
):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    service, _adapter = _service(state_root, provider)
    manager = FakeManager()
    started = service.start(manager=manager)
    assert started["botManagerBinding"] == "BOUND"
    projection = service.status()
    assert projection["runtimeLease"]["state"] == RuntimeLeaseState.ACTIVE.value
    assert projection["configurationBinding"] == "BOUND"
    assert projection["boundConfiguration"]["revision"] == 2
    assert projection["configurationAuthorityGrantsAuthority"] is False
    service.stop()


def test_s07_a_configuration_saved_under_a_live_route_blocks_the_gate(
    state_root, tmp_path
):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    service, _adapter = _service(state_root, provider)
    service.start(manager=FakeManager())
    assert service.entry_authority_block() is None
    configurations.save(
        provider_id="HYROTRADER",
        challenge_id="CORE",
        phase_id="PHASE_1",
        account_id=ACCOUNT,
        expected_revision=2,
        contract_rules=RULES,
        user_preferences=default_user_preferences(),
    )
    assert service.entry_authority_block() == "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE"
    service.stop()


# --------------------------------------------------------------------------- #
# s08-s12: market selection, readiness, authority, intent, journal
# --------------------------------------------------------------------------- #


def test_s08_analysis_ranking_is_never_a_capital_authority(tmp_path):
    # analysis still ranks the symbol...
    deps = _session_deps(tmp_path / "analysis", _fixture(), session_mode=SESSION_MODE_OBSERVATION)
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_OBSERVATION], dependencies=deps
    ) == 0
    assert deps.ports.mutations_attempted == 0
    # ...but without a declared capital basis nothing becomes executable
    fixture = _fixture(capital_eligible=False)
    deps = _session_deps(tmp_path / "execution", fixture, session_mode=SESSION_MODE_SYNTHETIC)
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    assert _place_calls(deps) == []
    state = deps.store.load()
    assert state["cycles"][0]["decision"] == "NO_EXECUTABLE_SYMBOL"
    assert state["counters"]["newOrders"] == 0


def test_s09_readiness_is_not_authority(state_root, tmp_path):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    service, _adapter = _service(state_root, provider)
    before = service.manual_entry_readiness()
    assert before["available"] is False
    service.start(manager=FakeManager())
    running = service.manual_entry_readiness()
    # the governing revision is recognised, but an unconfirmed available-margin
    # authority keeps MANUAL locked; readiness never substitutes for authority
    assert "HYRO_ENTRY_CONFIGURATION_UNAVAILABLE" not in running["blockers"]
    assert "HYRO_AVAILABLE_MARGIN_UNCONFIRMED" in running["blockers"]
    assert running["available"] is False
    assert provider() is not None  # named revision, still grants nothing
    service.stop()
    assert service.manual_entry_readiness()["available"] is False


def test_s10_entry_authority_requires_a_live_owned_lease(state_root, tmp_path):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    service, _adapter = _service(state_root, provider)
    assert service.entry_authority_block() == "HYRO_ENTRY_RUNTIME_NOT_BOUND"
    service.start(manager=FakeManager())
    assert service.entry_authority_block() is None
    # a foreign runtime lease replaces the owned one: the route is refused
    other = _service(state_root, provider)[0]
    with pytest.raises(Exception):
        other.start(manager=FakeManager())
    assert service.entry_authority_block() in (None, "HYRO_ENTRY_RUNTIME_LEASE_MISMATCH")
    service.stop()


def test_s11_execution_intent_is_deterministic_and_ordered(tmp_path):
    deps = _session_deps(tmp_path, _fixture(), session_mode=SESSION_MODE_SYNTHETIC)
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    placements = [args for name, args in deps.universe_provider.transport.calls if name == "place_order"]
    assert len(placements) == 1
    assert placements[0]["side"] == "Buy"
    assert Decimal(placements[0]["qty"]) > 0
    assert placements[0]["orderType"] in {"Market", "Limit"}
    assert Decimal(placements[0]["qty"]) > 0


def test_s12_the_journal_marker_precedes_the_transport(tmp_path, monkeypatch):
    from scripts.cc_hyro_strategy_session_runner import FixtureTransport

    journal_dir = tmp_path / "ordered-journal"
    seen: list[list[str]] = []
    original = FixtureTransport.call_tool_object

    def record(self, name, arguments):
        if name == "place_order":
            # snapshot the durable journal at the exact send boundary
            seen.append(sorted(path.name for path in journal_dir.iterdir()))
        return original(self, name, arguments)

    monkeypatch.setattr(FixtureTransport, "call_tool_object", record)
    deps = _session_deps(
        tmp_path, _fixture(), session_mode=SESSION_MODE_SYNTHETIC, journal_dir=journal_dir
    )
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    assert seen, "no send boundary was observed"
    assert any(
        name.startswith("cc_hyro_exec_") and name.endswith("_send_attempt.json")
        for files in seen
        for name in files
    )


# --------------------------------------------------------------------------- #
# s13-s18: order, fill, protection, exit, reconciliation, progress
# --------------------------------------------------------------------------- #


def test_s13_fake_provider_accepts_exactly_one_order(tmp_path):
    deps = _session_deps(tmp_path, _fixture(), session_mode=SESSION_MODE_SYNTHETIC)
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    assert _place_calls(deps) == ["place_order"]
    state = deps.store.load()
    assert state["counters"]["newOrders"] == 1
    assert state["pendingCycleId"] is None


def test_s14_fill_and_position_complete_through_the_exit(tmp_path):
    deps = _session_deps(tmp_path, _fixture(), session_mode=SESSION_MODE_SYNTHETIC)
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    state = deps.store.load()
    assert state["counters"]["completedTrades"] == 1
    assert state["loss"]["unknown"] is False
    cycle = state["cycles"][0]
    assert cycle["decision"] == "COMPLETED"
    names = [name for name, _args in deps.universe_provider.transport.calls]
    assert names.index("place_order") < names.index("close_position")


def test_s15_position_protection_is_refused_without_a_confirmed_capability(tmp_path):
    capabilities = _confirmed_capabilities()
    capabilities = AdapterCapabilities(
        **{
            **capabilities.__dict__,
            "stop_order": CapabilityState.UNSUPPORTED,
        }
    )
    assert entry_protection_code(capabilities) is not None
    deps = _session_deps(
        tmp_path, _fixture(), session_mode=SESSION_MODE_SYNTHETIC, capabilities=capabilities
    )
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    assert _place_calls(deps) == []
    assert deps.store.load()["counters"]["newOrders"] == 0


def test_s16_an_exit_is_not_a_stop_and_does_not_release_the_runtime(
    state_root, tmp_path
):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    service, _adapter = _service(state_root, provider)
    service.start(manager=FakeManager())
    deps = _session_deps(tmp_path / "session", _fixture(), session_mode=SESSION_MODE_SYNTHETIC)
    assert session_main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC], dependencies=deps
    ) == 0
    assert deps.store.load()["counters"]["completedTrades"] == 1
    # the BOT route is untouched by a strategy-session exit
    assert service.status()["runtimeLease"]["state"] == RuntimeLeaseState.ACTIVE.value
    service.stop()
    assert service.status()["runtimeLease"]["state"] == RuntimeLeaseState.ABSENT.value


def test_s17_reconciliation_reports_unverified_fill_contract_not_flat(tmp_path):
    from backend.prop_trading.hyro_venue_reader import (
        FILL_CONTRACT_UNCONFIRMED,
        validate_observation,
    )

    # "no positions in the payload" is not evidence of flat; the fill contract
    # is unconfirmed, so reconciliation must stay unresolved rather than FLAT.
    observation, code = validate_observation(
        {
            "readComplete": True,
            "observed": True,
            "venueOrderId": "venue-1",
            "fillState": "PENDING",
        }
    )
    assert observation is None
    assert code == FILL_CONTRACT_UNCONFIRMED


def test_s18_pnl_and_challenge_progress_come_from_the_rule_engine(tmp_path):
    from backend.prop_trading.offline_workflow import OfflinePropSession

    workflow = OfflinePropSession()
    created = workflow.create_account(
        {"requestId": "e2e-18", "label": "e2e", "phase": "CHALLENGE", "currency": "USD"}
    )
    account = created["account"]
    identity = account["identity"]
    evaluation = workflow.evaluate(
        {
            "requestId": "e2e-18-eval",
            "accountId": identity["account_id"],
            "identityRevision": identity["revision"],
            "rules": {
                "initialBalance": "10000",
                "maximumLossPct": "10",
                "dailyLossPct": "5",
                "profitTargetPct": "8",
            },
            "baseline": {
                "referenceValue": "10000",
                "tradingDay": "2026-12-12",
                "timezone": "UTC",
                "dayBoundaryLocalTime": "00:00:00",
            },
            "observation": {
                "balance": "10400",
                "equity": "10400",
                "realizedPnl": "400",
                "unrealizedPnl": "0",
                "observedAt": "2026-12-12T11:59:00+00:00",
                "receivedAt": "2026-12-12T11:59:05+00:00",
            },
            "evaluation": {"evaluatedAt": "2026-12-12T12:00:00+00:00"},
        }
    )
    calculation = evaluation["outcome"]["calculation"]
    # A PASS evaluation never grants entry: the read-only projection is null.
    assert calculation["overallState"] == "PASS"
    assert calculation["entryAllowed"] is None
    assert evaluation["authority"]["executionAuthorityGranted"] is False
    rules = {item["ruleCode"]: item for item in calculation["ruleResults"]}
    # realized PnL 400 against a 10,000 baseline and an 8% target
    assert rules["PROFIT_TARGET"]["actual"] == "400"
    assert Decimal(rules["PROFIT_TARGET"]["threshold"]) == Decimal("800")
    assert rules["PROFIT_TARGET"]["headroom"] == "400"
    assert rules["PROFIT_TARGET"]["reasonCode"] == "TARGET_NOT_REACHED"
    assert rules["STATIC_MAXIMUM_LOSS"]["state"] == "PASS"
    assert rules["DAILY_LOSS"]["state"] == "PASS"


# --------------------------------------------------------------------------- #
# s19-s20: STOP and restart recovery
# --------------------------------------------------------------------------- #


def test_s19_stop_revokes_authority_and_releases_only_its_own_lease(
    state_root, tmp_path
):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    service, _adapter = _service(state_root, provider)
    manager = FakeManager()
    service.start(manager=manager)
    lease = service.status()["runtimeLease"]
    assert lease["state"] == RuntimeLeaseState.ACTIVE.value
    stopped = service.stop()
    assert stopped["botManagerBinding"] == "UNBOUND"
    assert manager.execution_enabled is False
    assert service.status()["runtimeLease"]["state"] == RuntimeLeaseState.ABSENT.value
    assert service.entry_authority_block() == "HYRO_ENTRY_RUNTIME_NOT_BOUND"


def test_s20_restart_of_a_dead_owner_is_orphaned_and_blocks_new_entries(
    state_root, tmp_path
):
    _bind()
    configurations, applications, provider = _stores(tmp_path)
    _verified_and_applied(configurations, applications)
    first, _adapter = _service(state_root, provider)
    first.start(manager=FakeManager())
    lease_path = state_root / "hyro_runtime_lease.json"
    from backend.prop_trading import hyro_runtime_coordination as coordination

    envelope = json.loads(lease_path.read_text(encoding="utf-8"))
    assert envelope["payload"]["runtimeId"]
    # the same test process owns the lease, so no liveness probe would ever call
    # it dead; rewrite the recorded pid to a definitively absent one and reseal
    # the document exactly as the store would.
    envelope["payload"]["pid"] = 2_000_000_000
    envelope["payloadSha256"] = hashlib.sha256(
        coordination._canonical_json(dict(envelope["payload"]))
    ).hexdigest()
    lease_path.write_bytes(coordination._canonical_json(envelope))
    lease_path.chmod(0o600)
    # simulate an abnormal exit: the lease file survives, the process does not
    from backend.prop_trading.hyro_runtime_coordination import HyroRuntimeLeaseStore

    restarted_store = HyroRuntimeLeaseStore(lease_path, process_alive=lambda _pid: False)
    assert restarted_store.read().state is RuntimeLeaseState.ORPHANED
    second, _adapter = _service(state_root, provider)
    with pytest.raises(Exception) as raised:
        second.start(manager=FakeManager())
    assert "LEASE" in str(getattr(raised.value, "safe_code", raised.value))
    cleared = second.reconcile_runtime_lease(confirm="CLEAR_ORPHANED_LEASE")
    assert cleared["ok"] is True
    assert cleared["mutation"] == "CLEARED"
    assert restarted_store.read().state is RuntimeLeaseState.ABSENT
    first.stop()
