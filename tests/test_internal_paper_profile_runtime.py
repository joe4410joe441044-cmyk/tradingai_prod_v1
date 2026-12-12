"""End-to-end lifecycle for the INTERNAL PROP PAPER PROFILE.

Everything here runs on an isolated in-process PAPER engine. No provider is
contacted, no real order is placed, and the NORMAL PAPER path stays untouched.
"""

from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.prop_paper_protection import create_prop_paper_protection_router
from backend.api.prop_paper_profile import (
    create_prop_paper_profile_router,
    register_paper_profile_runtime,
)
from backend.auth.csrf import CSRF_TOKEN_COOKIE, CSRF_TOKEN_HEADER
from backend.auth.dependencies import require_operator_session
from backend.prop_trading.paper_profile import PaperProfileError
from backend.prop_trading.paper_profile_runtime import PaperProfileRuntime
from backend.prop_trading.paper_profile_store import PaperProfileStore
from backend.prop_trading.pre_breach import PaperPropClosedTrade
from backend.runtime.governance_runtime import governance_state
from test_paper_trade_pipeline import RUNTIME_CONTEXT, paper_engine

NOW = datetime(2026, 1, 2, 12, 0, tzinfo=timezone.utc)


def _payload(**overrides):
    payload = {
        "profileName": "INTERNAL PAPER",
        "simulationCapital": "1000",
        "dailyLossLimit": "5",
        "dailyLimitEnabled": True,
        "maximumLossLimit": "10",
        "maximumLimitEnabled": True,
        "maxLossPerTrade": "4",
        "perTradeLimitEnabled": True,
        "dailyLossMethod": "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        "maximumLossMethod": "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT",
        "dailyResetTime": "00:00",
        "timezone": "UTC",
        "protectionEnabled": True,
        "stopRestartConditions": "OPERATOR_RESTART",
    }
    payload.update(overrides)
    return payload


def _setup(tmp_path, *, clock=None, engine=None, base_dir=None):
    governance_state["emergency_stop"] = False
    engine = engine or paper_engine()[0]
    clock = clock or [NOW]
    app = FastAPI()
    store = PaperProfileStore(tmp_path / "profile.json")
    manager = PaperProfileRuntime(
        app,
        store=store,
        engine_provider=lambda: engine,
        base_dir=base_dir or (tmp_path / "runtime"),
        clock=lambda: clock[0],
    )
    register_paper_profile_runtime(app, manager)
    app.include_router(create_prop_paper_profile_router())
    app.include_router(create_prop_paper_protection_router())
    return app, engine, manager, store, clock


def _confirmed(manager, payload=None):
    manager.save_draft(payload or _payload(), 0)
    manager.validate(1)
    manager.confirm(1)
    return manager.activate(1)


def _enter(engine, entry_id="internal-paper-entry"):
    return engine.try_entry({
        "id": entry_id,
        "traceId": "internal-paper-cycle",
        "direction": "BUY",
        "side": "BUY",
        "runtimeSymbolContext": RUNTIME_CONTEXT,
    })


def _advance(clock, seconds=1):
    clock[0] += timedelta(seconds=seconds)
    return clock


def _set_equity(engine, equity):
    """Write a coherent realized loss into the isolated paper portfolio."""

    initial = D(str(engine.portfolio.initial_balance))
    target = D(str(equity))
    engine.portfolio.balance = float(target)
    engine.portfolio.realized_pnl = float(target - initial)
    engine.unrealized_pnl = 0.0


def test_advancing_clock_does_not_pin_loss_authority_unknown(tmp_path):
    """A live clock must not be rejected as a future sample.

    The evaluation timestamps itself before it samples the ledger, so a
    real clock returns an ``observed_at`` a few microseconds ahead of the
    evaluation instant. Treating that as "from the future" would keep the
    protection at LOSS_AUTHORITY_UNKNOWN forever, which is what production
    did while the frozen-clock tests passed.
    """

    ticks = iter(range(1, 10000))
    clock = [NOW]

    def advancing():
        # Every call moves the process clock forward, like datetime.now().
        clock[0] = NOW + timedelta(microseconds=next(ticks))
        return clock[0]

    app, engine, manager, store, _ = _setup(tmp_path)
    manager.clock = advancing
    activated = _confirmed(manager)
    runtime = activated["runtime"]
    assert runtime["evaluationStatus"] == "FRESH"
    assert runtime["lossAuthority"] == "SERVER_BOUND_PAPER_PROP_LEDGER"
    assert runtime["protectionDisplayStatus"] == "ACTIVE"
    assert runtime["entryBlockState"] == "INACTIVE"
    assert runtime["lossPercent"]["DAILY"] == "0.000000"

    service = engine.paper_prop_protection
    service.clock = advancing
    state = service.evaluate()
    assert state["evaluationStatus"] == "FRESH"
    assert state["stopReason"] is None


