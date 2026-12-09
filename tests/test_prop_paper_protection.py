from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from backend.api.prop_paper_protection import create_prop_paper_protection_router
from backend.auth.csrf import CSRF_TOKEN_COOKIE, CSRF_TOKEN_HEADER
from backend.auth.dependencies import require_operator_session
from backend.prop_trading.pre_breach import (
    PROTECTIVE_EXIT_REASON,
    PaperPropAccount,
    PaperPropClosedTrade,
    PaperPropLoss,
    PaperPropProtection,
    ProtectionBand,
)
from backend.runtime.governance_runtime import governance_state
from test_paper_trade_pipeline import RUNTIME_CONTEXT, paper_engine


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.setitem(governance_state, "emergency_stop", False)
    engine, _, portfolio = paper_engine()
    account = PaperPropAccount(
        "isolated-paper", "hyrotrader", "two-step", "fixture-version", "challenge",
        D("1000"), D("5"), D("10"), "VERIFIED",
        "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT", "EQUITY", "00:00", "UTC", False,
    )
    clock = [datetime(2026, 1, 1, 12, tzinfo=timezone.utc)]
    snapshots = [None]
    service = PaperPropProtection(engine, account, lambda: snapshots[0], clock=lambda: clock[0])

    def observe(equity, *, balance="1000", baseline="1000", advance=1, **changes):
        clock[0] += timedelta(seconds=advance)
        snapshots[0] = replace(PaperPropLoss(
            account.account_id, D(balance), D(equity), D(balance) - 1000,
            D(equity) - D(balance), D(baseline),
            clock[0].replace(hour=0, minute=0, second=0, microsecond=0), clock[0], True,
        ), **changes)

    observe("1000")
    return engine, portfolio, service, observe, clock


def apply(service, *, daily=True, maximum=True, warn=True, exit_on_stop=False, revision=0):
    return service.apply(
        account_id="isolated-paper", contract_version="fixture-version", expected_revision=revision,
        daily=ProtectionBand(D("4.50"), D("4.05"), D("0.50"), daily, warn),
        maximum=ProtectionBand(D("9"), D("8.10"), D("1"), maximum, warn),
        exit_on_stop=exit_on_stop,
    )


def enter(engine):
    return engine.try_entry({
        "id": "prop-paper-entry", "traceId": "prop-paper-cycle", "direction": "BUY", "side": "BUY",
        "runtimeSymbolContext": RUNTIME_CONTEXT,
    })


def test_warning_threshold_and_real_final_paper_entry_boundary(pilot):
    engine, _, service, observe, _ = pilot
    apply(service)
    for equity, warning in [("959.51", "INACTIVE"), ("959.50", "ACTIVE"), ("958", "ACTIVE")]:
        observe(equity, balance="970")
        assert service.evaluate()["warningState"] == warning
    observe("955")
    decision = enter(engine)
    assert decision["reason"] == "PROP_PROTECTION_STOP"
    assert not engine.paper_orders
    assert service.status()["stopRules"] == ("DAILY",)
    observe("954")
    assert enter(engine)["reason"] == "PROP_PROTECTION_STOP"


def test_warning_only_allows_paper_entry_and_optional_off_is_inactive(pilot):
    engine, _, service, observe, _ = pilot
    apply(service, daily=False, maximum=False, warn=False)
    observe("954")
    assert service.evaluate()["warningState"] == "INACTIVE"
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    observe("958")
    assert apply(service, revision=1)["warningState"] == "ACTIVE"
    enter(engine)
    assert len(engine.paper_orders) == 1


def test_real_paper_close_uses_shared_portfolio_path_and_never_duplicates(pilot):
    engine, portfolio, service, observe, _ = pilot
    apply(service, exit_on_stop=True)
    enter(engine)
    assert engine.actual_position["paperPropAccountId"] == "isolated-paper"
    observe("954", balance="1000")
    engine.on_price(engine.symbol, 99.75)
    assert engine.actual_position is None and not portfolio.get_positions()
    assert service.status()["positionProtectionState"] == "PROTECTIVE_EXIT_COMPLETED"
    assert service.status()["positionState"] == "FLAT"
    assert engine.trade_history[-1]["reason"] == PROTECTIVE_EXIT_REASON
    engine.on_price(engine.symbol, 99.75)
    assert len(engine.trade_history) == 1 and len(engine.paper_fills) == 2


