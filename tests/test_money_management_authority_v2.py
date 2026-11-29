"""P0 user-authority repair: global/per-rule ON/OFF, persistence, MM OFF execution."""

import json
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

from backend.money_management.authority import (
    ALL_RULE_KEYS,
    RULE_DAILY_LOSS,
    RULE_MAXIMUM_DRAWDOWN,
    RULE_MONTHLY_LOSS,
    MoneyManagementAuthoritySource,
    build_authority,
    build_default_authority,
    build_legacy_authority,
    parse_authority,
    rule_evaluation_states,
)
from backend.money_management.config_persistence import (
    MoneyManagementConfigStore,
)
from backend.money_management.config_resolver import (
    loss_limit_config_from_money_management_config,
)
from backend.money_management.loss_application_registration import (
    build_default_money_management_config,
)
from backend.money_management.loss_execution_guard_models import (
    LossExecutionEntryDecision,
    LossExecutionOperation,
)
from backend.money_management.loss_execution_integration import (
    LossExecutionAdmissionReason,
    LossExecutionAdmissionResult,
    LossExecutionIntent,
    MoneyManagementExecutionEntryGate,
)
from backend.money_management.loss_http_api import (
    MoneyManagementHttpBoundary,
)
from backend.money_management.loss_models import LossReason
from backend.money_management.loss_decision import evaluate_loss_decision
from backend.money_management.loss_runtime_evaluation_bridge import (
    LossRuntimeEvaluationBridge,
)
from backend.money_management.order_sizing import (
    OrderSizingAuthority,
    SizingRejected,
)
from Bot.engine.execution_engine import ExecutionEngine
from tests.test_money_management_api import ready_boundary
from tests.test_money_management_execution_integration import (
    attach_runtime_health,
    gate,
    intent,
)
from tests.test_money_management_loss_decision import inp
from tests.test_money_management_loss_governance_projection_dispatcher import (
    Lifecycle,
    application,
    reason,
    runtime_snapshot,
)
from tests.test_money_management_loss_runtime_update_dispatcher import (
    NOW as RUNTIME_NOW,
)
from backend.money_management.enums import RiskState
from backend.money_management.loss_governance_projection_models import (
    LossEntryPermission,
    LossGovernanceProjection,
)
from backend.money_management.loss_reason_models import (
    BlockReason,
    ReasonCode,
    RecommendedAction,
)
from backend.money_management.loss_runtime_integration_models import (
    GovernanceProjection,
)


D = Decimal
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def _all(enabled):
    return {key: enabled for key in ALL_RULE_KEYS}


def explicit(enabled, rules=None):
    return build_authority(
        global_enabled=enabled,
        rules=rules if rules is not None else _all(True),
        source=MoneyManagementAuthoritySource.PERSISTED,
    )


class AuthorityModelTests(unittest.TestCase):
    def test_global_off_disables_every_rule_toggle(self):
        authority = explicit(False, _all(True))
        self.assertTrue(authority.is_explicitly_disabled)
        for key in ALL_RULE_KEYS:
            self.assertFalse(authority.rule_enabled(key))
        self.assertEqual(authority.enabled_loss_periods(), ())

    def test_rule_off_only_disables_that_rule(self):
        authority = explicit(
            True,
            {**_all(False), RULE_DAILY_LOSS: True, RULE_MAXIMUM_DRAWDOWN: True},
        )
        self.assertTrue(authority.rule_enabled(RULE_DAILY_LOSS))
        self.assertTrue(authority.rule_enabled(RULE_MAXIMUM_DRAWDOWN))
        self.assertFalse(authority.rule_enabled(RULE_MONTHLY_LOSS))
        self.assertEqual(
            authority.enabled_loss_periods(), ("daily", "drawdown")
        )

    def test_legacy_is_neither_on_nor_off(self):
        authority = build_legacy_authority(global_enabled=False)
        self.assertTrue(authority.needs_reconfirmation)
        self.assertFalse(authority.is_explicitly_enabled)
        self.assertFalse(authority.is_explicitly_disabled)
        self.assertFalse(authority.rule_enabled(RULE_DAILY_LOSS))

    def test_quarantined_rules_are_not_effective(self):
        authority = explicit(True, _all(True))
        states = rule_evaluation_states(authority)
        for key in ("profitLock", "cooldowns", "recoveryMultipliers", "multiBot"):
            self.assertEqual(states[key], "CONFIGURED_NOT_EFFECTIVE")

    def test_parse_round_trip(self):
        authority = explicit(True, {**_all(False), RULE_DAILY_LOSS: True})
        self.assertEqual(parse_authority(authority.to_dict()), authority)

    def test_default_does_not_implicitly_enable(self):
        authority = build_default_authority()
        self.assertFalse(authority.explicit)
        self.assertFalse(authority.rule_enabled(RULE_DAILY_LOSS))


