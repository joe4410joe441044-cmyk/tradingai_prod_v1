import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.prop_trading.hyro_bounded_trial_runner import AttemptJournal, BoundedTrialCoordinator, BoundedTrialError, CloseAttemptJournal, OwnerRunLock, cycle_client_order_id, target_binding_key, unresolved_prior_execution, validate_execution_id
from backend.execution.adapter_contracts import AdapterCapabilities, CapabilityState
from backend.execution.hyro_mcp_http_transport import HyroMcpErrorClassification, HyroMcpHttpError
from scripts import cc_hyro_bounded_trial_runner as runner_script
from scripts.cc_hyro_bounded_trial_runner import NormalBotManagerDriver

NOW = datetime(2026, 11, 18, tzinfo=timezone.utc)
EXPIRY = datetime(2026, 11, 19, tzinfo=timezone.utc)
TRIAL, STAGE = "trial-fixture", "stage-fixture"
EXEC_TEST_ID = "hyro-exec-test-0001"


def _trial_configuration_authority():
    """The governing contract the bound fixture account arms under (FIX-U1)."""

    return lambda: {
        "key": "HYROTRADER|CORE|PHASE_1|acc_20000000000040008000000000000002",
        "revision": 1,
    }


@pytest.fixture(autouse=True)
def _isolated_hyro_state(tmp_path, monkeypatch):
    """Never leave a durable journal marker in the worktree.

    The fixture also makes the explicit operation-account choice the real
    driver now requires: a durable root without a bound account refuses to
    start.
    """
    state_root = tmp_path / "hyro-state"
    # The operator-owned durable root must already exist; the binding store
    # deliberately refuses to invent a directory it was pointed at.
    state_root.mkdir(mode=0o700, exist_ok=True)
    monkeypatch.setenv("TRADINGAI_HYRO_STATE_DIR", str(state_root))
    from backend.accounts.models import (
        AccountType,
        ExecutionMode,
        ExecutionVenue,
        PropPhase,
        PropProgram,
    )
    from backend.prop_trading.execution_account_binding import resolve_store

    store = resolve_store()
    assert store is not None
    status, _snapshot = store.bind(
        account_id="acc_20000000000040008000000000000002",
        account_type=AccountType.PROP,
        execution_mode=ExecutionMode.EXTERNAL_SIMULATION,
        execution_venue=ExecutionVenue.HYRO_MCP,
        prop_program=PropProgram.HYROTRADER,
        prop_phase=PropPhase.FREE_TRIAL,
        expected_revision=0,
    )
    assert status.value == "SAVED"