def test_profile_create_save_reload_validate_confirm_activate(tmp_path):
    app, engine, manager, store, clock = _setup(tmp_path)
    initial = manager.status()
    assert initial["profileConfigured"] is False
    assert initial["profileStatus"] == "NOT_CONFIGURED"
    assert "SIMULATION_CAPITAL_NOT_SET" in initial["validation"]["blockers"]

    saved = manager.save_draft(_payload(), 0)
    assert saved["profileStatus"] == "DRAFT"
    assert saved["profileRevision"] == 1
    assert saved["profile"]["simulationCapital"] == "1000.00"

    # Reload from a brand-new store instance: persistence is durable.
    assert PaperProfileStore(tmp_path / "profile.json").load().profile_revision == 1

    validated = manager.validate(1)
    assert validated["profileStatus"] == "VALIDATED"
    confirmed = manager.confirm(1)
    assert confirmed["profileStatus"] == "CONFIRMED"
    assert confirmed["confirmedRevision"] == 1

    activated = manager.activate(1)
    assert activated["profileStatus"] == "ACTIVE"
    assert activated["runtimeBindingState"] == "BOUND"
    assert activated["activationGeneration"] == 1
    assert activated["runtime"]["runtimeApplicationStatus"] == "APPLIED"
    assert activated["runtime"]["protectionDisplayStatus"] == "ACTIVE"
    assert activated["runtime"]["entryBlockState"] == "INACTIVE"
    assert activated["runtime"]["perTradeProtectionStatus"] == "ACTIVE"
    assert engine.paper_prop_protection is not None
    assert activated["externalContract"]["verificationStatus"] == "UNVERIFIED"
    assert activated["validation"]["propPaperAuthorityAllowed"] is True


def test_activation_requires_confirmation_and_matching_capital(tmp_path):
    app, engine, manager, store, clock = _setup(tmp_path)
    manager.save_draft(_payload(), 0)
    with pytest.raises(PaperProfileError) as unconfirmed:
        manager.activate(1)
    assert unconfirmed.value.code == "PROFILE_NOT_CONFIRMED"
    assert getattr(engine, "paper_prop_protection", None) is None

    # Capital that does not exist in the PAPER account is never assumed.
    manager2 = PaperProfileRuntime(
        app,
        store=PaperProfileStore(tmp_path / "other.json"),
        engine_provider=lambda: engine,
        base_dir=tmp_path / "runtime",
        clock=lambda: clock[0],
    )
    register_paper_profile_runtime(app, manager2)
    manager2.save_draft(_payload(simulationCapital="2500"), 0)
    manager2.validate(1)
    manager2.confirm(1)
    with pytest.raises(PaperProfileError) as mismatch:
        manager2.activate(1)
    assert mismatch.value.code == "SIMULATION_CAPITAL_MISMATCH"
    assert getattr(engine, "paper_prop_protection", None) is None


def test_unsupported_method_and_missing_limits_are_rejected(tmp_path):
    app, engine, manager, store, clock = _setup(tmp_path)
    with pytest.raises(PaperProfileError) as unsupported:
        manager.save_draft(_payload(dailyLossMethod="ROLLING_24H"), 0)
    assert unsupported.value.code == "PROFILE_METHOD_UNSUPPORTED"

    with pytest.raises(PaperProfileError) as missing_capital:
        manager.save_draft(_payload(simulationCapital=""), 0)
    assert missing_capital.value.field == "simulationCapital"

    # ``0`` means "rule off", never "stop at zero".
    disabled = manager.save_draft(_payload(dailyLossLimit="0", dailyLimitEnabled=True), 0)
    assert disabled["profile"]["dailyLimitEnabled"] is False
    assert disabled["profile"]["dailyLossLimit"] is None