class PersistenceTests(unittest.TestCase):
    def _store(self, tmp_path):
        return MoneyManagementConfigStore(
            path=tmp_path / "money_management_config.json"
        )

    def test_authority_persists_and_restores(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            config = build_default_money_management_config()
            authority = explicit(
                False,
                {**_all(True), RULE_MONTHLY_LOSS: False},
            )
            store.save(config, 1, authority=authority)
            state = store.load()
            self.assertIsNotNone(state)
            self.assertEqual(state.authority, authority)
            self.assertFalse(state.authority.global_enabled)
            self.assertFalse(state.authority.rule_saved_enabled(RULE_MONTHLY_LOSS))

    def test_legacy_envelope_is_loaded_without_authority(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            config = build_default_money_management_config()
            envelope = {
                "schemaVersion": 1,
                "configRevision": 3,
                "updatedAt": "2026-10-16T19:33:45Z",
                "config": config.to_dict(),
            }
            store.path.write_text(
                json.dumps(envelope), encoding="utf-8"
            )
            state = store.load()
            self.assertIsNotNone(state)
            self.assertIsNone(state.authority)


class HttpAuthorityTests(unittest.TestCase):
    def _boundary(self, store):
        boundary, app, dispatcher, lifecycle, clock = ready_boundary()
        from backend.money_management.loss_application_registration import (
            MoneyManagementConfigProvider,
        )
        from backend.money_management.config_persistence import (
            load_or_default_money_management_config,
        )

        app.state.money_management = replace(
            app.state.money_management,
            base_config_provider=MoneyManagementConfigProvider(
                load_or_default_money_management_config(store=store)
            ),
        )
        return (
            MoneyManagementHttpBoundary(
                app, dispatcher, timestamp_source=clock, config_store=store
            ),
            app,
            dispatcher,
        )

    def _store(self, tmp_path):
        return MoneyManagementConfigStore(
            path=tmp_path / "money_management_config.json"
        )

    def test_global_off_and_rule_off_persist_and_restart_restore(self, tmp_path=None):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            boundary, _, _ = self._boundary(store)
            result = boundary.update_configuration(
                {
                    "enabled": False,
                    "rules": {**_all(True), RULE_MONTHLY_LOSS: False},
                    "expectedRevision": 1,
                }
            )
            self.assertTrue(result.applied)
            configuration = result.configuration
            self.assertFalse(configuration.enabled)
            self.assertTrue(configuration.authority["explicit"])
            self.assertFalse(configuration.authority["globalEnabled"])
            self.assertFalse(
                configuration.authority["rules"][RULE_MONTHLY_LOSS]
            )

            restarted, _, _ = self._boundary(store)
            restored = restarted.get_configuration()
            self.assertFalse(restored.enabled)
            self.assertFalse(restored.authority["globalEnabled"])
            self.assertFalse(restored.authority["rules"][RULE_MONTHLY_LOSS])
            self.assertTrue(
                restored.authority["needsReconfirmation"] is False
            )

    def test_legacy_threshold_edit_does_not_implicitly_decide_authority(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            legacy_config = build_default_money_management_config()
            store.path.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "configRevision": 2,
                        "updatedAt": "2026-10-16T19:33:45Z",
                        "config": legacy_config.to_dict(),
                    }
                ),
                encoding="utf-8",
            )
            boundary, _, _ = self._boundary(store)
            result = boundary.update_configuration(
                {"monthlyWarningPercent": "3.25", "expectedRevision": 2}
            )
            authority = result.configuration.authority
            self.assertFalse(authority["explicit"])
            self.assertTrue(authority["needsReconfirmation"])
            self.assertFalse(authority["globalEnabled"])
            self.assertEqual(authority["source"], "LEGACY_UNKNOWN")

    def test_legacy_enabled_echo_does_not_create_authority(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            store.path.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "configRevision": 2,
                        "updatedAt": "2026-10-16T19:33:45Z",
                        "config": build_default_money_management_config().to_dict(),
                    }
                ),
                encoding="utf-8",
            )
            boundary, _, _ = self._boundary(store)
            result = boundary.update_configuration(
                {"enabled": False, "expectedRevision": 2}
            )
            self.assertFalse(result.applied)
            self.assertEqual(
                result.safe_reason, "CONFIGURATION_UNCHANGED"
            )
            authority = result.configuration.authority
            self.assertFalse(authority["explicit"])
            self.assertTrue(authority["needsReconfirmation"])
            self.assertEqual(authority["source"], "LEGACY_UNKNOWN")

    def test_legacy_save_with_rules_and_global_is_confirmed(self):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            store.path.write_text(
                json.dumps(
                    {
                        "schemaVersion": 1,
                        "configRevision": 2,
                        "updatedAt": "2026-10-16T19:33:45Z",
                        "config": build_default_money_management_config().to_dict(),
                    }
                ),
                encoding="utf-8",
            )
            boundary, _, _ = self._boundary(store)
            result = boundary.update_configuration(
                {
                    "enabled": False,
                    "rules": {**_all(True), RULE_MONTHLY_LOSS: False},
                    "expectedRevision": 2,
                }
            )
            authority = result.configuration.authority
            self.assertTrue(authority["explicit"])
            self.assertFalse(authority["globalEnabled"])
            self.assertFalse(authority["rules"][RULE_MONTHLY_LOSS])

    def test_rule_only_edit_makes_legacy_explicit(self, tmp_path=None):
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            store = self._store(Path(directory))
            store.save(
                build_default_money_management_config(), 1, authority=None
            )
            boundary, _, _ = self._boundary(store)
            result = boundary.update_configuration(
                {
                    "rules": {**_all(False), RULE_DAILY_LOSS: True},
                    "expectedRevision": 1,
                }
            )
            authority = result.configuration.authority
            self.assertTrue(authority["explicit"])
            self.assertTrue(authority["globalEnabled"])
            self.assertTrue(authority["rules"][RULE_DAILY_LOSS])
            self.assertEqual(
                authority["ruleStates"][RULE_DAILY_LOSS], "ENABLED"
            )


