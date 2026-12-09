import json
from datetime import datetime, timezone
from decimal import Decimal as D
from types import SimpleNamespace

import pytest

from backend.prop_trading.pre_breach import PaperPropAccount, PaperPropProtection, ProtectionBand
from backend.prop_trading.runtime_binding import (
    PROP_PAPER_AUTHORITY,
    bind_internal_paper_prop_runtime,
    prop_paper_dedup_path,
)
from backend.runtime.governance_runtime import governance_state
from test_paper_trade_pipeline import RUNTIME_CONTEXT, paper_engine


def _account(name="internal-paper"):
    return PaperPropAccount(
        name, "tradingai-internal", "prop-paper", "internal-v1", "challenge",
        D("1000"), D("5"), D("10"), "VERIFIED",
        "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT", "EQUITY", "00:00", "UTC", False,
    )



def _allow_another_entry(engine):
    # A realized loss shrinks the normal exposure cap below the fixed 100
    # notional. Restore the test account to its starting equity so the next
    # paper entry still fits; this does not change production sizing.
    engine.balance = 1000.0
    portfolio = getattr(engine, "portfolio", None)
    if portfolio is not None and hasattr(portfolio, "balance"):
        portfolio.balance = 1000.0
    engine.on_price(engine.symbol, 100.0)
    engine.last_execution_time = None
    engine.pending_order = False
    engine.price_ready = True
    engine.last_market_update = __import__("time").time()

def _enter(engine, name="late-entry"):
    return engine.try_entry({
        "id": name, "traceId": name, "direction": "BUY", "side": "BUY",
        "runtimeSymbolContext": RUNTIME_CONTEXT,
    })


def _bind(tmp_path, engine, account=None):
    governance_state["emergency_stop"] = False
    account = account or _account()
    clock = [datetime.now(timezone.utc)]
    snapshots = [None]
    app = SimpleNamespace(state=SimpleNamespace())

    def read_loss():
        return snapshots[0]

    result = bind_internal_paper_prop_runtime(
        app, engine, account, read_loss, base_dir=tmp_path, authority=PROP_PAPER_AUTHORITY,
    )
    service = app.state.prop_paper_protection

    def observe(equity, balance):
        clock[0] = datetime.now(timezone.utc)
        from backend.prop_trading.pre_breach import PaperPropLoss
        day = clock[0].replace(hour=0, minute=0, second=0, microsecond=0)
        snapshots[0] = PaperPropLoss(
            account.account_id, D(balance), D(equity), D(balance) - account.initial_balance,
            D(equity) - D(balance), account.initial_balance, day, clock[0], True,
        )
        service.clock = lambda: clock[0]

    return app, service, observe, result


def _apply(service, *, daily=False, maximum=False, per_trade=True, stop="4.50"):
    per = ProtectionBand(D("0"), D("0"), D("0"), False, False) if D(stop) == 0 or not per_trade else ProtectionBand(
        D(stop), D("4.00"), D("0.50"), True, False,
    )
    return service.apply(
        account_id=service.account.account_id, contract_version=service.account.version,
        expected_revision=service.revision,
        daily=ProtectionBand(D("4.50"), D("4.00"), D("0.50"), daily, False),
        maximum=ProtectionBand(D("9.00"), D("8.00"), D("1.00"), maximum, False),
        exit_on_stop=False, per_trade=per,
    )


def test_flat_engine_still_binds_without_late_history(tmp_path):
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    _, service, observe, result = _bind(tmp_path, engine)
    assert result == "BOUND"
    observe("1000", "1000")
    state = _apply(service, stop="0")
    assert state["protectionDisplayStatus"] == "READY"
    assert _enter(engine) is None
    engine.close_position(55, "MANUAL")
    observe("955", "955")
    assert "PER_TRADE" not in service.evaluate()["stopRules"]


def test_historical_close_is_excluded_and_equity_baseline_remains(tmp_path):
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    assert _enter(engine, "old") is None
    engine.close_position(55, "MANUAL")
    old_id = engine.trade_history[-1]["tradeId"]
    _, service, observe, _ = _bind(tmp_path, engine)
    assert old_id in service.excluded_trade_ids
    assert old_id not in service.judged_trade_ids
    observe("955", "955")
    state = _apply(service, daily=True, per_trade=True)
    assert state["stopRules"] == ("DAILY",)
    assert "PER_TRADE" not in state["stopRules"]
    assert state["protectionDisplayStatus"] == "STOPPED"
    assert old_id not in service.judged_trade_ids