def test_recovered_loss_keeps_entry_latched_without_automatic_exit(pilot):
    engine, _, service, observe, _ = pilot
    apply(service)
    enter(engine)
    observe("954")
    assert service.evaluate()["entryBlockState"] == "BLOCKED"
    observe("960")
    apply(service, exit_on_stop=True, revision=1)
    engine.on_price(engine.symbol, 99.75)
    assert engine.actual_position is not None
    assert service.status()["entryBlockState"] == "BLOCKED"
    assert service.status()["positionProtectionState"] == "ACTION_REQUIRED"


@pytest.mark.parametrize("outcome, expected", [
    ({ "success": False }, "PROTECTIVE_EXIT_FAILED"),
    ({ "success": True, "closed": False }, "ACTION_REQUIRED"),
])
def test_failed_or_partial_close_needs_reconciliation_before_another_attempt(pilot, monkeypatch, outcome, expected):
    engine, _, service, observe, _ = pilot
    apply(service, exit_on_stop=True)
    enter(engine)
    close = Mock(return_value=outcome)
    monkeypatch.setattr(engine, "close_position", close)
    observe("954")
    engine.on_price(engine.symbol, 99.75)
    engine.on_price(engine.symbol, 99.75)
    assert close.call_count == 1 and engine.actual_position
    assert service.status()["positionProtectionState"] == expected


def test_loss_identity_staleness_fees_and_coherence(pilot):
    engine, _, service, observe, clock = pilot
    apply(service)
    observe("970", balance="980")
    report = service.evaluate()
    assert D(report["lossPercent"]["DAILY"]) == 3
    assert D(report["lossPercent"]["MAXIMUM"]) == 3
    for invalid in [
        {"account_id": "another-paper-account"}, {"mode": "LIVE"}, {"account_context": "NORMAL_TRADING"},
        {"fees_included": False}, {"unrealized_net": D("999")}, {"observed_at": clock[0] - timedelta(minutes=1)},
    ]:
        observe("970", balance="980", **invalid)
        report = service.evaluate()
        assert report["evaluationStatus"] == "UNKNOWN"
        assert report["lossPercent"] is None and report["entryBlockState"] == "BLOCKED"
    assert enter(engine)["reason"] == "PROP_LOSS_AUTHORITY_UNKNOWN"
    assert not engine.paper_orders


def test_status_read_does_not_evaluate_and_flags_stale_source(pilot):
    _, _, service, observe, clock = pilot
    apply(service)
    observe("960")
    clock[0] += timedelta(seconds=4)
    assert service.evaluate()["dataFreshness"] == "FRESH"
    clock[0] += timedelta(seconds=2)
    reader = Mock(side_effect=AssertionError("status must not read the ledger"))
    service.read_loss = reader
    assert service.status()["dataFreshness"] == "UNKNOWN"
    reader.assert_not_called()


def test_unknown_maximum_measurement_basis_cannot_apply(pilot):
    _, _, service, _, _ = pilot
    service.account = replace(service.account, maximum_measurement_basis="UNKNOWN")
    with pytest.raises(ValueError, match="ACCOUNT_OR_CONTRACT_UNVERIFIED"):
        apply(service)


