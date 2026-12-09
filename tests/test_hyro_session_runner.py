"""Synthetic verification for the bounded, session-based Hyro coordinator.

No live provider, preview or mutation is exercised.  The session layer is
driven with a deterministic clock, an in-memory history transport and a fake
cycle coordinator, so the multi-cycle counters, budgets, MM gate and restart
behaviour are verified without a TTY or network.
"""

import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from backend.prop_trading.hyro_bounded_trial_runner import (
    InstrumentGate,
    Preflight,
    ReadSnapshot,
    target_binding_key,
)
from backend.prop_trading.hyro_session_runner import (
    CYCLE_STATUS_COMPLETED,
    CYCLE_STATUS_UNKNOWN,
    MODE_NEW,
    MODE_RECONCILE,
    MODE_RESUME,
    SESSION_STATUS_ACTIVE,
    SESSION_STATUS_COMPLETE,
    SESSION_STATUS_STOPPED,
    SessionCoordinator,
    SessionError,
    SessionLock,
    SessionPolicy,
    SessionStore,
    atomic_write_json,
    build_isolated_mm_config,
    cycle_id_for,
    evaluate_session_entry,
    execution_id_for,
    load_session_state,
    new_session_state,
    send_journal_path,
)
from backend.money_management.enums import TradingMode

NOW = datetime(2026, 11, 26, 18, 23, tzinfo=timezone.utc)
TRIAL = "trial-session-fixture"
BINDING = target_binding_key(TRIAL)
STAGE = "stage-session-fixture"
POLICY = SessionPolicy()


def snapshot(
    *,
    positions=None,
    opens=None,
    equity="25000",
    loss="0",
    violations=0,
    binding=BINDING,
    identity=True,
    complete=True,
):
    data = {
        "challenge": {"status": "active", "stageType": "EVALUATION"},
        "stage": {"type": "EVALUATION"},
        "metrics": {
            "currentLoss": loss,
            "currentDrawdown": "0",
            "equity": equity,
            "violationCount": violations,
        },
        "positions": positions or [],
        "openOrders": opens or [],
        "instrument": {
            "symbol": "BTCUSDT",
            "qtyStep": "0.001",
            "minOrderQty": "0.001",
            "maxMarketOrderQty": "1",
            "minNotional": "5",
            "tickSize": "0.1",
        },
        "completeness": {
            "positions": {"retrieval": "CONFIRMED" if complete else "UNKNOWN"},
            "openOrders": {
                "retrieval": "CONFIRMED" if complete else "UNKNOWN",
                "conditional": "CONFIRMED" if complete else "UNKNOWN",
            },
            "instrument": {"retrieval": "CONFIRMED"},
        },
    }
    return ReadSnapshot(
        stage_id=STAGE,
        loss=Decimal("0"),
        instrument_gate=instrument(),
        official_expiry=None,
        identity_verified=identity,
        data=data,
        blockers={},
        reasons=(),
        target_key=binding,
    )


def instrument(quantity=Decimal("0.001"), price=Decimal("50000")):
    return InstrumentGate(
        quantity, price, quantity * price, Decimal("50"), Decimal("0.2"), "PROVIDER",
    )


def base_state(**overrides):
    state = new_session_state(policy=POLICY, target_binding_key=BINDING, now=NOW)
    state.update(overrides)
    return state


class HistoryTransport:
    def __init__(self, *, net_pnl="-0.10", fail=False, complete=True):
        self.net_pnl = net_pnl
        self.fail = fail
        self.complete = complete
        self.calls = []

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        if name == "get_stage_trades":
            if self.fail:
                raise TimeoutError("history unavailable")
            return {
                "data": [{
                    "symbol": "BTCUSDT",
                    "side": "Buy",
                    "qty": "0.001",
                    "observedTime": NOW.isoformat(),
                    "netPnl": self.net_pnl,
                    "orderLinkId": "not-the-client-id",
                }],
                "totalPages": 1,
                "page": 1,
            }, "X"
        if name == "get_stage_metrics":
            return {
                "equityMetrics": {"equity": "25000", "currentLoss": "0.10"},
            }, "X"
        raise AssertionError(name)


def success_result(*, place=1, flat=True):
    return {
        "containment": {
            "contained": flat,
            "positionsFlat": flat,
            "openOrdersClear": flat,
            "positionObserved": True,
            "openOrderCount": 0,
            "closeState": "ACKNOWLEDGED",
        },
        "mutationCounts": {"place": place, "cancel": 0, "close": 0},
        "sendAttemptState": "SEND_RESULT_RECORDED",
        "orderAcceptance": True,
        "lifecycleStatus": "FLAT_CONFIRMED",
        "reconciliationErrorCode": None,
    }