def test_pre_existing_position_can_close_without_per_trade_judgment(tmp_path):
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    assert _enter(engine, "open-before") is None
    order_id = engine.actual_position["order_id"]
    _, service, observe, _ = _bind(tmp_path, engine)
    assert order_id in service.pre_existing_position_ids
    observe("1000", "1000")
    _apply(service)
    engine.close_position(99, "EMERGENCY")
    assert engine.actual_position is None
    observe("999", "999")
    state = service.evaluate()
    assert "PER_TRADE" not in state["stopRules"]
    assert order_id not in service.judged_trade_ids
    _allow_another_entry(engine)
    assert _enter(engine, "after") is None
    assert engine.actual_position["paperPropGeneration"] == service.generation
    engine.close_position(55, "MANUAL")
    observe("954", "954")
    stopped = service.evaluate()
    assert stopped["stopRules"] == ("PER_TRADE",)
    assert stopped["stopReason"] == "PROP_PROTECTION_STOP"


def test_duplicate_restart_switch_and_corrupt_file(tmp_path):
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    app, service, observe, _ = _bind(tmp_path, engine)
    observe("1000", "1000")
    _apply(service)
    assert _enter(engine, "once") is None
    engine.close_position(55, "MANUAL")
    trade_id = engine.trade_history[-1]["tradeId"]
    observe("955", "955")
    assert service.evaluate()["protectionDisplayStatus"] == "STOPPED"
    resumed = service.restart(service.account.account_id, service.revision)
    assert resumed["protectionDisplayStatus"] == "ACTIVE"
    assert trade_id in service.judged_trade_ids
    observe("955", "955")
    assert "PER_TRADE" not in service.evaluate()["stopRules"]
    assert bind_internal_paper_prop_runtime(
        app, engine, service.account, service.read_loss, base_dir=tmp_path, authority="NORMAL",
    ) == "DETACHED_HISTORY_PRESERVED"
    assert prop_paper_dedup_path(tmp_path).is_file()
    _allow_another_entry(engine)
    assert _enter(engine, "normal-gap") is None
    engine.close_position(90, "MANUAL")
    normal_id = engine.trade_history[-1]["tradeId"]
    engine.paper_prop_protection = None
    rebound = bind_internal_paper_prop_runtime(
        app, engine, service.account, service.read_loss, base_dir=tmp_path, authority=PROP_PAPER_AUTHORITY,
    )
    assert rebound == "BOUND"
    restored = app.state.prop_paper_protection
    assert trade_id in restored.judged_trade_ids
    assert normal_id in restored.excluded_trade_ids
    assert restored.generation == service.generation
    path = prop_paper_dedup_path(tmp_path)
    original = path.read_text(encoding="utf-8")
    path.write_text("{", encoding="utf-8")
    broken_engine, _, _ = paper_engine()
    broken = PaperPropProtection(
        broken_engine, service.account, lambda: None, dedup_path=path,
    )
    assert broken.dedup_persistence == "UNREADABLE"
    assert broken.evaluate()["protectionDisplayStatus"] == "UNVERIFIED"
    assert broken.judged_trade_ids == set()
    # The corrupt file stays corrupt and does not become an empty history.
    assert path.read_text(encoding="utf-8") == "{"
    path.write_text(original, encoding="utf-8")
    loaded = json.loads(original)
    assert loaded["schema"] == "prop-paper-late-binding-v1"
    assert trade_id in loaded["judgedTradeIds"]


def test_occupied_engine_without_late_bind_is_still_refused():
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    assert _enter(engine, "history") is None
    engine.close_position(102, "MANUAL")
    with pytest.raises(ValueError, match="DEDICATED_FLAT_PAPER_ENGINE_REQUIRED"):
        PaperPropProtection(engine, _account(), lambda: None)
    engine.pending_order = True
    with pytest.raises(ValueError, match="LATE_BIND_PENDING_ORDER"):
        PaperPropProtection(engine, _account("pending"), lambda: None, late_bind=True)


def test_maximum_loss_keeps_equity_baseline_on_late_bind(tmp_path):
    governance_state["emergency_stop"] = False
    engine, _, _ = paper_engine()
    assert _enter(engine, "old-max") is None
    engine.close_position(5, "MANUAL")
    wide = PaperPropAccount(
        "internal-paper-max", "tradingai-internal", "prop-paper", "internal-v1", "challenge",
        D("1000"), D("10"), D("10"), "VERIFIED",
        "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT", "EQUITY", "00:00", "UTC", False,
    )
    _, service, observe, _ = _bind(tmp_path, engine, wide)
    observe("905", "905")
    state = _apply(service, daily=False, maximum=True, per_trade=False)
    assert state["stopRules"] == ("MAXIMUM",)
    assert "DAILY" not in state["stopRules"]
    assert engine.trade_history[-1]["tradeId"] not in service.judged_trade_ids
