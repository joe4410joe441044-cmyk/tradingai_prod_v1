from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace

from backend.prop_trading.pre_breach import (
    PaperPropAccount,
    PaperPropClosedTrade,
    PaperPropLoss,
    PaperPropProtection,
    ProtectionBand,
)
from backend.prop_trading.runtime_binding import (
    PROP_PAPER_AUTHORITY,
    bind_internal_paper_prop_runtime,
    prop_paper_dedup_path,
)
from backend.runtime.governance_runtime import governance_state
from test_paper_trade_pipeline import RUNTIME_CONTEXT, paper_engine


def _account():
    return PaperPropAccount(
        "internal-paper", "tradingai-internal", "prop-paper", "internal-v1", "challenge",
        D("1000"), D("5"), D("10"), "VERIFIED",
        "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT", "EQUITY", "00:00", "UTC", False,
    )


def _bind(tmp_path, account=None):
    governance_state["emergency_stop"] = False
    engine, _, portfolio = paper_engine()
    account = account or _account()
    clock = [datetime.now(timezone.utc)]
    snapshots = [None]

    def read_loss():
        return snapshots[0]

    app = SimpleNamespace(state=SimpleNamespace())
    assert bind_internal_paper_prop_runtime(
        app, engine, account, read_loss, base_dir=tmp_path, authority="NORMAL",
    ) == "NORMAL_PAPER_UNCHANGED"
    assert getattr(engine, "paper_prop_protection", None) is None
    assert bind_internal_paper_prop_runtime(
        app, engine, account, read_loss, base_dir=tmp_path, authority=PROP_PAPER_AUTHORITY,
    ) == "BOUND"
    service = app.state.prop_paper_protection

    def observe(equity, balance):
        clock[0] = datetime.now(timezone.utc)
        day = clock[0].replace(hour=0, minute=0, second=0, microsecond=0)
        snapshots[0] = PaperPropLoss(
            account.account_id, D(balance), D(equity), D(balance) - account.initial_balance,
            D(equity) - D(balance), account.initial_balance, day, clock[0], True,
        )
        service.clock = lambda: clock[0]

    observe("1000", "1000")
    return engine, portfolio, service, observe


def _enter(engine):
    return engine.try_entry({
        "id": "internal-paper-entry", "traceId": "internal-paper-cycle",
        "direction": "BUY", "side": "BUY", "runtimeSymbolContext": RUNTIME_CONTEXT,
    })


def _apply(service, *, daily=False, maximum=False, per_trade=True, stop="4.50"):
    per = ProtectionBand(D(stop), D("4.00"), D("0.50"), per_trade, False) if D(stop) > 0 else ProtectionBand(
        D("0"), D("0"), D("0"), False, False,
    )
    return service.apply(
        account_id=service.account.account_id, contract_version=service.account.version,
        expected_revision=service.revision,
        daily=ProtectionBand(D("4.50"), D("4.00"), D("0.50"), daily, False),
        maximum=ProtectionBand(D("9.00"), D("8.00"), D("1.00"), maximum, False),
        exit_on_stop=False, per_trade=per,
    )


def test_normal_paper_close_is_not_a_prop_stop(tmp_path):
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    assert _enter(engine) is None
    engine.close_position(55, "MANUAL")
    assert engine.actual_position is None
    assert engine.trade_history[-1]["pnl"] == -45.0
    assert getattr(engine, "paper_prop_protection", None) is None
    assert not prop_paper_dedup_path(tmp_path).exists()


def test_settled_internal_close_stops_once_and_survives_restart(tmp_path):
    engine, _, service, observe = _bind(tmp_path)
    _apply(service)
    assert _enter(engine) is None
    assert engine.actual_position["paperPropAccountId"] == "internal-paper"
    engine.close_position(55, "MANUAL")
    observe("955", "955")
    state = service.evaluate()
    assert state["stopRules"] == ("PER_TRADE",)
    assert state["stopReason"] == "PROP_PROTECTION_STOP"
    assert state["dedupPersistence"] == "PERSISTED"
    trade_id = engine.trade_history[-1]["tradeId"]
    stored = prop_paper_dedup_path(tmp_path).read_text()
    assert trade_id in stored
    observe("955", "955")
    resumed = service.restart(service.account.account_id, service.revision)
    assert "PER_TRADE" not in resumed["stopRules"]
    assert trade_id in service.judged_trade_ids
    assert "PER_TRADE" not in service.evaluate()["stopRules"]

    restarted_engine, _, _ = paper_engine()
    clock = [datetime.now(timezone.utc) + timedelta(seconds=1)]
    snapshots = [None]
    account = _account()
    restarted = PaperPropProtection(
        restarted_engine, account, lambda: snapshots[0],
        clock=lambda: clock[0], dedup_path=prop_paper_dedup_path(tmp_path),
    )
    assert restarted.dedup_persistence == "RESTORED"
    assert trade_id in restarted.judged_trade_ids
    day = clock[0].replace(hour=0, minute=0, second=0, microsecond=0)
    snapshots[0] = PaperPropLoss(
        account.account_id, D("955"), D("955"), D("-45"), D("0"),
        account.initial_balance, day, clock[0], True,
    )
    _apply(restarted)
    restarted.observe_settled_close(PaperPropClosedTrade(
        trade_id, account.account_id, clock[0], D("45"), True,
    ))
    assert "PER_TRADE" not in restarted.evaluate()["stopRules"]
    restarted.observe_settled_close(PaperPropClosedTrade(
        "internal-paper-next", account.account_id, clock[0], D("45"), True,
    ))
    assert restarted.evaluate()["stopRules"] == ("PER_TRADE",)


def test_profit_open_position_off_and_zero_do_not_stop(tmp_path):
    engine, _, service, observe = _bind(tmp_path)
    _apply(service, stop="0")
    assert _enter(engine) is None
    assert engine.actual_position is not None
    observe("960", "1000")
    assert service.evaluate()["stopRules"] == ()
    engine.close_position(102, "MANUAL")
    observe("1002", "1002")
    assert service.evaluate()["stopRules"] == ()
    _apply(service, per_trade=False, stop="4.50")
    service.observe_settled_close(PaperPropClosedTrade(
        "off-close", service.account.account_id, service.clock(), D("45"), True,
    ))
    assert "PER_TRADE" not in service.evaluate()["stopRules"]
    assert "off-close" not in service.judged_trade_ids


def test_daily_and_maximum_still_use_equity_loss(tmp_path):
    engine, _, service, observe = _bind(tmp_path)
    _apply(service, daily=True, maximum=False, per_trade=False, stop="4.50")
    observe("950", "950")
    daily = service.evaluate()
    assert daily["stopRules"] == ("DAILY",)
    assert daily["stopReason"] == "PROP_PROTECTION_STOP"
    wide = PaperPropAccount(
        "internal-paper-max", "tradingai-internal", "prop-paper", "internal-v1", "challenge",
        D("1000"), D("10"), D("10"), "VERIFIED",
        "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT", "EQUITY", "00:00", "UTC", False,
    )
    engine2, _, service2, observe2 = _bind(tmp_path / "max", wide)
    _apply(service2, daily=False, maximum=True, per_trade=False, stop="4.50")
    observe2("905", "905")
    maximum = service2.evaluate()
    assert maximum["stopRules"] == ("MAXIMUM",)
    assert "DAILY" not in maximum["stopRules"]