class FakeCycleCoordinator:
    def __init__(self, owner, cycle, result):
        self.owner = owner
        self.cycle = cycle
        self.result = result

    def run(self):
        # A recorded send means the real coordinator takes the read-only resume
        # path, which never evaluates the new-entry gate.  A fresh cycle runs
        # the pre-send MM gate before any driver submission and persists the
        # stable order correlation id.
        if not send_journal_path(self.cycle["executionId"]).exists():
            gate = self.owner._make_pre_send_gate(self.cycle)
            gate(Preflight(STAGE, Decimal("0"), instrument()))
        result = self.result(self.cycle) if callable(self.result) else dict(self.result)
        return result


def make_coordinator(
    tmp_path,
    *,
    snap=None,
    result=None,
    transport=None,
    policy=POLICY,
    clock=lambda: NOW,
):
    store = SessionStore(root=tmp_path / "sessions")
    transport = transport or HistoryTransport()
    coord = SessionCoordinator(
        transport=transport,
        trial_public_id=TRIAL,
        expected_binding_key=BINDING,
        driver_builder=lambda _preflight, _admission: None,
        store=store,
        policy=policy,
        history_transport=transport,
        clock=clock,
        sleeper=lambda _seconds: None,
        confirmation_attempts=1,
        confirmation_delay=0,
    )
    coord._collect = lambda include_preview: (snap or snapshot())
    coord._cycle_coordinator = lambda cycle=None: FakeCycleCoordinator(
        coord, cycle, result or (lambda _c: success_result()),
    )
    return coord, store, transport


# -- policy and internal ids -------------------------------------------------
def test_policy_defaults_match_approved_plan():
    data = POLICY.to_dict()
    assert data["symbol"] == "BTCUSDT"
    assert data["side"] == "BUY"
    assert data["orderType"] == "MARKET"
    assert data["quantity"] == "0.001"
    assert data["leverage"] == "1"
    assert data["maxCycles"] == 3
    assert data["maxConcurrentPositions"] == 1
    assert data["lossBudgetUsdt"] == "1"
    assert data["maxSessionSeconds"] == 600


@pytest.mark.parametrize(
    "kwargs",
    [
        {"symbol": "ETHUSDT"},
        {"leverage": Decimal("2")},
        {"order_type": "LIMIT"},
        {"max_cycles": 4},
        {"quantity": Decimal("0.002") * 0},  # not positive
    ],
)
def test_policy_rejects_out_of_scope(kwargs):
    with pytest.raises((ValueError, TypeError)):
        SessionPolicy(**kwargs)


def test_execution_ids_are_internal_distinct_and_deterministic():
    cycle_one = cycle_id_for("hyro-session-20261126t182300z-abcdef12", 1)
    cycle_two = cycle_id_for("hyro-session-20261126t182300z-abcdef12", 2)
    assert cycle_one != cycle_two
    exec_one = execution_id_for("hyro-session-20261126t182300z-abcdef12", cycle_one)
    exec_one_again = execution_id_for("hyro-session-20261126t182300z-abcdef12", cycle_one)
    assert exec_one == exec_one_again
    assert exec_one.startswith("hyro-exec-")
    assert send_journal_path(exec_one).name == (
        f"cc_hyro_exec_{exec_one}_send_attempt.json"
    )


# -- MM gate ----------------------------------------------------------------
def test_mm_gate_allows_clean_flat_state():
    decision = evaluate_session_entry(
        snapshot=snapshot(),
        instrument=instrument(),
        policy=POLICY,
        state=base_state(),
        expected_binding_key=BINDING,
        now=NOW,
        pre_eval_at=NOW,
    )
    assert decision.allowed is True
    assert decision.decision == "ALLOW"
    assert decision.admission is not None and decision.admission.allowed is True