def test_daily_release_requires_new_baseline_and_maximum_requires_operator(pilot):
    engine, _, service, observe, clock = pilot
    apply(service)
    observe("955")
    assert service.evaluate()["stopRules"] == ("DAILY",)
    observe("960")
    assert service.evaluate()["stopRules"] == ("DAILY",)
    old_reset = clock[0].replace(hour=0, minute=0, second=0, microsecond=0)
    clock[0] += timedelta(days=1)
    observe("955", baseline="955", day_open_at=old_reset)
    assert service.evaluate()["entryBlockState"] == "BLOCKED"
    observe("955", baseline="955")
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    observe("909", baseline="955")
    assert service.evaluate()["stopRules"] == ("DAILY", "MAXIMUM")
    clock[0] += timedelta(days=1)
    observe("930", baseline="930")
    assert service.evaluate()["stopRules"] == ("MAXIMUM",)
    assert service.restart("isolated-paper", 1)["entryBlockState"] == "INACTIVE"
    observe("899", baseline="930")
    assert service.evaluate()["stopReason"] == "PROP_CONTRACT_BREACH"
    observe("950", baseline="930")
    with pytest.raises(ValueError, match="RESTART_NOT_ELIGIBLE"):
        service.restart("isolated-paper", 1)


def test_new_day_stop_latches_for_that_new_day(pilot):
    _, _, service, observe, clock = pilot
    apply(service)
    observe("954")
    assert service.evaluate()["stopRules"] == ("DAILY",)
    clock[0] += timedelta(days=1)
    observe("910", baseline="956")
    assert service.evaluate()["stopRules"] == ("DAILY", "MAXIMUM")
    observe("940", baseline="956")
    assert service.evaluate()["stopRules"] == ("DAILY", "MAXIMUM")


def test_emergency_rejects_otherwise_allowed_prop_entry(pilot, monkeypatch):
    engine, _, service, _, _ = pilot
    apply(service)
    monkeypatch.setitem(governance_state, "emergency_stop", True)
    assert enter(engine)["reason"] == "EMERGENCY_STOP"
    assert not engine.paper_orders


def test_live_or_emergency_never_dispatches_prop_close(pilot, monkeypatch):
    engine, _, service, observe, _ = pilot
    apply(service, exit_on_stop=True)
    enter(engine)
    close = Mock()
    monkeypatch.setattr(engine, "close_position", close)
    observe("954")
    monkeypatch.setitem(governance_state, "emergency_stop", True)
    service.on_mark(99.75)
    close.assert_not_called()
    engine.mode = "live"
    service.on_mark(99.75)
    close.assert_not_called()
    with pytest.raises(ValueError, match="ACCOUNT_OR_CONTRACT_UNVERIFIED"):
        apply(service, revision=1)
    assert engine.actual_position


def test_api_requires_operator_csrf_binding_verified_loss_and_revision(pilot):
    _, _, service, observe, _ = pilot
    app = FastAPI()
    app.include_router(create_prop_paper_protection_router())
    client = TestClient(app)
    path = "/api/prop/paper-protection"
    band = {"stop": "4.50", "warning": "4.05", "buffer": "0.50", "enabled": True, "warningEnabled": True}
    payload = {"accountId": "isolated-paper", "contractVersion": "fixture-version", "expectedRevision": 0,
               "configurationStatus": "VALIDATED", "daily": band,
               "maximum": {**band, "stop": "9.00"}, "exitOnStop": False}
    assert client.post(path + "/apply", json=payload).status_code == 401
    app.dependency_overrides[require_operator_session] = lambda: "verified-test-operator"
    assert client.post(path + "/apply", json=payload).status_code == 403
    client.cookies.set(CSRF_TOKEN_COOKIE, "fixture")
    client.headers[CSRF_TOKEN_HEADER] = "fixture"
    assert client.get(path + "/status").json()["runtimeApplicationStatus"] == "NOT_APPLIED"
    assert client.post(path + "/apply", json=payload).status_code == 409
    app.state.prop_paper_protection = service
    assert client.post(path + "/apply", json={**payload, "configurationStatus": "DRAFT"}).status_code == 422
    assert client.post(path + "/apply", json={**payload, "accountId": "other"}).status_code == 409
    assert client.post(path + "/apply", json={**payload, "daily": {**band, "stop": "5.00"}}).status_code == 422
    assert client.post(path + "/apply", json={**payload, "daily": {**band, "buffer": "0.60"}}).status_code == 422
    observe("999", fees_included=False)
    assert client.post(path + "/apply", json=payload).json()["detail"]["code"] == "LOSS_CALCULATION_UNVERIFIED"
    observe("1000")
    assert client.post(path + "/apply", json=payload).status_code == 200
    assert client.post(path + "/apply", json=payload).json()["detail"]["code"] == "REVISION_CONFLICT"
    assert client.get(path + "/status").json()["protectionConfigRevision"] == 1