def confirmed_capabilities():
    """Confirmed capabilities so the real-driver test exercises the send path.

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


class Transport:
    def __init__(self, *, open_after=False, position_after=False, ambiguous=False, loss="0", loss_after=None, monitor_fails=False, position_quantity="0.001", close_effect="flat", positions_fail_after=False, position_symbol="BTCUSDT", position_side="Buy"):
        self.calls, self.open_after, self.position_after = [], open_after, position_after
        self.ambiguous, self.loss, self.loss_after, self.cancelled, self.closed = ambiguous, loss, loss_after, False, False
        self.last_order_link_id = None
        self.monitor_fails = monitor_fails
        self.position_quantity = position_quantity
        self.close_effect = close_effect
        self.positions_fail_after = positions_fail_after
        self.position_symbol = position_symbol
        self.position_side = position_side

    def initialize_and_list_tools(self):
        read = {"get_challenge": ["challengePublicId"], "get_stage_metrics": ["stagePublicId"]}
        trade = {"get_instruments": ["challengePublicId"], "preview_order": ["challengePublicId", "symbol", "side", "orderType", "qty"], "place_order": ["challengePublicId", "symbol", "side", "orderType", "qty"], "list_open_orders": ["challengePublicId"], "list_positions": ["challengePublicId"], "cancel_order": ["challengePublicId", "symbol"], "cancel_all_orders": ["challengePublicId"], "close_position": ["challengePublicId", "symbol"]}
        tools = [SimpleNamespace(name=name, description="read only", input_schema={"type": "object", "required": required}) for name, required in read.items()]
        tools += [SimpleNamespace(name=name, description=("List resting / untriggered orders with nextPageCursor (requires the `trade` scope)" if name == "list_open_orders" else "requires the `trade` scope"), input_schema={"type": "object", "required": required}) for name, required in trade.items()]
        return SimpleNamespace(tools=tools)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        submitted = any(call[0] in {"driver-submit", "place_order"} for call in self.calls)
        if name == "get_challenge": return {"publicId": TRIAL, "status": "active", "currentStage": {"publicId": STAGE, "type": "EVALUATION"}}, "X"
        if name == "get_stage_metrics":
            if self.monitor_fails and any(call[0] in {"driver-submit", "place_order"} for call in self.calls): raise TimeoutError
            current_loss = self.loss_after if self.loss_after is not None and submitted else self.loss
            return {"equityMetrics": {"currentDrawdown": "0", "currentLoss": current_loss}, "violations": []}, "X"
        if name == "get_instruments": return {"data": [{"symbol": "BTCUSDT", "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001", "maxOrderQty": "2", "maxMktOrderQty": "1", "minNotionalValue": "5"}, "priceFilter": {"tickSize": "0.1"}}]}, "X"
        if name == "preview_order": return {"estimatedFillPrice": "50000", "notional": "50", "initialMargin": "50", "allInCost": "0.2"}, "X"
        if name == "place_order":
            self.last_order_link_id = arguments["orderLinkId"]
            return {"orderId": "order-fixture", "orderLinkId": self.last_order_link_id}, "X"
        if name == "list_open_orders":
            observed_client_id = self.last_order_link_id or "client-fixture"
            for call_name, call_args in reversed(self.calls):
                if call_name == "driver-submit" and call_args.get("clientOrderId"):
                    observed_client_id = call_args["clientOrderId"]
                    break
            rows = [{"orderId": "order-fixture", "orderLinkId": observed_client_id}] if submitted and self.open_after and not self.cancelled else []
            return {"data": rows, "nextPageCursor": ""}, "X"
        if name == "list_positions":
            if self.positions_fail_after and submitted:
                raise TimeoutError("position read timed out")
            exposed = submitted and self.position_after and not self.closed
            size = self.position_quantity if exposed else "0"
            if arguments.get("symbol"): return {"data": [{"symbol": self.position_symbol, "side": self.position_side, "size": size if self.position_symbol == "BTCUSDT" else "0", "positionIdx": 0, "leverage": "1"}]}, "X"
            return {"data": [{"symbol": self.position_symbol, "side": self.position_side, "size": self.position_quantity, "positionIdx": 0, "leverage": "1"}]} if exposed else {"data": []}, "X"
        if name == "cancel_order":
            self.cancelled = True
            if self.ambiguous: raise TimeoutError
            return {"accepted": True}, "X"
        if name == "close_position":
            if self.close_effect == "flat":
                self.closed = True
            if self.ambiguous or self.close_effect == "unknown":
                raise TimeoutError
            return {"accepted": True}, "X"
        raise AssertionError(name)


class Driver:
    def __init__(self, transport, *, unknown=False, stop_fails=False): self.transport, self.unknown, self.stop_fails = transport, unknown, stop_fails
    def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
        self.transport.calls.append(("driver-submit", {"quantity": str(quantity), "price": str(reference_price), "clientOrderId": client_order_id}))
        return {"orderAttempted": True, "orderAccepted": not self.unknown, "clientOrderId": client_order_id or "client-fixture"}
    def stop_new_entries(self):
        if self.stop_fails: raise RuntimeError("stop")
        return {"stopped": True}


def subject(transport, **options):
    return BoundedTrialCoordinator(transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY, clock=lambda: NOW, driver_factory=lambda _: Driver(transport, **options))


def test_one_shot_uses_minimum_and_finishes_flat():
    transport = Transport()
    result = subject(transport).run()
    submit = next(a for n, a in transport.calls if n == "driver-submit")
    assert submit["quantity"] == "0.001"
    assert result["mutationCounts"] == {"place": 1, "cancel": 0, "close": 0}
    assert result["containment"]["contained"] is True
    assert result["fillState"] == "UNKNOWN"


def test_inventory_contract_mismatch_stops_before_account_read():
    transport = Transport()
    discovery = transport.initialize_and_list_tools()
    discovery.tools[0].input_schema["required"] = []
    transport.initialize_and_list_tools = lambda: discovery
    with pytest.raises(BoundedTrialError, match="HYRO_BOUNDED_TOOL_CONTRACT_MISMATCH"):
        subject(transport).run()
    assert transport.calls == []


def test_owner_state_is_private_and_value_free(tmp_path, monkeypatch):
    monkeypatch.setattr(runner_script, "REPO_ROOT", tmp_path)
    path = runner_script._write_owner_state({"status": "COMPLETE", "fillState": "UNKNOWN"})
    assert path.stat().st_mode & 0o777 == 0o600
    assert path.read_text(encoding="utf-8") == '{"fillState": "UNKNOWN", "status": "COMPLETE"}\n'


def test_partial_exposure_cancel_close_once_despite_ambiguous_results():
    transport = Transport(open_after=True, position_after=True, ambiguous=True)
    result = subject(transport, unknown=True).run()
    assert result["mutationCounts"] == {"place": 1, "cancel": 1, "close": 1}
    assert result["containment"]["contained"] is True
    assert len([c for c in transport.calls if c[0] == "cancel_order"]) == 1
    assert len([c for c in transport.calls if c[0] == "close_position"]) == 1


def test_stop_conflict_never_reports_contained():
    result = subject(Transport(), stop_fails=True).run()
    assert result["containment"]["stopConfirmed"] is False
    assert result["containment"]["contained"] is False


def test_loss_threshold_is_observed_without_extra_order():
    result = subject(Transport(loss="0", loss_after="25")).run()
    assert result["containment"]["lossThresholdReached"] is True
    assert result["mutationCounts"]["place"] == 1


def test_monitor_failure_still_stops_and_verifies_containment():
    result = subject(Transport(monitor_fails=True)).run()
    assert result["containment"]["lossThresholdReached"] is None
    assert result["containment"]["contained"] is True


def test_expired_and_over_cap_fail_before_submit():
    expired = BoundedTrialCoordinator(transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=NOW, clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"))
    with pytest.raises(BoundedTrialError, match="HYRO_TRIAL_EXPIRED"): expired.run()
    transport = Transport(); original = transport.call_tool_object
    def too_large(name, arguments):
        payload, fmt = original(name, arguments)
        return ({**payload, "notional": "101"}, fmt) if name == "preview_order" else (payload, fmt)
    transport.call_tool_object = too_large
    with pytest.raises(BoundedTrialError, match="HYRO_ACCEPTANCE_CAP_EXCEEDED"): subject(transport).run()


def test_preview_below_minimum_notional_is_blocked_before_submit():
    transport = Transport(); original = transport.call_tool_object
    def below_minimum(name, arguments):
        payload, fmt = original(name, arguments)
        return ({**payload, "notional": "4"}, fmt) if name == "preview_order" else (payload, fmt)
    transport.call_tool_object = below_minimum
    with pytest.raises(BoundedTrialError, match="HYRO_MINIMUM_NOTIONAL_NOT_MET"): subject(transport).run()
    assert not any(name == "driver-submit" for name, _arguments in transport.calls)


def test_read_only_collection_runs_without_expiry_and_preserves_state():
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    assert snapshot.stage_id == STAGE
    assert snapshot.identity_verified is True
    assert snapshot.data["instrument"]["minOrderQty"] == "0.001"
    assert snapshot.data["positions"] is not None
    assert snapshot.data["openOrders"] is not None
    assert snapshot.data["preview"]["estimatedNotional"] == "50"
    assert snapshot.reasons == ()
    assert [
        name for name, _arguments in transport.calls
        if name in {"place_order", "cancel_order", "close_position", "set_trading_stop"}
    ] == []


def test_diagnostics_only_collection_skips_preview_call():
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only(include_preview=False)
    assert snapshot.data["preview"] is None
    assert snapshot.instrument_gate is None
    assert "preview" not in snapshot.blockers
    assert [name for name, _arguments in transport.calls if name == "preview_order"] == []


def test_preflight_does_not_require_manual_expiry_when_official_state_is_confirmed():
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    preflight = coordinator.preflight()
    assert preflight.stage_public_id == STAGE
    assert preflight.instrument.quantity == Decimal("0.001")
    assert any(name == "get_challenge" for name, _arguments in transport.calls)


def test_halted_challenge_blocks_preflight():
    transport = Transport()
    original = transport.call_tool_object

    def halted(name, arguments):
        payload, fmt = original(name, arguments)
        if name == "get_challenge":
            return ({**payload, "status": "halted"}, fmt)
        return (payload, fmt)

    transport.call_tool_object = halted
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_CHALLENGE_NOT_ACTIVE"):
        coordinator.preflight()


def test_preview_reference_only_builds_local_estimate_without_zero_fill():
    transport = Transport()
    original = transport.call_tool_object

    def reference_only(name, arguments):
        payload, fmt = original(name, arguments)
        if name == "preview_order":
            return ({"estimatedFillPrice": "50000"}, fmt)
        return (payload, fmt)

    transport.call_tool_object = reference_only
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    gate = snapshot.instrument_gate
    assert gate is not None
    assert gate.notional == Decimal("50")
    assert gate.notional_basis == "LOCAL_ESTIMATE"
    assert gate.initial_margin is None
    assert gate.all_in_cost is None
    assert snapshot.data["orderPlan"]["notionalBasis"] == "LOCAL_ESTIMATE"
    assert snapshot.data["orderPlan"]["providerNotional"] is None
    assert "preview" not in snapshot.blockers


def test_target_binding_key_is_safe_digest():
    coordinator = BoundedTrialCoordinator(
        transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    assert snapshot.target_key
    assert TRIAL not in snapshot.target_key
    assert snapshot.target_key == coordinator.collect_read_only().target_key


def test_read_only_collection_preserves_partial_results_on_mid_failure():
    transport = Transport()
    original = transport.call_tool_object

    def failing(name, arguments):
        if name == "get_stage_metrics":
            raise TimeoutError
        return original(name, arguments)

    transport.call_tool_object = failing
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    assert snapshot.data["challenge"] is not None
    assert snapshot.data["stage"] is not None
    assert snapshot.data["metrics"] is None
    assert snapshot.data["positions"] is not None
    assert snapshot.data["instrument"] is not None
    assert snapshot.blockers["metrics"] == "HYRO_READ_METRICS_FAILED"
    assert snapshot.stage_id == STAGE


def test_read_only_collection_preserves_transport_safe_code():
    transport = Transport()
    original = transport.call_tool_object

    def failing(name, arguments):
        if name == "get_challenge":
            raise HyroMcpHttpError("HYRO_MCP_AUTH_REJECTED")
        return original(name, arguments)

    transport.call_tool_object = failing
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    assert snapshot.data["challenge"] is None
    assert snapshot.blockers["challenge"] == "HYRO_MCP_AUTH_REJECTED"
    assert snapshot.identity_verified is False


def test_unconfirmed_expiry_field_is_not_treated_as_official():
    transport = Transport()
    original = transport.call_tool_object

    def with_expiry(name, arguments):
        payload, result_format = original(name, arguments)
        if name == "get_challenge":
            return ({**payload, "expiresAt": "2026-11-19T00:00:00Z"}, result_format)
        return (payload, result_format)

    transport.call_tool_object = with_expiry
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    assert coordinator.collect_read_only().official_expiry is None


def test_configured_official_expiry_field_is_parsed(monkeypatch):
    import backend.prop_trading.hyro_bounded_trial_runner as runner_module

    monkeypatch.setattr(runner_module, "CONFIRMED_OFFICIAL_EXPIRY_FIELDS", ("expiresAt",))
    transport = Transport()
    original = transport.call_tool_object

    def with_expiry(name, arguments):
        payload, result_format = original(name, arguments)
        if name == "get_challenge":
            return ({**payload, "expiresAt": "2026-11-19T00:00:00Z"}, result_format)
        return (payload, result_format)

    transport.call_tool_object = with_expiry
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    assert coordinator.collect_read_only().official_expiry == datetime(2026, 11, 19, tzinfo=timezone.utc)


def test_official_expiry_from_mismatched_challenge_is_not_confirmed(monkeypatch):
    import backend.prop_trading.hyro_bounded_trial_runner as runner_module

    monkeypatch.setattr(runner_module, "CONFIRMED_OFFICIAL_EXPIRY_FIELDS", ("expiresAt",))
    transport = Transport()
    original = transport.call_tool_object

    def mismatched(name, arguments):
        payload, result_format = original(name, arguments)
        if name == "get_challenge":
            return ({
                **payload,
                "publicId": "other-trial",
                "expiresAt": "2026-11-19T00:00:00Z",
            }, result_format)
        return (payload, result_format)

    transport.call_tool_object = mismatched
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    assert snapshot.identity_verified is False
    assert snapshot.official_expiry is None


def test_read_only_collection_propagates_interrupt():
    transport = Transport()
    original = transport.call_tool_object

    def interrupted(name, arguments):
        if name == "get_stage_metrics":
            raise KeyboardInterrupt
        return original(name, arguments)

    transport.call_tool_object = interrupted
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    with pytest.raises(KeyboardInterrupt):
        coordinator.collect_read_only()


def test_duplicate_owner_lock_is_rejected(tmp_path):
    path = Path(tmp_path) / "runner.lock"
    with OwnerRunLock(path):
        with pytest.raises(BoundedTrialError, match="HYRO_BOUNDED_RUN_ALREADY_ACTIVE"):
            with OwnerRunLock(path):
                pass


def test_real_runner_driver_uses_normal_manager_path_once():
    transport = Transport(open_after=True)
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW,
        driver_factory=lambda preflight: NormalBotManagerDriver(
            preflight=preflight, transport=transport, trial_id=TRIAL,
            capabilities=confirmed_capabilities(),
            # FIX-U1: a driver cannot arm without a governing configuration.
            configuration_authority=_trial_configuration_authority(),
        ),
    )
    result = coordinator.run()
    assert result["mutationCounts"] == {"place": 1, "cancel": 1, "close": 0}
    place = [call for call in transport.calls if call[0] == "place_order"]
    assert len(place) == 1
    arguments = place[0][1]
    assert arguments["symbol"] == "BTCUSDT"
    assert arguments["side"] == "Buy"
    assert arguments["orderType"] == "Market"
    assert arguments["qty"] == "0.001"
    assert arguments["reduceOnly"] is False
    assert arguments["orderLinkId"].startswith("hyro-")
    assert result["containment"]["contained"] is True


def test_read_only_collection_preserves_safe_error_classification():
    transport = Transport()
    original = transport.call_tool_object

    def failing(name, arguments):
        if name == "list_positions":
            raise HyroMcpHttpError(
                "HYRO_MCP_TOOL_REPORTED_ERROR",
                classification=HyroMcpErrorClassification(
                    "AUTH_SCOPE", "LOW", ("MCP_TOOL_IS_ERROR", "MESSAGE_HINT"),
                ),
            )
        return original(name, arguments)

    transport.call_tool_object = failing
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver"),
    )
    snapshot = coordinator.collect_read_only()
    assert snapshot.blockers["positions"] == "HYRO_MCP_TOOL_REPORTED_ERROR"
    assert snapshot.error_classifications["positions"] == {
        "category": "AUTH_SCOPE",
        "confidence": "LOW",
        "evidence": ("MCP_TOOL_IS_ERROR", "MESSAGE_HINT"),
    }


def test_preview_notional_inconsistent_with_quantity_and_price_is_blocked():
    transport = Transport(); original = transport.call_tool_object
    def inconsistent(name, arguments):
        payload, fmt = original(name, arguments)
        return ({**payload, "notional": "25"}, fmt) if name == "preview_order" else (payload, fmt)
    transport.call_tool_object = inconsistent
    with pytest.raises(BoundedTrialError, match="HYRO_PREVIEW_NOTIONAL_MISMATCH"): subject(transport).run()
    assert not any(name == "driver-submit" for name, _arguments in transport.calls)


def test_minimum_above_limit_maximum_is_invalid():
    transport = Transport(); original = transport.call_tool_object
    def smaller_limit_max(name, arguments):
        payload, fmt = original(name, arguments)
        if name == "get_instruments":
            payload["data"][0]["lotSizeFilter"]["maxOrderQty"] = "0.0005"
        return payload, fmt
    transport.call_tool_object = smaller_limit_max
    with pytest.raises(BoundedTrialError, match="HYRO_INSTRUMENT_MINIMUM_INVALID"): subject(transport).run()
    assert not any(name == "place_order" for name, _arguments in transport.calls)


def test_persistent_attempt_blocks_second_send_after_restart(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")
    first = Transport()
    result = BoundedTrialCoordinator(
        transport=first, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(first),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    ).run()
    assert result["mutationCounts"] == {"place": 1, "cancel": 0, "close": 0}
    assert journal.has_attempt() is True

    second = Transport()
    resumed = BoundedTrialCoordinator(
        transport=second, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver must not run"),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    ).run()
    assert resumed["preflight"] == "PREVIOUS_ATTEMPT_RECORDED"
    assert resumed["orderAcceptance"] == "UNKNOWN"
    assert resumed["containment"]["contained"] is True
    assert not any(name == "driver-submit" for name, _arguments in second.calls)
    assert not any(name == "place_order" for name, _arguments in second.calls)
    assert any(name == "list_positions" for name, _arguments in second.calls)


def test_attempt_marker_written_before_submit_and_is_owner_only(tmp_path):
    journal_path = Path(tmp_path) / "attempt.json"
    journal = AttemptJournal(journal_path)
    seen = {}

    class ProbeDriver(Driver):
        def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
            seen["exists"] = journal_path.exists()
            seen["mode"] = journal_path.stat().st_mode & 0o777
            seen["payload"] = json.loads(journal_path.read_text(encoding="utf-8"))
            return super().submit_one_buy_market(
                quantity=quantity, reference_price=reference_price,
                client_order_id=client_order_id,
            )

    transport = Transport()
    BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: ProbeDriver(transport),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    ).run()
    assert seen["exists"] is True
    assert seen["mode"] == 0o600
    assert seen["payload"]["phase"] == "SEND_STARTED"
    assert seen["payload"]["quantity"] == "0.001"
    assert TRIAL not in json.dumps(seen["payload"])


def test_verify_target_binding_rejects_unapproved_trial(monkeypatch):
    expected = runner_script.target_binding_key(TRIAL)
    monkeypatch.setattr(runner_script, "EXPECTED_TARGET_BINDING_KEY", expected)
    assert runner_script.verify_target_binding(TRIAL) == expected
    monkeypatch.setattr(runner_script, "EXPECTED_TARGET_BINDING_KEY", "0" * 32)
    with pytest.raises(BoundedTrialError, match="HYRO_TARGET_BINDING_MISMATCH"):
        runner_script.verify_target_binding(TRIAL)


def test_collect_owner_inputs_prompts_exactly_two_and_rejects_empty(monkeypatch):
    prompts = []
    monkeypatch.setattr(
        runner_script.getpass, "getpass",
        lambda prompt="": prompts.append(prompt) or "fixture",
    )
    assert runner_script._collect_owner_inputs() == ("fixture", "fixture")
    assert prompts == [
        "Hyro Trading ON token (hidden): ",
        "Hyro Trial public ID (hidden): ",
    ]
    assert not any("OFF" in prompt or "expiry" in prompt.lower() for prompt in prompts)

    monkeypatch.setattr(runner_script.getpass, "getpass", lambda prompt="": "")
    with pytest.raises(BoundedTrialError, match="HYRO_BOUNDED_INPUT_REQUIRED"):
        runner_script._collect_owner_inputs()


def test_preflight_failure_diagnostics_are_pre_send_and_leave_no_journal(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")
    transport = Transport()
    original = transport.call_tool_object

    def halted(name, arguments):
        payload, fmt = original(name, arguments)
        if name == "get_challenge":
            return ({**payload, "status": "halted"}, fmt)
        return (payload, fmt)

    transport.call_tool_object = halted
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=None,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("driver must not run"),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    )
    with pytest.raises(BoundedTrialError, match="HYRO_CHALLENGE_NOT_ACTIVE"):
        coordinator.run()
    diag = coordinator.diagnostics()
    assert diag["failureStage"] == "PRE_SEND"
    assert diag["sendAttemptState"] == "NOT_STARTED"
    assert diag["attemptCounters"] == {"place": 0, "cancel": 0, "close": 0}
    assert diag["safeErrorCode"] == "HYRO_CHALLENGE_NOT_ACTIVE"
    assert diag["rawResponseStored"] is False
    assert journal.has_attempt() is False


def test_post_send_timeout_is_outcome_unknown_and_blocks_retry(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")

    class TimeoutDriver(Driver):
        def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
            self.transport.calls.append(
                ("driver-submit", {"quantity": str(quantity), "price": str(reference_price)})
            )
            raise TimeoutError("ambiguous")

    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: TimeoutDriver(transport),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    )
    result = coordinator.run()
    diag = coordinator.diagnostics()
    assert result["sendAttemptState"] == "OUTCOME_UNKNOWN"
    assert result["containment"]["contained"] is True
    assert diag["failureStage"] == "COMPLETE"
    assert diag["sendAttemptState"] == "OUTCOME_UNKNOWN"
    assert diag["attemptCounters"]["place"] == 1
    assert diag["safeErrorCode"] == "HYRO_ENTRY_LOCAL_EXCEPTION_AFTER_SEND"
    assert journal.has_attempt() is True
    assert journal.read()["sendAttemptState"] == "OUTCOME_UNKNOWN"
    assert not any(name == "place_order" for name, _arguments in transport.calls)

    second = Transport()
    resumed = BoundedTrialCoordinator(
        transport=second, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    ).run()
    assert resumed["preflight"] == "PREVIOUS_ATTEMPT_RECORDED"
    assert not any(name == "driver-submit" for name, _arguments in second.calls)


def test_interrupt_during_send_marks_attempt_and_keeps_journal(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")

    class InterruptDriver(Driver):
        def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
            raise KeyboardInterrupt

    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: InterruptDriver(transport),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    )
    with pytest.raises(KeyboardInterrupt):
        coordinator.run()
    diag = coordinator.diagnostics()
    assert diag["safeErrorCode"] == "HYRO_BOUNDED_RUN_INTERRUPTED"
    assert diag["failureStage"] == "SEND_ATTEMPTED_OUTCOME_UNKNOWN"
    assert diag["sendAttemptState"] == "SEND_STARTED"
    assert journal.has_attempt() is True


def test_failure_payload_is_secret_free_and_names_state_location(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")

    class TimeoutDriver(Driver):
        def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
            raise TimeoutError("ambiguous")

    coordinator = BoundedTrialCoordinator(
        transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: TimeoutDriver(Transport()),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    )

    def read_failure(*_args, **_kwargs):
        raise TimeoutError("reconciliation read failed")

    coordinator._reconcile_and_contain = read_failure
    with pytest.raises(TimeoutError):
        coordinator.run()
    payload = runner_script._failure_payload(
        stage="PREFLIGHT", safe_code="HYRO_BOUNDED_RUN_FAILED",
        binding="a" * 32, coordinator=coordinator,
    )
    assert payload["status"] == "FAILED_SAFE"
    assert payload["failureStage"] == "SEND_ATTEMPTED_OUTCOME_UNKNOWN"
    assert payload["safeErrorCode"] == "HYRO_BOUNDED_RUN_FAILED"
    assert payload["orderAcceptance"] == "UNKNOWN"
    assert payload["attemptCounters"]["place"] == 1
    assert payload["attemptJournalPath"] == str(journal.path)
    assert payload["rawResponseStored"] is False
    assert TRIAL not in json.dumps(payload)


def test_mutation_ceilings_are_one_place_one_cancel_one_close():
    transport = Transport(open_after=True, position_after=True, ambiguous=True)
    result = subject(transport, unknown=True).run()
    assert len([c for c in transport.calls if c[0] == "driver-submit"]) == 1
    assert len([c for c in transport.calls if c[0] == "cancel_order"]) == 1
    assert len([c for c in transport.calls if c[0] == "close_position"]) == 1
    assert result["mutationCounts"] == {"place": 1, "cancel": 1, "close": 1}


def _main_fixture(monkeypatch, tmp_path):
    class _TtyProxy:
        def __init__(self, inner):
            self._inner = inner

        def isatty(self):
            return True

        def write(self, data):
            return self._inner.write(data)

        def flush(self):
            return self._inner.flush()

    monkeypatch.setattr(runner_script, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(runner_script.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(runner_script.sys, "stderr", _TtyProxy(runner_script.sys.stderr))
    monkeypatch.setattr(runner_script, "_print_scope_and_confirm", lambda: None)
    monkeypatch.setattr(
        runner_script, "EXPECTED_TARGET_BINDING_KEY",
        runner_script.target_binding_key(TRIAL),
    )
    prompts = []

    def fake_getpass(prompt=""):
        prompts.append(prompt)
        return ["on-token", TRIAL][len(prompts) - 1]

    monkeypatch.setattr(runner_script.getpass, "getpass", fake_getpass)
    transports = []

    class FakeTransport:
        def __init__(self, config, credential, allowed_tool_names=()):
            self.config = config
            self.credential = credential
            self.allowed_tool_names = tuple(allowed_tool_names)
            transports.append(self)

        def call_tool_object(self, name, arguments):
            return ({
                "publicId": TRIAL, "status": "active",
                "currentStage": {"publicId": STAGE, "type": "EVALUATION"},
            }, "X")

        def initialize_and_list_tools(self):
            return SimpleNamespace(tools=[])

    monkeypatch.setattr(runner_script, "HyroMcpHttpTransport", FakeTransport)
    written = []
    monkeypatch.setattr(
        runner_script, "_write_owner_state",
        lambda payload: written.append(payload) or (tmp_path / "state.json"),
    )
    return prompts, transports, written


def test_main_uses_only_two_inputs_and_on_token_for_read_and_trade(monkeypatch, tmp_path):
    prompts, transports, written = _main_fixture(monkeypatch, tmp_path)

    class FakeCoordinator:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.attempts = {"place": 1, "cancel": 0, "close": 0}
            self.send_attempt_state = "RESULT_RECORDED"

        def run(self):
            return {
                "orderAcceptance": True, "orderIdentity": "CONFIRMED",
                "containment": {"contained": True},
                "mutationCounts": {"place": 1, "cancel": 0, "close": 0},
            }

        def diagnostics(self):
            return {"attemptJournalPath": str(self.kwargs["attempt_journal"].path)}

    monkeypatch.setattr(runner_script, "BoundedTrialCoordinator", FakeCoordinator)
    assert runner_script.main() == 0
    assert prompts == [
        "Hyro Trading ON token (hidden): ",
        "Hyro Trial public ID (hidden): ",
    ]
    assert all(t.config.credential_reference == "HYRO_MCP_TRADING_TOKEN" for t in transports)
    assert transports[0].allowed_tool_names == ("get_challenge",)
    assert "place_order" in transports[1].allowed_tool_names
    assert written and written[0]["failureStage"] == "COMPLETE"
    assert written[0]["attemptCounters"]["place"] == 1
    assert written[0]["rawResponseStored"] is False


def test_main_persists_safe_diagnostics_on_failure(monkeypatch, tmp_path, capsys):
    _prompts, _transports, written = _main_fixture(monkeypatch, tmp_path)

    class FailingCoordinator:
        def __init__(self, **_kwargs):
            self.attempts = {"place": 1, "cancel": 0, "close": 0}
            self.send_attempt_state = "SEND_STARTED"

        def run(self):
            raise TimeoutError("ambiguous")

        def diagnostics(self):
            return {
                "failureStage": "SEND_ATTEMPTED_OUTCOME_UNKNOWN",
                "sendAttemptState": "SEND_STARTED",
                "safeErrorCode": None,
                "attemptCounters": {"place": 1, "cancel": 0, "close": 0},
                "mutationCounts": {"place": 0, "cancel": 0, "close": 0},
                "attemptJournalPath": "/tmp/attempt.json",
            }

    monkeypatch.setattr(runner_script, "BoundedTrialCoordinator", FailingCoordinator)
    assert runner_script.main() == 2
    payload = written[0]
    assert payload["status"] == "FAILED_SAFE"
    assert payload["failureStage"] == "SEND_ATTEMPTED_OUTCOME_UNKNOWN"
    assert payload["safeErrorCode"] == "HYRO_BOUNDED_RUN_FAILED"
    assert payload["orderAcceptance"] == "UNKNOWN"
    assert payload["rawResponseStored"] is False
    captured = capsys.readouterr()
    assert "OWNER_STATE_PATH=" in captured.out
    assert "FAILED_SAFE_CODE=HYRO_BOUNDED_RUN_FAILED" in captured.err


def test_provider_success_then_local_exception_still_reconciles_and_closes(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")
    close_journal = CloseAttemptJournal(Path(tmp_path) / "close.json")

    class PostProviderFailDriver(Driver):
        def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
            self.transport.calls.append(
                ("driver-submit", {"quantity": str(quantity), "price": str(reference_price)})
            )
            raise RuntimeError("local parser failed after provider accepted")

    transport = Transport(position_after=True)
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: PostProviderFailDriver(transport),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal, close_journal=close_journal,
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "FLAT_CONFIRMED"
    assert "ENTRY_OUTCOME_UNKNOWN" in result["lifecycleStates"]
    assert "POSITION_OBSERVED" in result["lifecycleStates"]
    assert "FLAT_CONFIRMED" in result["lifecycleStates"]
    assert result["containment"]["contained"] is True
    assert len([c for c in transport.calls if c[0] == "close_position"]) == 1
    assert result["attemptCounters"] == {"place": 1, "cancel": 0, "close": 1}
    assert close_journal.has_attempt() is True
    close_payload = json.loads(close_journal.path.read_text(encoding="utf-8"))
    assert close_payload["phase"] == "CLOSE_RESULT_RECORDED"
    assert close_payload["flat"] is True


def test_unknown_ack_with_observed_position_closes_once(tmp_path):
    transport = Transport(position_after=True)
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport, unknown=True),
        close_journal=CloseAttemptJournal(Path(tmp_path) / "close.json"),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "FLAT_CONFIRMED"
    assert result["containment"]["contained"] is True
    assert result["orderAcceptance"] == "UNKNOWN"
    assert len([c for c in transport.calls if c[0] == "close_position"]) == 1


def test_partial_fill_closes_observed_quantity_not_planned(tmp_path):
    transport = Transport(position_after=True, position_quantity="0.0005")
    close_journal = CloseAttemptJournal(Path(tmp_path) / "close.json")
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        close_journal=close_journal,
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["containment"]["contained"] is True
    assert result["lifecycleStatus"] == "FLAT_CONFIRMED"
    payload = json.loads(close_journal.path.read_text(encoding="utf-8"))
    assert payload["quantity"] == "0.0005"


def test_unexpected_larger_exposure_is_not_guessed_closed(tmp_path):
    transport = Transport(position_after=True, position_quantity="0.002")
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        close_journal=CloseAttemptJournal(Path(tmp_path) / "close.json"),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "RESIDUAL_EXPOSURE"
    assert result["containment"]["contained"] is False
    assert not any(c[0] == "close_position" for c in transport.calls)


def test_close_timeout_with_flat_reads_confirms_unknown_response(tmp_path):
    transport = Transport(position_after=True, ambiguous=True)
    close_journal = CloseAttemptJournal(Path(tmp_path) / "close.json")
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        close_journal=close_journal,
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["containment"]["contained"] is True
    assert result["lifecycleStatus"] == "FLAT_CONFIRMED"
    assert result["lifecycleStates"].count("CLOSE_OUTCOME_UNKNOWN") == 1
    assert len([c for c in transport.calls if c[0] == "close_position"]) == 1


def test_close_without_effect_reports_residual_and_is_not_resent(tmp_path):
    journal_path = Path(tmp_path) / "close.json"
    transport = Transport(position_after=True, close_effect="no_effect")
    first = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        execution_id=EXEC_TEST_ID,
        close_journal=CloseAttemptJournal(journal_path),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert first["lifecycleStatus"] == "RESIDUAL_EXPOSURE"
    assert len([c for c in transport.calls if c[0] == "close_position"]) == 1

    second_transport = Transport(position_after=True, close_effect="no_effect")
    second = BoundedTrialCoordinator(
        transport=second_transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=EXEC_TEST_ID,
        attempt_journal=AttemptJournal(Path(tmp_path) / "attempt.json"),
        close_journal=CloseAttemptJournal(journal_path),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    )
    second.attempt_journal.record_send_started(
        target_key=target_binding_key(TRIAL), quantity=Decimal("0.001"),
        reference_price=Decimal("50000"), recorded_at=NOW,
        client_order_id="hyro-fixture", execution_id=EXEC_TEST_ID,
        stage_public_id=STAGE,
    )
    resumed = second.run()
    assert resumed["preflight"] == "PREVIOUS_ATTEMPT_RECORDED"
    assert not any(c[0] == "close_position" for c in second_transport.calls)


def test_position_read_failure_after_send_never_claims_flat(tmp_path):
    transport = Transport(position_after=True, positions_fail_after=True)
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        close_journal=CloseAttemptJournal(Path(tmp_path) / "close.json"),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "RECONCILIATION_UNKNOWN"
    assert result["containment"]["contained"] is False
    assert result["containment"]["positionsFlat"] is False
    assert result["reconciliationErrorCode"] == "HYRO_READ_POSITIONS_FAILED"
    assert result["reconciliationFailureStage"] == "POST_RESPONSE"
    assert result["submitErrorCode"] == "HYRO_READ_POSITIONS_FAILED"
    assert not any(c[0] == "close_position" for c in transport.calls)


def test_incomplete_order_read_with_flat_position_is_unknown_not_residual():
    class OrdersFailTransport(Transport):
        def call_tool_object(self, name, arguments):
            submitted = any(call[0] == "driver-submit" for call in self.calls)
            if name == "list_open_orders" and submitted:
                raise TimeoutError("open order read timed out")
            return super().call_tool_object(name, arguments)

    result = subject(OrdersFailTransport()).run()
    assert result["lifecycleStatus"] == "RECONCILIATION_UNKNOWN"
    assert result["containment"]["contained"] is False
    assert result["containment"]["positionsFlat"] is True
    assert result["reconciliationErrorCode"] == "HYRO_READ_OPEN_ORDERS_FAILED"


def test_client_correlation_id_is_journaled_before_submit(tmp_path):
    journal = AttemptJournal(Path(tmp_path) / "attempt.json")
    seen = {}

    class ProbeDriver(Driver):
        def submit_one_buy_market(self, *, quantity, reference_price, client_order_id=None):
            seen["journal"] = json.loads(journal.path.read_text(encoding="utf-8"))
            seen["clientOrderId"] = client_order_id
            return super().submit_one_buy_market(
                quantity=quantity, reference_price=reference_price,
                client_order_id=client_order_id,
            )

    transport = Transport()
    BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: ProbeDriver(transport),
        execution_id=EXEC_TEST_ID,
        attempt_journal=journal,
    ).run()
    assert seen["clientOrderId"].startswith("hyro-")
    assert seen["journal"]["clientOrderId"] == seen["clientOrderId"]
    assert seen["journal"]["phase"] == "SEND_STARTED"


def test_wrong_symbol_exposure_is_not_closed_by_this_cycle(tmp_path):
    transport = Transport(
        position_after=True, position_symbol="ETHUSDT", position_side="Buy",
    )
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        close_journal=CloseAttemptJournal(Path(tmp_path) / "close.json"),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "RECONCILIATION_UNKNOWN"
    assert not any(c[0] == "close_position" for c in transport.calls)


def test_wrong_side_exposure_is_not_closed_by_this_cycle(tmp_path):
    transport = Transport(
        position_after=True, position_symbol="BTCUSDT", position_side="Sell",
    )
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        close_journal=CloseAttemptJournal(Path(tmp_path) / "close.json"),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "RECONCILIATION_UNKNOWN"
    assert not any(c[0] == "close_position" for c in transport.calls)


NEW_EXEC_ID = "hyro-exec-20261124t145312z-a69f813c"


def _write_json(path, payload):
    path.write_text(json.dumps(payload, sort_keys=True) + "\n", encoding="utf-8")
    return path


def _resolved_prior_fixture(directory):
    binding = target_binding_key(TRIAL)
    close_result = _write_json(directory / "prior_close_result.json", {
        "result": {"status": "FLAT_CONFIRMED_AFTER_CLOSE", "flat": True},
        "postClose": {"exposed": False, "openOrderCount": 0},
        "target": {"bindingKey": binding},
    })
    close_sha = hashlib.sha256(close_result.read_bytes()).hexdigest()
    send_journal = _write_json(
        directory / f"cc_hyro_first_order_attempt_{binding}.json",
        {"phase": "SEND_STARTED", "targetKey": binding, "quantity": "0.001"},
    )
    send_sha = hashlib.sha256(send_journal.read_bytes()).hexdigest()
    _write_json(directory / f"cc_hyro_execution_resolution_{send_sha}.json", {
        "version": 1,
        "targetBindingKey": binding,
        "sendJournalSha256": send_sha,
        "closeResultFile": close_result.name,
        "closeResultSha256": close_sha,
        "closeStatus": "FLAT_CONFIRMED_AFTER_CLOSE",
    })
    close_journal = _write_json(
        directory / f"cc_hyro_close_attempt_{binding}.json",
        {"phase": "CLOSE_RESULT_RECORDED", "targetKey": binding, "flat": True},
    )
    return send_journal, close_journal


def test_execution_id_is_required_for_a_trade_journal(tmp_path):
    coordinator = BoundedTrialCoordinator(
        transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not run"),
        attempt_journal=AttemptJournal(Path(tmp_path) / "send.json"),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_EXECUTION_ID_REQUIRED"):
        coordinator.run()


def test_invalid_execution_id_is_rejected():
    for bad in ("", "exec-1", "hyro-exec-UPPER", "hyro-exec-", None):
        if bad is None:
            assert validate_execution_id(NEW_EXEC_ID) == NEW_EXEC_ID
            continue
        with pytest.raises(BoundedTrialError, match="HYRO_EXECUTION_ID_INVALID"):
            validate_execution_id(bad)
    with pytest.raises(BoundedTrialError, match="HYRO_EXECUTION_ID_INVALID"):
        BoundedTrialCoordinator(
            transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
            clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not run"),
            execution_id="bad-id",
        )


def test_resolved_prior_execution_allows_new_execution_id(tmp_path):
    send_old, close_old = _resolved_prior_fixture(tmp_path)
    send_before = hashlib.sha256(send_old.read_bytes()).hexdigest()
    close_before = hashlib.sha256(close_old.read_bytes()).hexdigest()
    assert unresolved_prior_execution(
        tmp_path, binding=target_binding_key(TRIAL),
        current_paths=(
            tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json",
            tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_close_attempt.json",
        ),
    ) is None

    transport = Transport(position_after=True)
    send_path = tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
    close_path = tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_close_attempt.json"
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        execution_id=NEW_EXEC_ID,
        attempt_journal=AttemptJournal(send_path),
        close_journal=CloseAttemptJournal(close_path),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["executionId"] == NEW_EXEC_ID
    assert len([c for c in transport.calls if c[0] == "driver-submit"]) == 1
    assert json.loads(send_path.read_text(encoding="utf-8"))["executionId"] == NEW_EXEC_ID
    assert json.loads(close_path.read_text(encoding="utf-8"))["executionId"] == NEW_EXEC_ID
    assert hashlib.sha256(send_old.read_bytes()).hexdigest() == send_before
    assert hashlib.sha256(close_old.read_bytes()).hexdigest() == close_before


def test_unresolved_prior_send_blocks_new_execution_id(tmp_path):
    binding = target_binding_key(TRIAL)
    _write_json(
        tmp_path / f"cc_hyro_first_order_attempt_{binding}.json",
        {"phase": "SEND_STARTED", "targetKey": binding, "quantity": "0.001"},
    )
    assert unresolved_prior_execution(
        tmp_path, binding=binding,
        current_paths=(tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json",),
    ) is not None
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        execution_id=NEW_EXEC_ID,
        attempt_journal=AttemptJournal(
            tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
        ),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_PRIOR_EXECUTION_UNRESOLVED"):
        coordinator.run()
    assert not any(name == "driver-submit" for name, _args in transport.calls)


def test_unresolved_prior_close_blocks_new_execution_id(tmp_path):
    binding = target_binding_key(TRIAL)
    _write_json(
        tmp_path / f"cc_hyro_close_attempt_{binding}.json",
        {"phase": "CLOSE_STARTED", "targetKey": binding, "quantity": "0.001"},
    )
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        execution_id=NEW_EXEC_ID,
        attempt_journal=AttemptJournal(
            tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
        ),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_PRIOR_EXECUTION_UNRESOLVED"):
        coordinator.run()
    assert not any(name == "driver-submit" for name, _args in transport.calls)


def test_same_execution_id_blocks_second_send(tmp_path):
    send_path = tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
    first_transport = Transport()
    BoundedTrialCoordinator(
        transport=first_transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(first_transport),
        execution_id=NEW_EXEC_ID, attempt_journal=AttemptJournal(send_path),
    ).run()
    second_transport = Transport()
    resumed = BoundedTrialCoordinator(
        transport=second_transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=NEW_EXEC_ID, attempt_journal=AttemptJournal(send_path),
    ).run()
    assert resumed["preflight"] == "PREVIOUS_ATTEMPT_RECORDED"
    assert not any(name == "driver-submit" for name, _args in second_transport.calls)


def test_execution_id_mismatch_on_resume_is_rejected(tmp_path):
    binding = target_binding_key(TRIAL)
    send_path = tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
    _write_json(send_path, {
        "phase": "SEND_STARTED", "executionId": "hyro-exec-other-0001",
        "targetKey": binding, "quantity": "0.001",
    })
    coordinator = BoundedTrialCoordinator(
        transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=NEW_EXEC_ID, attempt_journal=AttemptJournal(send_path),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_EXECUTION_ID_MISMATCH"):
        coordinator.run()


def test_stage_mismatch_on_resume_does_not_close(tmp_path):
    binding = target_binding_key(TRIAL)
    send_path = tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
    _write_json(send_path, {
        "phase": "SEND_STARTED", "executionId": NEW_EXEC_ID,
        "targetKey": binding, "stagePublicId": "a-different-stage",
        "symbol": "BTCUSDT", "side": "Buy", "orderType": "Market",
        "leverage": "1", "quantity": "0.001",
        "clientOrderId": "hyro-fixture",
    })
    transport = Transport(position_after=True)
    result = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=NEW_EXEC_ID, attempt_journal=AttemptJournal(send_path),
        close_journal=CloseAttemptJournal(tmp_path / "new_close.json"),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert result["lifecycleStatus"] == "RECONCILIATION_UNKNOWN"
    assert not any(name == "close_position" for name, _args in transport.calls)


def test_cycle_order_link_id_is_stable_within_execution():
    first = cycle_client_order_id(
        execution_id=NEW_EXEC_ID, target_key=target_binding_key(TRIAL),
        quantity=Decimal("0.001"),
    )
    second = cycle_client_order_id(
        execution_id=NEW_EXEC_ID, target_key=target_binding_key(TRIAL),
        quantity=Decimal("0.001"),
    )
    other = cycle_client_order_id(
        execution_id="hyro-exec-20261124t145313z-b69f813d",
        target_key=target_binding_key(TRIAL), quantity=Decimal("0.001"),
    )
    assert first == second
    assert first != other
    assert first.startswith("hyro-")


def test_close_journal_without_send_marker_blocks_new_entry(tmp_path):
    close_path = tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_close_attempt.json"
    _write_json(close_path, {
        "phase": "CLOSE_STARTED", "executionId": NEW_EXEC_ID,
        "targetKey": target_binding_key(TRIAL), "quantity": "0.001",
    })
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        execution_id=NEW_EXEC_ID,
        attempt_journal=AttemptJournal(
            tmp_path / f"cc_hyro_exec_{NEW_EXEC_ID}_send_attempt.json"
        ),
        close_journal=CloseAttemptJournal(close_path),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_EXECUTION_STATE_INCONSISTENT"):
        coordinator.run()
    assert not any(name == "driver-submit" for name, _args in transport.calls)


def test_unreadable_prior_journal_fails_closed(tmp_path):
    binding = target_binding_key(TRIAL)
    (tmp_path / f"cc_hyro_first_order_attempt_{binding}.json").write_text(
        "{not-json", encoding="utf-8",
    )
    assert unresolved_prior_execution(tmp_path, binding=binding) is not None


def test_approved_quantity_mismatch_blocks_new_send_and_resume(tmp_path):
    transport = Transport()
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(transport),
        execution_id=NEW_EXEC_ID, approved_quantity=Decimal("0.002"),
        attempt_journal=AttemptJournal(tmp_path / "send.json"),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_APPROVED_QUANTITY_MISMATCH"):
        coordinator.run()
    assert not any(name == "driver-submit" for name, _args in transport.calls)

    send_path = tmp_path / "resume_send.json"
    _write_json(send_path, {
        "phase": "SEND_STARTED", "executionId": NEW_EXEC_ID,
        "targetKey": target_binding_key(TRIAL), "quantity": "0.001",
        "symbol": "BTCUSDT", "side": "Buy", "orderType": "Market",
        "leverage": "1",
    })
    resume = BoundedTrialCoordinator(
        transport=Transport(), trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=NEW_EXEC_ID, approved_quantity=Decimal("0.002"),
        attempt_journal=AttemptJournal(send_path),
    )
    with pytest.raises(BoundedTrialError, match="HYRO_APPROVED_QUANTITY_MISMATCH"):
        resume.run()


def test_resume_after_unknown_keeps_attempt_evidence_and_closes_once(tmp_path):
    send_path = Path(tmp_path) / "send.json"
    close_path = Path(tmp_path) / "close.json"
    first_transport = Transport(position_after=True, positions_fail_after=True)
    first = BoundedTrialCoordinator(
        transport=first_transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: Driver(first_transport),
        execution_id=EXEC_TEST_ID,
        attempt_journal=AttemptJournal(send_path),
        close_journal=CloseAttemptJournal(close_path),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert first["lifecycleStatus"] == "RECONCILIATION_UNKNOWN"
    assert first["attemptCounters"] == {"place": 1, "cancel": 0, "close": 0}
    first_journal = json.loads(send_path.read_text(encoding="utf-8"))
    assert first_journal["orderAttempted"] is True
    assert first_journal["orderAccepted"] is True
    assert close_path.exists() is False

    class ResumedExposureTransport(Transport):
        def call_tool_object(self, name, arguments):
            if name == "list_positions":
                self.calls.append((name, dict(arguments)))
                size = "0" if self.closed else "0.001"
                row = {
                    "symbol": "BTCUSDT", "side": "Buy", "size": size,
                    "positionIdx": 0, "leverage": "1",
                }
                return {"data": [row]}, "X"
            return super().call_tool_object(name, arguments)

    second_transport = ResumedExposureTransport()
    resumed = BoundedTrialCoordinator(
        transport=second_transport, trial_public_id=TRIAL, confirmed_expiry=EXPIRY,
        clock=lambda: NOW, driver_factory=lambda _: pytest.fail("must not send"),
        execution_id=EXEC_TEST_ID,
        attempt_journal=AttemptJournal(send_path),
        close_journal=CloseAttemptJournal(close_path),
        sleeper=lambda _seconds: None, confirmation_attempts=1,
    ).run()
    assert resumed["preflight"] == "PREVIOUS_ATTEMPT_RECORDED"
    assert resumed["orderAcceptance"] == "UNKNOWN"
    assert resumed["lifecycleStatus"] == "FLAT_CONFIRMED"
    assert resumed["attemptCounters"] == {"place": 0, "cancel": 0, "close": 1}
    assert resumed["mutationCounts"] == {"place": 0, "cancel": 0, "close": 1}
    assert not any(c[0] == "driver-submit" for c in second_transport.calls)
    assert len([c for c in second_transport.calls if c[0] == "close_position"]) == 1
    resumed_journal = json.loads(send_path.read_text(encoding="utf-8"))
    # A resume must never rewrite the original send evidence to false.
    assert resumed_journal["orderAttempted"] is True
    assert resumed_journal["orderAccepted"] is True
    assert resumed_journal["sendAttemptState"] == "PREVIOUS_ATTEMPT_RECORDED"
    close_journal = json.loads(close_path.read_text(encoding="utf-8"))
    assert close_journal["phase"] == "CLOSE_RESULT_RECORDED"
    assert close_journal["flat"] is True
    assert close_journal["closeCallCount"] == 1


def test_owner_state_serializes_decimal_and_never_leaves_partial_file(
    tmp_path, monkeypatch,
):
    monkeypatch.setattr(runner_script, "REPO_ROOT", tmp_path)
    path = runner_script._write_owner_state({
        "status": "COMPLETE",
        "containment": {"observedQuantity": Decimal("0.001")},
    })
    assert path.stat().st_mode & 0o777 == 0o600
    written = json.loads(path.read_text(encoding="utf-8"))
    assert written["containment"]["observedQuantity"] == "0.001"

    directory = tmp_path / "tmp" / "chatgpt_reviews"
    before = set(directory.iterdir())
    with pytest.raises(TypeError):
        runner_script._write_owner_state({"bad": object()})
    assert set(directory.iterdir()) == before


def test_owner_state_write_failure_reports_unconfirmed_state(monkeypatch, capsys):
    def fail(_payload):
        raise OSError("disk")

    monkeypatch.setattr(runner_script, "_write_owner_state", fail)
    payload = {
        "status": "CONTAINMENT_UNCONFIRMED",
        "failureStage": "COMPLETE",
        "safeErrorCode": None,
        "sendAttemptState": "RESULT_RECORDED",
        "attemptCounters": {"place": 1, "cancel": 0, "close": 1},
        "mutationCounts": {"place": 1, "cancel": 0, "close": 1},
        "orderAcceptance": "UNKNOWN",
        "closeState": "ACKNOWLEDGED",
        "lifecycleStatus": "RECONCILIATION_UNKNOWN",
        "reconciliationErrorCode": "HYRO_READ_POSITIONS_FAILED",
        "reconciliationFailureStage": "POST_RESPONSE",
        "executionId": EXEC_TEST_ID,
        "targetBindingKey": "b" * 32,
        "attemptJournalPath": "/tmp/attempt.json",
        "closeJournalPath": "/tmp/close.json",
        "rawResponseStored": False,
    }
    assert runner_script._persist_and_report(payload) is None
    captured = capsys.readouterr()
    assert "OWNER_STATE_PATH=WRITE_FAILED" in captured.err
    diagnostic = next(
        json.loads(line) for line in captured.err.splitlines()
        if line.startswith("{")
    )
    assert diagnostic["status"] == "STATE_UNCONFIRMED"
    assert diagnostic["statePersisted"] is False
    assert diagnostic["resendAllowed"] is False
    assert diagnostic["failureStage"] == "COMPLETE"
    assert diagnostic["safeErrorCode"] is None
    assert diagnostic["reconciliationErrorCode"] == "HYRO_READ_POSITIONS_FAILED"
    assert diagnostic["reconciliationFailureStage"] == "POST_RESPONSE"
    assert diagnostic["attemptJournalPath"] == "/tmp/attempt.json"
    assert diagnostic["closeJournalPath"] == "/tmp/close.json"
    assert diagnostic["rawResponseStored"] is False
    assert diagnostic["ownerStateWriteError"] == "OSError"