@pytest.mark.parametrize(
    "overrides, reason",
    [
        ({"snap_kwargs": {"identity": False}}, "HYRO_SESSION_TARGET_MISMATCH"),
        ({"snap_kwargs": {"binding": "0" * 32}}, "HYRO_SESSION_TARGET_MISMATCH"),
        ({"snap_kwargs": {"positions": [{"symbol": "BTCUSDT", "size": "0.001"}]}},
         "HYRO_SESSION_POSITION_PRESENT"),
        ({"snap_kwargs": {"opens": [{"symbol": "BTCUSDT"}]}},
         "HYRO_SESSION_OPEN_ORDERS_PRESENT"),
        ({"snap_kwargs": {"violations": 1}}, "HYRO_SESSION_TRIAL_VIOLATION"),
        ({"snap_kwargs": {"complete": False}}, "HYRO_POSITIONS_UNCONFIRMED"),
    ],
)
def test_mm_gate_blocks_or_unknowns(overrides, reason):
    kwargs = overrides.get("snap_kwargs", {})
    decision = evaluate_session_entry(
        snapshot=snapshot(**kwargs),
        instrument=instrument(),
        policy=POLICY,
        state=base_state(),
        expected_binding_key=BINDING,
        now=NOW,
        pre_eval_at=NOW,
    )
    assert decision.allowed is False
    assert decision.reason == reason or reason in decision.details


def test_mm_gate_rejects_missing_metrics_and_loss_budget():
    snap = snapshot()
    snap.data["metrics"] = None
    decision = evaluate_session_entry(
        snapshot=snap, instrument=instrument(), policy=POLICY,
        state=base_state(), expected_binding_key=BINDING, now=NOW,
    )
    assert decision.decision == "UNKNOWN"

    exhausted = base_state()
    exhausted["loss"]["remainingUsdt"] = "0"
    decision = evaluate_session_entry(
        snapshot=snapshot(), instrument=instrument(), policy=POLICY,
        state=exhausted, expected_binding_key=BINDING, now=NOW,
    )
    assert decision.decision == "BLOCK"
    assert decision.reason == "HYRO_SESSION_LOSS_BUDGET_EXHAUSTED"


def test_mm_gate_rejects_quantity_and_notional_mismatch():
    decision = evaluate_session_entry(
        snapshot=snapshot(), instrument=instrument(Decimal("0.002")),
        policy=POLICY, state=base_state(), expected_binding_key=BINDING, now=NOW,
    )
    assert decision.reason == "HYRO_SESSION_QUANTITY_MISMATCH"
    decision = evaluate_session_entry(
        snapshot=snapshot(), instrument=instrument(price=Decimal("200000")),
        policy=POLICY, state=base_state(), expected_binding_key=BINDING, now=NOW,
    )
    assert decision.reason == "HYRO_SESSION_NOTIONAL_CAP_EXCEEDED"


def test_mm_gate_rejects_stale_observation():
    decision = evaluate_session_entry(
        snapshot=snapshot(), instrument=instrument(), policy=POLICY,
        state=base_state(), expected_binding_key=BINDING, now=NOW,
        pre_eval_at=NOW - timedelta(seconds=120),
    )
    assert decision.decision == "UNKNOWN"
    assert decision.reason == "HYRO_SESSION_MM_SNAPSHOT_STALE"


# -- full session behaviour --------------------------------------------------
def test_three_cycle_session_completes_and_accrues_loss(tmp_path):
    coord, store, _transport = make_coordinator(tmp_path)
    report = coord.run(mode=MODE_NEW)
    assert report["status"] == SESSION_STATUS_COMPLETE
    assert report["counters"]["cyclesAttempted"] == 3
    assert report["counters"]["cyclesCompleted"] == 3
    assert report["counters"]["newOrders"] == 3
    assert report["loss"]["realizedNetLossUsdt"] == "0.30"
    assert report["loss"]["remainingUsdt"] == "0.70"
    assert report["loss"]["unknown"] is False
    saved = load_session_state(store.current_path)
    assert saved["status"] == SESSION_STATUS_COMPLETE
    assert len(saved["cycles"]) == 3
    for cycle in saved["cycles"]:
        assert cycle["orderLinkId"].startswith("hyro-")
        assert cycle["status"] == CYCLE_STATUS_COMPLETED
    assert report["venueFillProven"] is False
    assert report["protectiveOrderProven"] is False
    assert report["exitProven"] is False


def test_loss_budget_exhaustion_stops_before_next_send(tmp_path):
    coord, _store, _transport = make_coordinator(
        tmp_path, transport=HistoryTransport(net_pnl="-1.00"),
    )
    report = coord.run(mode=MODE_NEW)
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["stopReason"] == "HYRO_SESSION_LOSS_BUDGET_EXHAUSTED"
    assert report["counters"]["cyclesAttempted"] == 1
    assert report["counters"]["newOrders"] == 1
    assert report["loss"]["remainingUsdt"] == "0"


def test_session_loss_budget_pre_send_block_stops(tmp_path):
    coord, _store, _transport = make_coordinator(
        tmp_path, transport=HistoryTransport(net_pnl="-0.60"),
    )
    report = coord.run(mode=MODE_NEW)
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["stopReason"] == "HYRO_SESSION_SESSION_LOSS_BUDGET"
    assert report["counters"]["cyclesAttempted"] == 2
    assert report["counters"]["newOrders"] == 1