def _blocked_application():
    locked = reason(
        RiskState.LOCKED,
        RecommendedAction.BLOCK_EXECUTION,
        ReasonCode.MONTHLY_LOSS_BLOCK,
        (BlockReason.MONTHLY_LOSS_BLOCK,),
    )
    return application(
        Lifecycle(
            snapshot=runtime_snapshot(
                GovernanceProjection.BLOCK_EXECUTION,
                last_reason=locked,
            )
        )
    )


class ExecutionPolicyTests(unittest.TestCase):
    def test_global_off_skips_mm_block(self):
        app, _ = _blocked_application()
        entry_gate = MoneyManagementExecutionEntryGate(
            app,
            timestamp_source=lambda: RUNTIME_NOW,
            authority_provider=lambda: explicit(False),
        )
        result = entry_gate.evaluate(intent())
        self.assertTrue(result.allowed)
        self.assertIs(result.decision, LossExecutionEntryDecision.ALLOW)
        self.assertIs(
            result.reason,
            LossExecutionAdmissionReason.MONEY_MANAGEMENT_DISABLED,
        )
        self.assertIsNone(result.revision)
        self.assertIsNone(result.sequence)

    def test_global_on_still_blocks(self):
        app, _ = _blocked_application()
        entry_gate = gate(app, authority_provider=lambda: explicit(True))
        result = entry_gate.evaluate(intent())
        self.assertFalse(result.allowed)
        self.assertIs(result.decision, LossExecutionEntryDecision.BLOCK)

    def test_legacy_authority_fails_closed(self):
        app, _ = application()
        entry_gate = MoneyManagementExecutionEntryGate(
            app,
            timestamp_source=lambda: RUNTIME_NOW,
            authority_provider=lambda: build_legacy_authority(False),
        )
        result = entry_gate.evaluate(intent())
        self.assertFalse(result.allowed)
        self.assertIs(result.decision, LossExecutionEntryDecision.UNKNOWN)
        self.assertIs(
            result.reason,
            LossExecutionAdmissionReason.MONEY_MANAGEMENT_AUTHORITY_UNKNOWN,
        )

    def test_mm_off_exit_and_emergency_operations_remain_allowed(self):
        app, _ = application()
        entry_gate = MoneyManagementExecutionEntryGate(
            app,
            timestamp_source=lambda: RUNTIME_NOW,
            authority_provider=lambda: explicit(False),
        )
        for operation in (
            LossExecutionOperation.POSITION_CLOSE,
            LossExecutionOperation.REDUCE_ONLY,
            LossExecutionOperation.PARTIAL_CLOSE,
            LossExecutionOperation.FLATTEN,
            LossExecutionOperation.EMERGENCY_FLATTEN,
            LossExecutionOperation.CANCEL,
        ):
            with self.subTest(operation=operation):
                result = entry_gate.evaluate(
                    LossExecutionIntent(
                        None,
                        None,
                        True,
                        explicit_operation=operation,
                    )
                )
                self.assertTrue(result.allowed)
                self.assertIs(
                    result.reason,
                    LossExecutionAdmissionReason.OPERATION_NOT_GUARDED,
                )

    def test_engine_accepts_mm_disabled_admission_without_revision(self):
        engine = ExecutionEngine(
            exchange=SimpleNamespace(),
            portfolio=SimpleNamespace(initial_balance=1000, balance=1000),
        )
        engine.mode = "paper"
        admission = LossExecutionAdmissionResult(
            LossExecutionOperation.NEW_BUY,
            LossExecutionEntryDecision.ALLOW,
            True,
            LossExecutionAdmissionReason.MONEY_MANAGEMENT_DISABLED,
            datetime.now(timezone.utc),
            None,
            None,
            accepted=True,
        )
        engine.set_execution_entry_guard(lambda intent: admission)
        allowed, rejection = engine._evaluate_execution_entry_guard(
            {
                "symbol": "XRPUSDT",
                "side": "BUY",
                "qty": 1,
                "price": 100,
                "traceId": "t",
            }
        )
        self.assertTrue(allowed)
        self.assertIsNone(rejection)


