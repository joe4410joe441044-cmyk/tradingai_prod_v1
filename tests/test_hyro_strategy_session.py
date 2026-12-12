"""Entrypoint acceptance for the Hyro strategy-session wiring.

The tests call the real CLI entrypoint (``scripts.cc_hyro_strategy_session_runner``)
with an in-memory fixture transport.  The real ranking engine, real
Microstructure Edge strategy, real MM sizing, real shared ExecutionIntent and
real Hyro adapter are used; only the transport is synthetic (or observation
only).  No network, credential, preview or mutation leaves the process.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest

from backend.execution.adapter_contracts import AdapterCapabilities, CapabilityState
from backend.prop_trading.hyro_market_strategy_cycle import (
    UNIVERSE_PARTIAL,
    UNIVERSE_RESTRICTED,
    HyroUniverseProvider,
    SyntheticMarketDataProducer,
)
from backend.prop_trading.hyro_strategy_session import (
    MutationForbidden,
    ObservationOnlyTransport,
    SAFETY_DEADLINE_EXIT,
    SESSION_MODE_OBSERVATION,
    SESSION_MODE_SYNTHETIC,
    StrategySessionPolicy,
)
from backend.prop_trading.hyro_session_runner import SessionStore
from scripts.cc_hyro_strategy_session_runner import (
    build_dependencies_from_fixture,
    main,
)


NOW = datetime(2026, 11, 28, 12, 0, 0, tzinfo=timezone.utc)
TRIAL = "fixture-trial"
STAGE = "fixture-stage"
BINDING = "697e0f4443472051103b2d11a739ed63"


def _confirmed_capabilities():
    """Confirmed capabilities so synthetic-cycle tests exercise the send path.

    The production default stays fail-closed (stop_order=UNSUPPORTED /
    fills_read=UNKNOWN), which is covered by dedicated HIGH-1 tests.
    """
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


def _features_short():
    values = _features_long()
    values["buyPressure"] = 0.1
    values["sellPressure"] = 0.9
    return values


def _features_no_trade():
    values = _features_long()
    values["imbalanceStrength"] = 0.05
    values["momentumPersistence"] = 0.05
    values["buyPressure"] = 0.5
    values["sellPressure"] = 0.5
    return values


def _instrument_row(symbol="BTCUSDT", *, qty_step="0.001", min_qty="0.001",
                    max_qty="10", min_notional="5", tick="0.1",
                    status="Trading", contract_type="LinearPerpetual"):
    return {
        "symbol": symbol,
        "contractType": contract_type,
        "status": status,
        "contractMultiplier": "1",
        "lotSizeFilter": {
            "qtyStep": qty_step, "minOrderQty": min_qty,
            "maxOrderQty": max_qty, "maxMktOrderQty": max_qty,
            "minNotionalValue": min_notional,
        },
        "priceFilter": {"tickSize": tick},
    }


def _fixture(
    *, features=None, symbols=("BTCUSDT",), market_symbols=None,
    positions=None, fail_close=False, metrics=None, max_cycles=1,
    max_session_seconds=600, allowlist=None,
):
    market_symbols = market_symbols or symbols
    instruments = [_instrument_row(symbol) for symbol in symbols]
    market = {
        symbol: {
            "instrument": _instrument_row(symbol),
            "features": dict(features or _features_long()),
            "observedAt": NOW.isoformat(),
            "lastPrice": "40000",
            "bestBid": "39999.95",
            "bestAsk": "40000.05",
            "dataVenue": "FIXTURE_MARKET",
        }
        for symbol in market_symbols
    }
    return {
        "trialPublicId": TRIAL,
        "stagePublicId": STAGE,
        "targetBindingKey": BINDING,
        # An authoritative capital basis is declared explicitly.  Execution
        # eligibility is opt-in (PHASE C): a market row is never an
        # available-margin authority, so the fixture has to say so.
        "capitalEligible": True,
        "instruments": instruments,
        "market": market,
        "positions": list(positions or []),
        "openOrders": [],
        "metrics": metrics or {
            "equityMetrics": {
                "equity": "10000", "currentLoss": "0", "currentDrawdown": "0",
            },
            "violations": [],
        },
        "failClose": fail_close,
        "maxCycles": max_cycles,
        "maxSessionSeconds": max_session_seconds,
        "maxMonitorSeconds": 30,
        "allowlist": list(allowlist or symbols),
    }


def _deps(tmp_path, fixture, *, session_mode, clock=lambda: NOW):
    # A mutating session must carry a durable pre-send journal.  The fixture
    # run injects an isolated one so nothing leaks into the shared runtime.
    from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal

    return build_dependencies_from_fixture(
        fixture, session_mode=session_mode,
        store=SessionStore(tmp_path / "sessions"), clock=clock,
        capabilities=_confirmed_capabilities(),
        journal=HyroExecutionJournal(tmp_path / "journal"),
    )


def _run(tmp_path, fixture, *, session_mode, mode="new", clock=lambda: NOW):
    deps = _deps(tmp_path, fixture, session_mode=session_mode, clock=clock)
    code = main(
        ["--mode", mode, "--session-mode", session_mode],
        dependencies=deps,
    )
    return code, deps


def _mutation_calls(transport):
    return [
        name for name, _args in transport.calls
        if name in {"place_order", "close_position", "preview_order", "cancel_order"}
    ]


def test_restricted_universe_is_registered_allowlist_not_a_full_list(tmp_path):
    fixture = _fixture(symbols=("BTCUSDT", "ETHUSDT"), allowlist=("BTCUSDT",))
    deps = _deps(tmp_path, fixture, session_mode=SESSION_MODE_OBSERVATION)
    snapshot = deps.universe_provider.fetch(now=NOW)
    assert snapshot.status == UNIVERSE_RESTRICTED
    assert snapshot.symbols == ("BTCUSDT",)
    assert snapshot.provider_complete is False
    assert "PROVIDER_WIDE_LIST_NOT_CONFIRMED" in snapshot.notes
    assert "RESTRICTED_TO_REGISTERED_ALLOWLIST" in snapshot.notes


def test_universe_rejects_conflicting_and_partial_instrument_rows():
    class CursorTransport:
        def __init__(self, pages):
            self.pages = list(pages)
            self.index = 0

        def call_tool_object(self, name, arguments):
            assert name == "get_instruments"
            page = self.pages[min(self.index, len(self.pages) - 1)]
            self.index += 1
            return page, None

    conflicting = {
        "list": [
            _instrument_row("BTCUSDT"),
            {**_instrument_row("BTCUSDT"), "lotSizeFilter": {
                "qtyStep": "0.01", "minOrderQty": "0.01",
                "maxOrderQty": "10", "maxMktOrderQty": "10",
                "minNotionalValue": "5",
            }},
        ],
        "nextPageCursor": "",
    }
    provider = HyroUniverseProvider(
        CursorTransport([conflicting]), trial_public_id=TRIAL,
        clock=lambda: NOW, allowlist=("BTCUSDT",),
    )
    snapshot = provider.fetch(now=NOW)
    assert snapshot.status != UNIVERSE_RESTRICTED
    assert snapshot.rejections["BTCUSDT"] == ("UNIVERSE_CONFLICTING_INSTRUMENT_ROWS",)

    repeated = {"list": [_instrument_row("BTCUSDT")], "nextPageCursor": "c1"}
    provider = HyroUniverseProvider(
        CursorTransport([repeated, repeated]), trial_public_id=TRIAL,
        clock=lambda: NOW, allowlist=("BTCUSDT",),
    )
    snapshot = provider.fetch(now=NOW)
    assert snapshot.status in ("UNKNOWN_UNIVERSE", UNIVERSE_PARTIAL)
    assert "UNIVERSE_PAGING_UNCONFIRMED" in snapshot.rejections["BTCUSDT"]


def test_incomplete_contract_is_not_execution_eligible():
    row = _instrument_row("BTCUSDT")
    row.pop("contractMultiplier")
    provider = HyroUniverseProvider(
        SimpleNamespace(call_tool_object=lambda name, args: (
            {"list": [row], "nextPageCursor": ""}, None,
        )),
        trial_public_id=TRIAL, clock=lambda: NOW, allowlist=("BTCUSDT",),
    )
    snapshot = provider.fetch(now=NOW)
    assert snapshot.status == UNIVERSE_RESTRICTED
    assert snapshot.execution_symbols == ()


def test_observation_only_transport_structurally_rejects_mutations():
    calls = []

    class Inner:
        def call_tool_object(self, name, arguments):
            calls.append(name)
            return {}, None

    boundary = ObservationOnlyTransport(Inner())
    for name in ("place_order", "close_position", "cancel_order", "preview_order"):
        with pytest.raises(MutationForbidden):
            boundary.call_tool_object(name, {})
    assert calls == []
    assert set(boundary.rejected) == {
        "place_order", "close_position", "cancel_order", "preview_order",
    }


def test_observation_entrypoint_never_reaches_a_mutation(tmp_path):
    fixture = _fixture(features=_features_long())
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_OBSERVATION)
    assert code == 0
    transport = deps.universe_provider.transport
    assert _mutation_calls(transport._transport if hasattr(transport, "_transport") else transport) == []
    assert deps.ports.mutations_attempted == 0
    report = deps.store.load()
    assert report["counters"]["newOrders"] == 0


def test_synthetic_full_cycle_sends_exits_saves_and_updates_budget(tmp_path):
    fixture = _fixture(features=_features_long())
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_SYNTHETIC)
    assert code == 0
    transport = deps.universe_provider.transport
    assert transport.place_count == 1
    assert transport.close_count == 1
    state = deps.store.load()
    assert state["counters"]["newOrders"] == 1
    assert state["counters"]["completedTrades"] == 1
    assert state["loss"]["unknown"] is False
    assert Decimal(state["loss"]["remainingUsdt"]) == Decimal("1")
    assert state["pendingCycleId"] is None
    assert state["status"] == "COMPLETE"


def test_no_trade_counts_an_evaluation_not_a_new_order(tmp_path):
    fixture = _fixture(features=_features_no_trade())
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_SYNTHETIC)
    assert code == 0
    transport = deps.universe_provider.transport
    assert transport.place_count == 0
    state = deps.store.load()
    assert state["counters"]["evaluations"] == 1
    assert state["counters"]["newOrders"] == 0
    assert state["cycles"][0]["decision"] == "NO_TRADE"


def test_short_signal_is_used_for_real_and_sized_by_mm(tmp_path):
    fixture = _fixture(features=_features_short())
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_SYNTHETIC)
    assert code == 0
    transport = deps.universe_provider.transport
    placements = [args for name, args in transport.calls if name == "place_order"]
    assert len(placements) == 1
    assert placements[0]["side"] == "Sell"
    assert Decimal(placements[0]["qty"]) > 0


def test_safety_deadline_exit_is_separate_from_strategy_exit(tmp_path):
    class StepClock:
        def __init__(self):
            self.calls = 0

        def __call__(self):
            self.calls += 1
            return NOW if self.calls == 1 else NOW + timedelta(seconds=5)

    position = {
        "symbol": "BTCUSDT", "size": "0.002", "positionSide": "BUY",
        "entryPrice": "40000", "openedAt": NOW.timestamp(),
    }
    fixture = _fixture(
        features=_features_long(), positions=[position],
        max_session_seconds=1,
    )
    deps = _deps(
        tmp_path, fixture, session_mode=SESSION_MODE_SYNTHETIC,
        clock=StepClock(),
    )
    code = main(
        ["--mode", "new", "--session-mode", SESSION_MODE_SYNTHETIC],
        dependencies=deps,
    )
    assert code == 0
    transport = deps.universe_provider.transport
    assert transport.close_count == 1
    state = deps.store.load()
    cycle = state["cycles"][0]
    assert cycle["safetyExit"] == SAFETY_DEADLINE_EXIT
    assert cycle["decision"] == "EXITED"
    assert state["loss"]["unknown"] is False


def test_unknown_close_keeps_pending_and_blocks_a_new_cycle(tmp_path):
    position = {
        "symbol": "BTCUSDT", "size": "0.002", "positionSide": "BUY",
        "entryPrice": "40000", "openedAt": 0,
    }
    fixture = _fixture(
        features=_features_long(), positions=[position], fail_close=True,
    )
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_SYNTHETIC)
    assert code in (0, 3)
    state = deps.store.load()
    assert state["pendingCycleId"] is not None
    assert state["loss"]["unknown"] is True
    assert state["loss"]["remainingUsdt"] is None
    assert state["status"] == "STOPPED"
    before = deps.universe_provider.transport.place_count
    code = main(
        ["--mode", "resume", "--session-mode", SESSION_MODE_SYNTHETIC],
        dependencies=deps,
    )
    assert code in (0, 3)
    assert deps.universe_provider.transport.place_count == before


def test_non_universe_symbol_cannot_become_a_candidate(tmp_path):
    fixture = _fixture(
        symbols=("BTCUSDT", "ETHUSDT"), allowlist=("BTCUSDT",),
        market_symbols=("BTCUSDT", "ETHUSDT"),
    )
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_OBSERVATION)
    assert code == 0
    reported = deps.store.load()
    assert reported["cycles"][0]["symbol"] == "BTCUSDT"


def test_new_mode_refuses_an_active_session(tmp_path):
    fixture = _fixture()
    deps = _deps(tmp_path, fixture, session_mode=SESSION_MODE_OBSERVATION)
    state = {
        "version": 1,
        "sessionId": "hyro-session-abcdefgh-12345678",
        "targetBindingKey": BINDING,
        "status": "ACTIVE",
        "stopReason": None,
        "createdAt": NOW.isoformat(),
        "updatedAt": NOW.isoformat(),
        "deadlineAt": (NOW + timedelta(minutes=10)).isoformat(),
        "policy": deps.policy.to_dict(),
        "cycles": [],
        "counters": {
            "cyclesAttempted": 0, "cyclesCompleted": 0, "newOrders": 0,
            "cancels": 0, "closes": 0, "evaluations": 0, "completedTrades": 0,
        },
        "loss": {
            "budgetUsdt": "1", "realizedNetLossUsdt": "0",
            "remainingUsdt": "1", "unknown": False,
        },
        "pendingCycleId": None,
        "launchCount": 0,
        "revision": 1,
        "sequence": 1,
    }
    deps.store.save(state)
    code = main(
        ["--mode", "new", "--session-mode", SESSION_MODE_OBSERVATION],
        dependencies=deps,
    )
    assert code == 2


def test_production_store_is_not_used(tmp_path):
    fixture = _fixture()
    deps = _deps(tmp_path, fixture, session_mode=SESSION_MODE_OBSERVATION)
    assert deps.store.root == tmp_path / "sessions"
    assert "tmp/chatgpt_reviews/hyro_sessions" not in str(deps.store.root)


def test_market_provenance_rejects_sequence_regression_and_live_unit_unknown():
    from backend.prop_trading.hyro_market_strategy_cycle import (
        PRODUCER_LIVE_OBSERVATION,
        PRODUCER_SYNTHETIC,
        validate_market_provenance,
    )

    fixture = _fixture()
    from scripts.cc_hyro_strategy_session_runner import (
        _observation_from_fixture,
    )
    observation = _observation_from_fixture(
        "BTCUSDT", fixture["market"]["BTCUSDT"], fixture, "SYNTHETIC",
    )
    blockers = validate_market_provenance(
        observation, now=NOW, allowed_producer_kinds=(PRODUCER_SYNTHETIC,),
        previous_sequence=5,
    )
    assert "MARKET_SEQUENCE_REGRESSION" in blockers

    live = _observation_from_fixture(
        "BTCUSDT", fixture["market"]["BTCUSDT"], fixture, PRODUCER_LIVE_OBSERVATION,
    )
    blockers = validate_market_provenance(
        live, now=NOW, allowed_producer_kinds=(PRODUCER_LIVE_OBSERVATION,),
    )
    assert "MARKET_UNIT_EQUIVALENCE_UNCONFIRMED" in blockers


def test_universe_snapshot_is_stale_after_its_max_age(tmp_path):
    fixture = _fixture()
    deps = _deps(tmp_path, fixture, session_mode=SESSION_MODE_OBSERVATION)
    snapshot = deps.universe_provider.fetch(now=NOW)
    assert snapshot.is_fresh(NOW, max_age_seconds=1) is True
    assert snapshot.is_fresh(NOW + timedelta(seconds=2), max_age_seconds=1) is False


def test_a_session_without_a_capital_authority_never_places_an_order(tmp_path):
    """PHASE C end-to-end: no margin authority => no entry, even with a signal.

    The same fixture that trades when it declares a capital basis must place
    nothing when it does not.  This is the fail-closed default, asserted through
    the whole session rather than at a single helper.
    """

    fixture = _fixture(features=_features_long())
    fixture.pop("capitalEligible", None)
    code, deps = _run(tmp_path, fixture, session_mode=SESSION_MODE_SYNTHETIC)
    assert code == 0
    transport = deps.universe_provider.transport
    assert [name for name, _args in transport.calls if name == "place_order"] == []
    state = deps.store.load()
    assert state["counters"]["newOrders"] == 0
    cycle = state["cycles"][0]
    assert cycle["decision"] == "NO_EXECUTABLE_SYMBOL"
    assert cycle["selectionStatus"] == "NO_EXECUTABLE_SYMBOL"
    assert deps.ports.mutations_attempted == 0