def test_time_limit_stops_new_cycles(tmp_path):
    policy = SessionPolicy(max_session_seconds=10)
    coord, _store, _transport = make_coordinator(tmp_path, policy=policy)
    report = coord.run(mode=MODE_NEW)
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["stopReason"] == "HYRO_SESSION_TIME_LIMIT"
    assert report["counters"]["cyclesAttempted"] == 0
    assert report["counters"]["newOrders"] == 0


def test_unknown_loss_stops_further_cycles(tmp_path):
    coord, _store, _transport = make_coordinator(
        tmp_path, transport=HistoryTransport(fail=True),
    )
    report = coord.run(mode=MODE_NEW)
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["stopReason"] == "HYRO_SESSION_LOSS_UNKNOWN"
    assert report["counters"]["cyclesAttempted"] == 1
    assert report["loss"]["unknown"] is True
    assert report["loss"]["remainingUsdt"] is None


def test_not_flat_cycle_sets_pending_and_blocks_new_cycles(tmp_path):
    coord, store, _transport = make_coordinator(
        tmp_path, result=lambda _c: success_result(flat=False),
    )
    report = coord.run(mode=MODE_NEW)
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["stopReason"] == "HYRO_SESSION_CYCLE_NOT_FLAT"
    assert report["pendingCycleId"] is not None
    assert report["counters"]["cyclesAttempted"] == 1
    assert report["loss"]["remainingUsdt"] is None
    saved = load_session_state(store.current_path)
    assert saved["cycles"][0]["status"] == CYCLE_STATUS_UNKNOWN


def test_send_marker_failure_blocks_without_leaking_cycle(tmp_path):
    coord, _store, _transport = make_coordinator(tmp_path)

    def failing_gate(_cycle):
        raise SessionError("HYRO_SESSION_STATE_WRITE_FAILED")

    coord._make_pre_send_gate = failing_gate
    report = coord.run(mode=MODE_NEW)
    # The failure happens before the send marker, so the cycle is BLOCKED and
    # the session stops; no new order was counted.
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["counters"]["newOrders"] == 0


# -- restart / resume / double launch ---------------------------------------
def test_ack_without_flat_position_does_not_complete_or_zero_the_loss(tmp_path):
    coord, _store, _transport = make_coordinator(tmp_path, result={
        "containment": {
            "contained": False,
            "positionsFlat": False,
            "openOrdersClear": False,
            "positionObserved": False,
            "openOrderCount": None,
            "closeState": "ACKNOWLEDGED",
        },
        "mutationCounts": {"place": 1, "cancel": 0, "close": 0},
        "sendAttemptState": "SEND_RESULT_RECORDED",
        "orderAcceptance": True,
        "lifecycleStatus": "ACK_ONLY",
        "reconciliationErrorCode": None,
    })
    report = coord.run(mode=MODE_NEW)
    cycle = report["cycles"][0]
    assert cycle["orderAcceptance"] is True
    assert cycle["positionObserved"] is False
    assert cycle["status"] == CYCLE_STATUS_UNKNOWN
    assert cycle["flat"] is False
    assert report["loss"]["unknown"] is True
    assert report["loss"]["remainingUsdt"] is None
    assert report["status"] != SESSION_STATUS_COMPLETE
    assert report["venueFillProven"] is False
    assert report["protectiveOrderProven"] is False
    assert report["exitProven"] is False


def test_partial_or_unknown_fill_does_not_complete_or_start_another_cycle(tmp_path):
    coord, store, transport = make_coordinator(tmp_path, result={
        "containment": {
            "contained": True,
            "positionsFlat": True,
            "openOrdersClear": True,
            "positionObserved": True,
            "openOrderCount": 0,
            "closeState": "PARTIAL",
        },
        "fillCompleteness": "PARTIAL",
        "protectiveState": "UNKNOWN",
        "mutationCounts": {"place": 1, "cancel": 0, "close": 0},
        "sendAttemptState": "SEND_RESULT_RECORDED",
        "orderAcceptance": True,
        "lifecycleStatus": "PARTIAL_FILL",
        "reconciliationErrorCode": None,
    })
    report = coord.run(mode=MODE_NEW)
    assert report["cycles"][0]["status"] == CYCLE_STATUS_UNKNOWN
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["pendingCycleId"] is not None
    assert report["venueFillProven"] is False
    assert report["protectiveOrderProven"] is False
    again = SessionCoordinator(
        transport=transport,
        trial_public_id=TRIAL,
        expected_binding_key=BINDING,
        driver_builder=coord.driver_builder,
        store=store,
        policy=POLICY,
        history_transport=transport,
        clock=lambda: NOW,
        sleeper=lambda _seconds: None,
        confirmation_attempts=1,
        confirmation_delay=0,
    )
    with pytest.raises(SessionError) as error:
        again.run(mode=MODE_NEW)
    assert error.value.safe_code == "HYRO_SESSION_PENDING_CYCLE"