class SizingAuthorityTests(unittest.TestCase):
    def _engine(self, position_size):
        from unittest.mock import Mock
        from tests.sizing_support import install_sizing

        engine = ExecutionEngine(
            exchange=Mock(),
            portfolio=SimpleNamespace(initial_balance=1000, balance=1000),
        )
        engine.mode = "paper"
        engine.symbol = "XRPUSDTM"
        engine.actual_position = None
        engine.unrealized_pnl = 0
        engine.config.update(
            {
                "position_size": position_size,
                "risk_percent": 1,
                "sl_percent": 1,
                "leverage": 5,
            }
        )
        install_sizing(engine)
        return engine

    def test_engine_mm_off_sizing_uses_trade_quantity_not_mm_caps(self):
        engine = self._engine(200.0)
        engine.money_management_authority_provider = lambda: explicit(False)
        authority = engine._order_sizing_authority(price=D("2"), fresh=True)
        result = authority.size()
        self.assertEqual(D(result["contracts"]), D("100000"))
        self.assertEqual(result["mmAuthority"], "DISABLED")

    def test_engine_mm_on_sizing_applies_mm_exposure(self):
        engine = self._engine(200.0)
        engine.money_management_authority_provider = lambda: explicit(True)
        authority = engine._order_sizing_authority(price=D("2"), fresh=True)
        with self.assertRaises(SizingRejected) as raised:
            authority.size()
        self.assertEqual(
            str(raised.exception), "NO_VALID_QUANTITY_FOR_MM_EXPOSURE"
        )

    def test_engine_mm_off_without_quantity_fails_as_quantity_missing(self):
        engine = self._engine(0.0)
        engine.money_management_authority_provider = lambda: explicit(False)
        authority = engine._order_sizing_authority(price=D("2"), fresh=True)
        with self.assertRaises(SizingRejected) as raised:
            authority.size()
        self.assertEqual(
            str(raised.exception), "ORDER_QUANTITY_NOT_CONFIGURED"
        )

    def test_engine_mm_off_live_mock_sizing_never_orders(self):
        from unittest.mock import Mock
        from tests.sizing_support import install_sizing

        exchange = Mock()
        engine = ExecutionEngine(exchange=exchange, portfolio=None)
        engine.mode = "live"
        engine.symbol = "XRPUSDTM"
        engine.actual_position = None
        engine.config.update(
            {
                "position_size": 200.0,
                "risk_percent": 1,
                "sl_percent": 1,
                "leverage": 5,
                "effective_leverage": 5,
            }
        )
        install_sizing(engine)
        engine.money_management_authority_provider = lambda: explicit(False)

        authority = engine._order_sizing_authority(price=D("2"), fresh=True)
        result = authority.size()
        self.assertTrue(result["valid"])
        self.assertEqual(D(result["contracts"]), D("100000"))
        exchange.place_order.assert_not_called()

    def _authority(self, **changes):
        values = dict(
            symbol="XRPUSDTM",
            price=D("100"),
            equity=D("1000"),
            available=D("1000"),
            risk_percent=D("1"),
            sl_percent=D("1"),
            leverage=D("5"),
            fixed_notional=D("500"),
            position_cap=D("100"),
            symbol_capacity=D("100"),
            total_capacity=D("200"),
            multiplier=D("1"),
            minimum=D("1"),
            step=D("1"),
            maximum=D("1000"),
        )
        values.update(changes)
        return OrderSizingAuthority(**values)

    def test_mm_off_uses_explicit_quantity_and_skips_mm_caps(self):
        result = self._authority(mm_disabled=True).size()
        self.assertEqual(result["contracts"], "5")
        self.assertEqual(result["mmAuthority"], "DISABLED")

    def test_mm_on_applies_exposure_cap(self):
        with self.assertRaises(SizingRejected) as raised:
            self._authority(mm_disabled=False).size()
        self.assertEqual(str(raised.exception), "NO_VALID_QUANTITY_FOR_MM_EXPOSURE")

    def test_mm_off_without_quantity_does_not_guess(self):
        with self.assertRaises(SizingRejected) as raised:
            self._authority(mm_disabled=True, fixed_notional=D("0")).size()
        self.assertEqual(str(raised.exception), "ORDER_QUANTITY_NOT_CONFIGURED")

    def test_individual_rule_off_skips_only_that_cap(self):
        result = self._authority(
            mm_disabled=False,
            mm_position_cap_enabled=False,
            mm_symbol_capacity_enabled=False,
            mm_total_capacity_enabled=False,
            mm_risk_enabled=False,
        ).size()
        self.assertEqual(result["contracts"], "5")


