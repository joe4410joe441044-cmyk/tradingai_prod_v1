from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialCoordinator, BoundedTrialError, OwnerRunLock
from scripts import cc_hyro_bounded_trial_runner as runner_script
from scripts.cc_hyro_bounded_trial_runner import NormalBotManagerDriver

NOW = datetime(2026, 11, 18, tzinfo=timezone.utc)
EXPIRY = datetime(2026, 11, 19, tzinfo=timezone.utc)
TRIAL, STAGE = "trial-fixture", "stage-fixture"


class Transport:
    def __init__(self, *, open_after=False, position_after=False, ambiguous=False, loss="0", loss_after=None, monitor_fails=False):
        self.calls, self.open_after, self.position_after = [], open_after, position_after
        self.ambiguous, self.loss, self.loss_after, self.cancelled, self.closed = ambiguous, loss, loss_after, False, False
        self.last_order_link_id = None
        self.monitor_fails = monitor_fails

    def initialize_and_list_tools(self):
        read = {"get_challenge": ["challengePublicId"], "get_stage_metrics": ["stagePublicId"]}
        trade = {"get_instruments": ["challengePublicId"], "preview_order": ["challengePublicId", "symbol", "side", "orderType", "qty"], "place_order": ["challengePublicId", "symbol", "side", "orderType", "qty"], "list_open_orders": ["challengePublicId"], "list_positions": ["challengePublicId"], "cancel_order": ["challengePublicId", "symbol"], "cancel_all_orders": ["challengePublicId"], "close_position": ["challengePublicId", "symbol"]}
        tools = [SimpleNamespace(name=name, description="read only", input_schema={"type": "object", "required": required}) for name, required in read.items()]
        tools += [SimpleNamespace(name=name, description="requires the `trade` scope", input_schema={"type": "object", "required": required}) for name, required in trade.items()]
        return SimpleNamespace(tools=tools)

    def call_tool_object(self, name, arguments):
        self.calls.append((name, dict(arguments)))
        submitted = any(call[0] in {"driver-submit", "place_order"} for call in self.calls)
        if name == "get_challenge": return {"publicId": TRIAL, "status": "active", "currentStage": {"publicId": STAGE, "type": "EVALUATION"}}, "X"
        if name == "get_stage_metrics":
            if self.monitor_fails and any(call[0] in {"driver-submit", "place_order"} for call in self.calls): raise TimeoutError
            current_loss = self.loss_after if self.loss_after is not None and submitted else self.loss
            return {"equityMetrics": {"currentDrawdown": "0", "currentLoss": current_loss}, "violations": []}, "X"
        if name == "get_instruments": return {"data": [{"symbol": "BTCUSDT", "qtyStep": "0.001", "minOrderQty": "0.001", "maxOrderQty": "2", "minNotional": "5"}]}, "X"
        if name == "preview_order": return {"estimatedFillPrice": "50000", "notional": "50", "initialMargin": "50", "allInCost": "0.2"}, "X"
        if name == "place_order":
            self.last_order_link_id = arguments["orderLinkId"]
            return {"orderId": "order-fixture", "orderLinkId": self.last_order_link_id}, "X"
        if name == "list_open_orders":
            rows = [{"orderId": "order-fixture", "orderLinkId": self.last_order_link_id or "client-fixture"}] if submitted and self.open_after and not self.cancelled else []
            return {"data": rows, "nextPageCursor": ""}, "X"
        if name == "list_positions":
            exposed = submitted and self.position_after and not self.closed
            if arguments.get("symbol"): return {"data": [{"symbol": "BTCUSDT", "size": "0.001" if exposed else "0", "positionIdx": 0, "leverage": "1"}]}, "X"
            return {"data": [{"symbol": "BTCUSDT", "size": "0.001", "positionIdx": 0, "leverage": "1"}]} if exposed else {"data": []}, "X"
        if name == "cancel_order":
            self.cancelled = True
            if self.ambiguous: raise TimeoutError
            return {"accepted": True}, "X"
        if name == "close_position":
            self.closed = True
            if self.ambiguous: raise TimeoutError
            return {"accepted": True}, "X"
        raise AssertionError(name)


class Driver:
    def __init__(self, transport, *, unknown=False, stop_fails=False): self.transport, self.unknown, self.stop_fails = transport, unknown, stop_fails
    def submit_one_buy_market(self, *, quantity, reference_price):
        self.transport.calls.append(("driver-submit", {"quantity": str(quantity), "price": str(reference_price)}))
        return {"orderAttempted": True, "orderAccepted": not self.unknown, "clientOrderId": "client-fixture"}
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
        ),
    )
    result = coordinator.run()
    assert result["mutationCounts"] == {"place": 1, "cancel": 1, "close": 0}
    assert len([call for call in transport.calls if call[0] == "place_order"]) == 1
    assert result["containment"]["contained"] is True