def test_restart_reconciles_read_only_and_does_not_resume(tmp_path):
    # First run ends not-flat with a durable send marker.
    coord, store, transport = make_coordinator(
        tmp_path, result=lambda _c: success_result(flat=False),
    )
    first = coord.run(mode=MODE_NEW)
    execution_id = first["cycles"][0]["executionId"]
    send_journal_path(execution_id).parent.mkdir(parents=True, exist_ok=True)
    send_journal_path(execution_id).write_text(
        json.dumps({"phase": "SEND_RESULT_RECORDED", "stagePublicId": STAGE}),
        encoding="utf-8",
    )

    # A restart with the default reconcile mode reconciles and STOPS; it must
    # never start a new cycle or resend.
    resumed, _store2, _transport2 = make_coordinator(tmp_path)
    resumed._snapshot = snapshot()
    resumed._pre_eval_at = NOW
    report = resumed.run(mode=MODE_RECONCILE)
    assert report["status"] == SESSION_STATUS_STOPPED
    assert report["stopReason"] == "HYRO_SESSION_RESTART_RECONCILED_NO_AUTO_RESUME"
    assert report["counters"]["cyclesAttempted"] == 1
    assert report["reconcile"]["ok"] is True
    # Reconcile must not double-count the already-recorded send.
    assert report["counters"]["newOrders"] == 1


def test_new_mode_refuses_active_session(tmp_path):
    store = SessionStore(root=tmp_path / "sessions")
    store.save(new_session_state(policy=POLICY, target_binding_key=BINDING, now=NOW))
    with pytest.raises(SessionError, match="HYRO_SESSION_ALREADY_ACTIVE"):
        make_coordinator(tmp_path)[0].run(mode=MODE_NEW)


def test_resume_keeps_counters_and_does_not_reissue(tmp_path):
    # Simulate a durable ACTIVE session with one completed cycle.
    store = SessionStore(root=tmp_path / "sessions")
    state = new_session_state(policy=POLICY, target_binding_key=BINDING, now=NOW)
    state["counters"]["cyclesAttempted"] = 1
    state["counters"]["cyclesCompleted"] = 1
    state["counters"]["newOrders"] = 1
    state["loss"]["realizedNetLossUsdt"] = "0.10"
    state["loss"]["remainingUsdt"] = "0.90"
    state["launchCount"] = 1
    state["revision"] = 3
    state["sequence"] = 3
    store.save(state)

    coord, _store2, _transport2 = make_coordinator(tmp_path)
    report = coord.run(mode=MODE_RESUME)
    assert report["counters"]["cyclesAttempted"] == 3
    assert report["counters"]["newOrders"] == 3
    assert report["loss"]["realizedNetLossUsdt"] == "0.30"
    saved = load_session_state(store.current_path)
    assert saved["launchCount"] == 2


def test_session_lock_rejects_concurrent_launch(tmp_path):
    lock_path = tmp_path / ".session.lock"
    with SessionLock(lock_path):
        with pytest.raises(SessionError, match="HYRO_SESSION_ALREADY_ACTIVE"):
            with SessionLock(lock_path):
                pass


# -- persistence ------------------------------------------------------------
def test_atomic_write_serializes_decimal_and_rejects_corruption(tmp_path):
    path = tmp_path / "state.json"
    atomic_write_json(path, {"amount": Decimal("0.001"), "nested": {"at": NOW}})
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["amount"] == "0.001"

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text('{"version": 1, "version": 1}', encoding="utf-8")
    with pytest.raises(SessionError, match="HYRO_SESSION_STATE_CORRUPT"):
        load_session_state(corrupt)


def test_isolated_mm_config_is_paper_and_does_not_touch_production():
    config = build_isolated_mm_config()
    assert config is not None
    assert getattr(config, "trading_mode", getattr(config, "mode", None)) in (
        None, TradingMode.PAPER,
    )
    # The isolated store lives under the repository tmp evidence tree.
    store = SessionStore()
    assert "hyro_sessions" in str(store.root)
    assert not str(store.root).startswith("/opt")