class LossRuleMaskTests(unittest.TestCase):
    def test_disabled_monthly_rule_does_not_block(self):
        decision = evaluate_loss_decision(
            inp(
                m="-50",
                enabled_loss_rules=("daily", "weekly", "drawdown"),
            )
        )
        self.assertNotEqual(decision.primary_reason, LossReason.MONTHLY_LOSS_BLOCK)
        self.assertNotEqual(decision.risk_state, RiskState.LOCKED)

    def test_disabled_drawdown_rule_skips_unknown_fail_closed(self):
        from tests.test_money_management_loss_decision import snapshot

        decision = evaluate_loss_decision(
            inp(
                equity_snapshot=snapshot("0", "0"),
                enabled_loss_rules=("daily", "weekly", "monthly"),
            )
        )
        self.assertNotEqual(
            decision.primary_reason, LossReason.DRAWDOWN_PERCENT_UNKNOWN
        )
        self.assertFalse(decision.fail_closed)

    def test_bridge_passes_only_enabled_periods(self):
        bridge = LossRuntimeEvaluationBridge(
            loss_rules_provider=lambda: explicit(
                True,
                {**_all(False), RULE_DAILY_LOSS: True},
            )
        )
        self.assertEqual(bridge._enabled_loss_rules(), ("daily",))

    def test_bridge_disables_all_when_global_off(self):
        bridge = LossRuntimeEvaluationBridge(
            loss_rules_provider=lambda: explicit(False, _all(True))
        )
        self.assertEqual(bridge._enabled_loss_rules(), ())