def _apply_per_trade(service, band, revision=0):
    return service.apply(
        account_id="isolated-paper", contract_version="fixture-version", expected_revision=revision,
        daily=ProtectionBand(D("4.50"), D("4.05"), D("0.50"), False, False),
        maximum=ProtectionBand(D("9"), D("8.10"), D("1"), False, False),
        per_trade=band, exit_on_stop=False,
    )


def test_per_trade_zero_and_off_do_not_block(pilot):
    engine, _, service, observe, clock = pilot
    _apply_per_trade(service, ProtectionBand(D("0"), D("0"), D("0"), False, False))
    trade = PaperPropClosedTrade("close-zero", "isolated-paper", clock[0], D("90"), True)
    observe("1000", closed_trades=(trade,))
    assert service.evaluate()["perTradeProtectionStatus"] == "INACTIVE"
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    _apply_per_trade(service, ProtectionBand(D("4.50"), D("4.05"), D("0.50"), False, False), revision=1)
    later = PaperPropClosedTrade("close-off", "isolated-paper", clock[0], D("90"), True)
    observe("1000", closed_trades=(trade, later))
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    assert enter(engine) is None


def test_per_trade_stop_is_once_and_restart_ignores_the_same_close(pilot):
    engine, _, service, observe, clock = pilot
    _apply_per_trade(service, ProtectionBand(D("4.50"), D("4.05"), D("0.50"), True, True))
    early = PaperPropClosedTrade("close-early", "isolated-paper", clock[0] - timedelta(minutes=5), D("90"), True)
    observe("1000", closed_trades=(early,))
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    warning = PaperPropClosedTrade("close-warn", "isolated-paper", clock[0], D("41"), True)
    observe("1000", closed_trades=(early, warning))
    assert service.evaluate()["warningRules"] == ("PER_TRADE",)
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    hit = PaperPropClosedTrade("close-hit", "isolated-paper", clock[0], D("45"), True)
    observe("1000", closed_trades=(early, warning, hit))
    stopped = service.evaluate()
    assert stopped["stopRules"] == ("PER_TRADE",)
    assert stopped["stopReason"] == "PROP_PROTECTION_STOP"
    assert stopped["releaseCondition"] == "REVALIDATE_AND_OPERATOR_RESTART"
    assert stopped["perTradeProtectionStatus"] == "BLOCKED"
    assert enter(engine)["reason"] == "PROP_PROTECTION_STOP"
    worse = PaperPropClosedTrade("close-hit", "isolated-paper", clock[0], D("200"), True)
    observe("1000", closed_trades=(worse,))
    assert service.evaluate()["stopReason"] == "PROP_PROTECTION_STOP"
    released = service.restart("isolated-paper", 1)
    assert released["entryBlockState"] == "INACTIVE"
    assert released["perTradeProtectionStatus"] == "ACTIVE"
    observe("1000", closed_trades=(worse,))
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    again = PaperPropClosedTrade("close-next", "isolated-paper", clock[0], D("45"), True)
    observe("1000", closed_trades=(worse, again))
    assert service.evaluate()["stopRules"] == ("PER_TRADE",)


def test_per_trade_without_fees_is_not_a_confirmed_close(pilot):
    _, _, service, observe, clock = pilot
    _apply_per_trade(service, ProtectionBand(D("4.50"), D("4.05"), D("0.50"), True, False))
    unconfirmed = PaperPropClosedTrade("close-fee", "isolated-paper", clock[0], D("45"), False)
    observe("1000", closed_trades=(unconfirmed,))
    assert service.evaluate()["entryBlockState"] == "INACTIVE"
    confirmed = PaperPropClosedTrade("close-fee", "isolated-paper", clock[0], D("45"), True)
    observe("1000", closed_trades=(confirmed,))
    assert service.evaluate()["stopRules"] == ("PER_TRADE",)