def test_daily_loss_blocks_new_entries_and_releases_at_reset(tmp_path):
    clock = [NOW]
    app, engine, manager, store, _ = _setup(tmp_path, clock=clock)
    # Keep the simulated loss below the engine's own 5% max-drawdown halt, and
    # shrink the fixed size so the reduced 10% single-symbol capacity can still
    # admit the minimum contract.  The entry must be stopped by PROP PAPER, not
    # by an unrelated MM sizing/risk gate.
    engine.config["position_size"] = 90
    _confirmed(manager, _payload(dailyLossLimit="2"))
    status = engine.paper_prop_protection.status()
    assert status["runtimeApplicationStatus"] == "APPLIED"

    assert _enter(engine) is None
    engine.close_position(100, "MANUAL")
    _set_equity(engine, "975")
    _advance(clock)
    state = engine.paper_prop_protection.evaluate()
    assert state["stopRules"] == ("DAILY",)
    assert state["stopReason"] == "PROP_PROTECTION_STOP"
    assert state["entryBlockState"] == "BLOCKED"
    engine.last_execution_time = 0.0  # bypass the engine execution cooldown
    orders_before_stop = len(engine.paper_orders)
    blocked = _enter(engine, "internal-paper-blocked")
    assert blocked["reason"] == "PROP_PROTECTION_STOP"
    assert len(engine.paper_orders) == orders_before_stop

    # A safe exit / manual close is never blocked by the PROP stop.
    assert engine.actual_position is None

    clock[0] += timedelta(days=1)
    _set_equity(engine, "975")
    _advance(clock)
    released = engine.paper_prop_protection.evaluate()
    assert "DAILY" not in released["stopRules"]
    assert released["entryBlockState"] == "INACTIVE"


def test_maximum_loss_stop_survives_a_day_boundary(tmp_path):
    clock = [NOW]
    app, engine, manager, store, _ = _setup(tmp_path, clock=clock)
    _confirmed(manager, _payload(dailyLimitEnabled=False, perTradeLimitEnabled=False))
    _set_equity(engine, "899")
    _advance(clock)
    state = engine.paper_prop_protection.evaluate()
    assert state["stopRules"] == ("MAXIMUM",)
    assert state["releaseCondition"] == "REVALIDATE_AND_OPERATOR_RESTART"

    clock[0] += timedelta(days=1)
    _set_equity(engine, "920")
    _advance(clock)
    still = engine.paper_prop_protection.evaluate()
    assert "MAXIMUM" in still["stopRules"]


def test_per_trade_stop_is_judged_once_and_can_be_restarted(tmp_path):
    clock = [NOW]
    app, engine, manager, store, _ = _setup(tmp_path, clock=clock)
    _confirmed(manager, _payload(dailyLimitEnabled=False, maximumLimitEnabled=False))
    service = engine.paper_prop_protection
    trade_id = "per-trade-close-1"
    service.observe_settled_close(PaperPropClosedTrade(
        trade_id, "internal-paper", clock[0], D("45"), True,
    ))
    _advance(clock)
    state = service.evaluate()
    assert state["stopRules"] == ("PER_TRADE",)
    assert state["perTradeProtectionStatus"] == "BLOCKED"

    restarted = manager.restart(1)
    assert "PER_TRADE" not in restarted["runtime"]["stopRules"]
    service.observe_settled_close(PaperPropClosedTrade(
        trade_id, "internal-paper", clock[0], D("45"), True,
    ))
    _advance(clock)
    assert "PER_TRADE" not in service.evaluate()["stopRules"]


def test_all_limits_off_keeps_authority_without_entry_block(tmp_path):
    app, engine, manager, store, clock = _setup(tmp_path)
    activated = _confirmed(manager, _payload(
        dailyLimitEnabled=False, maximumLimitEnabled=False, perTradeLimitEnabled=False,
    ))
    assert activated["runtimeBindingState"] == "BOUND"
    assert activated["runtime"]["protectionEnabled"] is False
    assert activated["runtime"]["entryBlockState"] == "INACTIVE"

    _set_equity(engine, "500")
    _advance(clock)
    state = engine.paper_prop_protection.evaluate()
    assert state["stopRules"] == ()
    assert state["entryBlockState"] == "INACTIVE"
    assert _enter(engine) is None


def test_deactivate_preserves_history_and_normal_paper_is_isolated(tmp_path):
    app, engine, manager, store, clock = _setup(tmp_path)
    _confirmed(manager)
    assert _enter(engine) is None
    engine.close_position(120, "MANUAL")
    history = list(engine.trade_history)

    detached = manager.deactivate(1)
    assert detached["runtimeBindingState"] == "DETACHED"
    assert detached["profileStatus"] == "CONFIRMED"
    assert getattr(engine, "paper_prop_protection", None) is None
    assert engine.trade_history == history

    # A NORMAL PAPER engine never receives a service.
    normal_engine = paper_engine()[0]
    assert getattr(normal_engine, "paper_prop_protection", None) is None