class RecoveryRouteSecurityTests(unittest.TestCase):
    def test_recovery_routes_require_operator_session_and_csrf(self):
        from backend.api import money_management as api
        from backend.auth.dependencies import require_operator_session

        for suffix in ("/recovery", "/recovery/accounting-rebase"):
            route = next(
                r for r in api.router.routes if r.path.endswith(suffix)
            )
            self.assertEqual(route.methods, {"POST"})
            dependencies = [d.call for d in route.dependant.dependencies]
            self.assertIn(require_operator_session, dependencies)

        source = (
            Path(api.__file__).resolve().parents[1] / "main.py"
        ).read_text(encoding="utf-8")
        self.assertIn('"/api/money-management/recovery"', source)
        self.assertIn(
            '"/api/money-management/recovery/accounting-rebase"', source
        )


class PaperExecutionEndToEndTests(unittest.TestCase):
    def test_mm_off_manual_paper_entry_and_close(self):
        from backend.runtime.governance_runtime import (
            EMERGENCY_READY,
            governance_state,
        )
        from tests.test_manual_trade_d4_paper_e2e import (
            _build_manager,
            _trade,
        )

        governance_state["emergency_state"] = EMERGENCY_READY
        governance_state["emergency_stop"] = False
        manager, engine, portfolio, _price, _recorder = _build_manager(
            position_size=100.0
        )
        app = SimpleNamespace(state=SimpleNamespace())
        entry_gate = MoneyManagementExecutionEntryGate(
            app,
            timestamp_source=lambda: datetime.now(timezone.utc),
            authority_provider=lambda: explicit(False),
        )
        engine.set_execution_entry_guard(entry_gate.evaluate)
        engine.money_management_authority_provider = lambda: explicit(False)

        entry = _trade(manager, "BUY", "mm-off-paper-entry")
        self.assertTrue(entry["success"], entry)
        self.assertEqual(entry["operation"], "ENTRY_LONG")
        self.assertGreater(entry["approvedQuantity"], 0)

        close = _trade(manager, "SELL", "mm-off-paper-close")
        self.assertTrue(close["success"], close)
        self.assertEqual(close["operation"], "CLOSE_LONG")
        self.assertTrue(manager._execution_control_position_state() == "FLAT")


if __name__ == "__main__":
    unittest.main()