def test_per_trade_api_rejects_active_zero_and_accepts_a_validated_band(pilot):
    _, _, service, observe, _ = pilot
    app = FastAPI()
    app.include_router(create_prop_paper_protection_router())
    app.dependency_overrides[require_operator_session] = lambda: "verified-test-operator"
    app.state.prop_paper_protection = service
    client = TestClient(app)
    client.cookies.set(CSRF_TOKEN_COOKIE, "fixture")
    client.headers[CSRF_TOKEN_HEADER] = "fixture"
    band = {"stop": "4.50", "warning": "4.05", "buffer": "0.50", "enabled": False, "warningEnabled": False}
    payload = {"accountId": "isolated-paper", "contractVersion": "fixture-version", "expectedRevision": 0,
               "configurationStatus": "VALIDATED", "daily": band, "maximum": {**band, "stop": "9.00", "warning": "8.10", "buffer": "1.00"},
               "perTrade": {"stop": "0", "warning": "0", "buffer": "0", "enabled": True, "warningEnabled": False},
               "exitOnStop": False}
    assert client.post("/api/prop/paper-protection/apply", json=payload).status_code == 422
    payload["perTrade"] = {**band, "enabled": True, "warningEnabled": True}
    observe("1000")
    applied = client.post("/api/prop/paper-protection/apply", json=payload)
    assert applied.status_code == 200
    assert applied.json()["runtime"]["perTradeProtectionStatus"] == "ACTIVE"


def test_profit_and_open_position_do_not_trip_per_trade(pilot):
    _, _, service, observe, clock = pilot
    _apply_per_trade(service, ProtectionBand(D("4.50"), D("4.05"), D("0.50"), True, True))
    profit = PaperPropClosedTrade("close-profit", "isolated-paper", clock[0], D("-25"), True)
    observe("1025", closed_trades=(profit,))
    assert service.evaluate()["stopRules"] == ()
    observe("960")
    state = service.evaluate()
    assert state["stopRules"] == ()
    assert state["entryBlockState"] == "INACTIVE"


def test_judged_close_is_not_stopped_again_after_process_restart(pilot, tmp_path):
    engine, _, service, observe, clock = pilot
    service.dedup_path = tmp_path / "judged-closes.json"
    _apply_per_trade(service, ProtectionBand(D("4.50"), D("4.05"), D("0.50"), True, False))
    hit = PaperPropClosedTrade("close-once", "isolated-paper", clock[0], D("45"), True)
    observe("1000", closed_trades=(hit,))
    assert service.evaluate()["stopRules"] == ("PER_TRADE",)
    engine.paper_prop_protection = None
    restored = PaperPropProtection(engine, service.account, service.read_loss, clock=lambda: clock[0], dedup_path=service.dedup_path)
    assert restored.loaded_from_disk is True
    state = _apply_per_trade(
        restored, ProtectionBand(D("4.50"), D("4.05"), D("0.50"), True, False), revision=restored.revision,
    )
    assert state["stopRules"] == ("PER_TRADE",)
    assert state["protectionDisplayStatus"] == "STOPPED"
    resumed = restored.restart(restored.account.account_id, restored.revision)
    assert "PER_TRADE" not in resumed["stopRules"]
    assert "close-once" in restored.judged_trade_ids
    observe("1000", closed_trades=(hit,))
    assert "PER_TRADE" not in restored.evaluate()["stopRules"]
    nxt = PaperPropClosedTrade("close-after-restart", "isolated-paper", clock[0], D("45"), True)
    observe("1000", closed_trades=(hit, nxt))
    assert restored.evaluate()["stopRules"] == ("PER_TRADE",)