def test_restart_restore_rebinds_and_keeps_judged_closes(tmp_path):
    clock = [NOW]
    base = tmp_path / "runtime"
    app, engine, manager, store, _ = _setup(tmp_path, clock=clock, base_dir=base)
    _confirmed(manager, _payload(dailyLimitEnabled=False, maximumLimitEnabled=False))
    service = engine.paper_prop_protection
    service.observe_settled_close(PaperPropClosedTrade(
        "restore-close", "internal-paper", clock[0], D("45"), True,
    ))
    _advance(clock)
    assert service.evaluate()["stopRules"] == ("PER_TRADE",)
    engine.paper_prop_protection = None
    app.state.prop_paper_protection = None

    restored_engine = paper_engine()[0]
    restored_app = FastAPI()
    restored_manager = PaperProfileRuntime(
        restored_app,
        store=PaperProfileStore(tmp_path / "profile.json"),
        engine_provider=lambda: restored_engine,
        base_dir=base,
        clock=lambda: clock[0],
    )
    register_paper_profile_runtime(restored_app, restored_manager)
    assert restored_manager.restore() == "BOUND"
    restored = restored_engine.paper_prop_protection
    assert restored is not None
    assert "restore-close" in restored.judged_trade_ids
    _advance(clock)
    assert "PER_TRADE" in restored.evaluate()["stopRules"]


def test_api_requires_operator_and_csrf_and_reports_state(tmp_path):
    app, engine, manager, store, clock = _setup(tmp_path)
    client = TestClient(app)
    path = "/api/prop/paper-profile"
    assert client.get(path).status_code == 401
    assert client.put(path + "/draft", json={"expectedRevision": 0}).status_code == 401

    app.dependency_overrides[require_operator_session] = lambda: "verified-test-operator"
    assert client.put(path + "/draft", json={**_payload(), "expectedRevision": 0}).status_code == 403
    client.cookies.set(CSRF_TOKEN_COOKIE, "fixture")
    client.headers[CSRF_TOKEN_HEADER] = "fixture"

    created = client.put(path + "/draft", json={**_payload(), "expectedRevision": 0})
    assert created.status_code == 200
    assert created.json()["status"]["profileStatus"] == "DRAFT"
    assert client.post(path + "/validate", json={"expectedRevision": 1}).status_code == 200
    assert client.post(path + "/confirm", json={"expectedRevision": 1}).status_code == 200
    activated = client.post(path + "/activate", json={"expectedRevision": 1})
    assert activated.status_code == 200
    assert activated.json()["runtimeApplicationStatus"] == "APPLIED"

    # Stale revision is a conflict, never a silent overwrite.
    stale = client.put(path + "/draft", json={**_payload(), "expectedRevision": 0})
    assert stale.status_code == 409
    assert stale.json()["code"] == "PROFILE_REVISION_CONFLICT"

    protection = client.get("/api/prop/paper-protection/status").json()
    assert protection["runtimeApplicationStatus"] == "APPLIED"
    profile = client.get(path).json()
    assert profile["runtimeBindingState"] == "BOUND"
    assert profile["profileRuntimeMatch"] is True
    assert profile["externalContract"]["verificationStatus"] == "UNVERIFIED"


def test_status_does_not_claim_activation_when_engine_is_stopped(tmp_path):
    clock = [NOW]
    app, engine, manager, store, _ = _setup(tmp_path, clock=clock)
    manager.save_draft(_payload(), 0)
    manager.validate(1)
    manager.confirm(1)
    stopped = PaperProfileRuntime(
        app,
        store=PaperProfileStore(tmp_path / "profile.json"),
        engine_provider=lambda: None,
        base_dir=tmp_path / "runtime",
        clock=lambda: clock[0],
    )
    register_paper_profile_runtime(app, stopped)
    status = stopped.status()
    assert status["runtimeBindingState"] == "UNBOUND"
    assert status["validation"]["paperEngineAvailable"] is False
    assert "PAPER_ENGINE_UNAVAILABLE" in status["validation"]["blockers"]
    assert status["activationEligible"] is False
    with pytest.raises(PaperProfileError) as unavailable:
        stopped.activate(1)
    assert unavailable.value.code == "PAPER_ENGINE_UNAVAILABLE"


def test_store_path_prefers_stable_runtime_root_and_explicit_override(monkeypatch):
    from pathlib import Path

    from backend.prop_trading.paper_profile_store import resolve_default_store_path

    monkeypatch.delenv("TRADINGAI_PROP_PAPER_PROFILE_PATH", raising=False)
    monkeypatch.delenv("TRADINGAI_LOG_DIR", raising=False)
    fallback = resolve_default_store_path()
    assert fallback.parts[-3:] == ("logs", "runtime", "prop_paper_profile.json")

    monkeypatch.setenv("TRADINGAI_LOG_DIR", "/var/lib/tradingai/logs")
    assert resolve_default_store_path() == Path("/var/lib/tradingai/logs/runtime/prop_paper_profile.json")

    monkeypatch.setenv("TRADINGAI_PROP_PAPER_PROFILE_PATH", "/tmp/explicit-profile.json")
    assert resolve_default_store_path() == Path("/tmp/explicit-profile.json")
