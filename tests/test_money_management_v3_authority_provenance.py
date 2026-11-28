"""V3 SAVED / EFFECTIVE / EXECUTED authority and execution-trace contracts."""

import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from backend.money_management.authority import (
    ALL_RULE_KEYS,
    RULE_COMPOUNDING,
    RULE_DAILY_LOSS,
    RULE_MAXIMUM_DRAWDOWN,
    RULE_MONTHLY_LOSS,
    RULE_PROFIT_LOCK,
    RULE_RISK_PER_TRADE,
    RULE_SMALL_ACCOUNT,
    MoneyManagementAuthoritySource,
    build_authority,
    build_default_authority,
    build_legacy_authority,
)
from backend.money_management.authority_provenance import (
    RuleRuntimeState,
    SmallAccountState,
    build_authority_provenance,
    classify_small_account,
    rule_runtime_application_states,
    unused_field_classification,
)
from backend.money_management.enums import RiskState
from backend.money_management.loss_reason_models import (
    BlockReason,
    LossMetric,
    LossReasonContract,
    PeriodCode,
    ReasonCode,
    RecommendedAction,
)
from backend.runtime.ExecutionRuntime import ExecutionRuntime

NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)


def _all(enabled):
    return {key: enabled for key in ALL_RULE_KEYS}


def explicit(enabled, rules=None):
    return build_authority(
        global_enabled=enabled,
        rules=rules if rules is not None else _all(True),
        source=MoneyManagementAuthoritySource.PERSISTED,
    )


def decision(*, evaluated_at=NOW, blocks=(), metrics=()):
    return LossReasonContract(
        "money-management-loss-reason/v1",
        evaluated_at,
        RiskState.LOCKED if blocks else RiskState.NORMAL,
        RecommendedAction.BLOCK_EXECUTION
        if blocks
        else RecommendedAction.CONTINUE,
        ReasonCode.MONTHLY_LOSS_BLOCK if blocks else ReasonCode.NONE,
        (),
        (),
        blocks,
        (),
        (),
        metrics,
        False,
    )


class SavedEffectiveExecutedTests(unittest.TestCase):
    def test_runtime_unavailable_never_claims_effective_or_executed(self):
        provenance = build_authority_provenance(
            authority=explicit(True),
            saved_revision=4,
            saved_source="PERSISTED",
            saved_updated_at=NOW - timedelta(minutes=5),
            runtime_mode=None,
            runtime_available=False,
            decision=decision(),
        )
        self.assertEqual(provenance["savedRevision"], 4)
        self.assertTrue(provenance["savedGlobalEnabled"])
        self.assertEqual(provenance["runtimeAuthority"], "UNKNOWN")
        self.assertIsNone(provenance["effectiveRevision"])
        self.assertIsNone(provenance["effectiveGlobalEnabled"])
        self.assertEqual(provenance["effectiveRules"], [])
        self.assertEqual(provenance["executionAuthority"], "UNKNOWN")
        self.assertIsNone(provenance["executionRevision"])
        self.assertIsNone(provenance["executionTimestamp"])
        for state in provenance["effectiveRuleStates"].values():
            self.assertEqual(state, RuleRuntimeState.UNKNOWN.value)

    def test_effective_layer_requires_a_connected_runtime(self):
        provenance = build_authority_provenance(
            authority=explicit(True),
            saved_revision=2,
            saved_source="PERSISTED",
            runtime_mode="PAPER",
            runtime_available=True,
        )
        self.assertEqual(provenance["runtimeAuthority"], "EXPLICIT_ON")
        self.assertEqual(provenance["effectiveRevision"], 2)
        self.assertTrue(provenance["effectiveGlobalEnabled"])
        self.assertIn(RULE_DAILY_LOSS, provenance["effectiveRules"])

    def test_legacy_authority_is_unknown_at_every_layer(self):
        provenance = build_authority_provenance(
            authority=build_legacy_authority(global_enabled=True),
            saved_revision=1,
            saved_source="PERSISTED",
            runtime_mode="PAPER",
            runtime_available=True,
            decision=decision(),
        )
        self.assertEqual(provenance["savedAuthorityState"], "UNKNOWN")
        self.assertIsNone(provenance["savedGlobalEnabled"])
        self.assertFalse(provenance["savedExplicit"])
        self.assertEqual(provenance["runtimeAuthority"], "UNKNOWN")
        self.assertEqual(provenance["executionAuthority"], "UNKNOWN")
        self.assertTrue(
            all(
                state == RuleRuntimeState.UNKNOWN.value
                for state in provenance["ruleStates"].values()
            )
        )

    def test_executed_layer_tracks_the_decision_after_the_saved_change(self):
        provenance = build_authority_provenance(
            authority=explicit(True),
            saved_revision=7,
            saved_source="PERSISTED",
            saved_updated_at=NOW - timedelta(minutes=10),
            runtime_mode="LIVE",
            runtime_available=True,
            decision=decision(
                blocks=(BlockReason.MONTHLY_LOSS_BLOCK,),
                metrics=(
                    LossMetric(PeriodCode.DAILY, 0, 0),
                    LossMetric(PeriodCode.MONTHLY, 1, 5),
                ),
            ),
            evaluated_rules=(RULE_DAILY_LOSS, RULE_MONTHLY_LOSS),
            blocked_rules=(RULE_MONTHLY_LOSS,),
        )
        self.assertEqual(provenance["executionAuthority"], "KNOWN")
        self.assertEqual(provenance["executionRevision"], 7)
        self.assertEqual(provenance["executionDecision"], "LOCKED")
        self.assertEqual(provenance["executionTimestamp"], "2026-11-28T12:00:00Z")
        self.assertEqual(
            provenance["ruleStates"][RULE_MONTHLY_LOSS],
            RuleRuntimeState.BLOCKED.value,
        )
        self.assertEqual(
            provenance["ruleStates"][RULE_DAILY_LOSS],
            RuleRuntimeState.EVALUATED.value,
        )

    def test_decision_predating_the_saved_change_is_not_current_execution(self):
        provenance = build_authority_provenance(
            authority=explicit(True),
            saved_revision=9,
            saved_source="PERSISTED",
            saved_updated_at=NOW,
            runtime_mode="LIVE",
            runtime_available=True,
            decision=decision(evaluated_at=NOW - timedelta(minutes=10)),
        )
        self.assertEqual(provenance["executionAuthority"], "UNKNOWN")
        self.assertIsNone(provenance["executionRevision"])
        self.assertIsNone(provenance["executionTimestamp"])

    def test_global_off_marks_saved_rules_not_applied(self):
        states = rule_runtime_application_states(
            explicit(False), runtime_available=True
        )
        for key in ALL_RULE_KEYS:
            self.assertIn(
                states[key],
                (
                    RuleRuntimeState.NOT_APPLIED.value,
                    RuleRuntimeState.UNKNOWN.value,
                ),
            )
            self.assertNotEqual(states[key], RuleRuntimeState.EFFECTIVE.value)

    def test_saved_but_disabled_rule_is_not_effective(self):
        rules = _all(True)
        rules[RULE_RISK_PER_TRADE] = False
        states = rule_runtime_application_states(
            explicit(True, rules), runtime_available=True
        )
        self.assertEqual(
            states[RULE_RISK_PER_TRADE], RuleRuntimeState.CONFIGURED.value
        )
        self.assertEqual(
            states[RULE_DAILY_LOSS], RuleRuntimeState.EFFECTIVE.value
        )

    def test_diverging_saved_switch_is_not_presented_as_effective(self):
        # Saved ON while the persisted runtime flag is OFF: the switch is
        # saved but the runtime does not consume it.
        rules = _all(True)
        states = rule_runtime_application_states(
            explicit(True, rules),
            runtime_available=True,
            ineffective_rules={RULE_COMPOUNDING},
        )
        self.assertEqual(
            states[RULE_COMPOUNDING], RuleRuntimeState.NOT_APPLIED.value
        )
        provenance = build_authority_provenance(
            authority=explicit(True, rules),
            saved_revision=1,
            saved_source="PERSISTED",
            runtime_mode="PAPER",
            runtime_available=True,
            ineffective_rules={RULE_COMPOUNDING},
        )
        self.assertEqual(provenance["ineffectiveRules"], [RULE_COMPOUNDING])
        self.assertEqual(
            provenance["ruleStates"][RULE_COMPOUNDING],
            RuleRuntimeState.NOT_APPLIED.value,
        )

    def test_quarantined_fields_are_never_active(self):
        rules = _all(True)
        states = rule_runtime_application_states(
            explicit(True, rules), runtime_available=True
        )
        self.assertEqual(
            states[RULE_PROFIT_LOCK], RuleRuntimeState.NOT_APPLIED.value
        )
        classification = unused_field_classification(explicit(True, rules))
        self.assertEqual(
            classification[RULE_PROFIT_LOCK], "CONFIGURED_NOT_EFFECTIVE"
        )
        off_rules = _all(True)
        off_rules[RULE_PROFIT_LOCK] = False
        self.assertEqual(
            unused_field_classification(explicit(True, off_rules))[
                RULE_PROFIT_LOCK
            ],
            "FUTURE_FEATURE",
        )


class SmallAccountStateTests(unittest.TestCase):
    def _classify(self, **overrides):
        values = dict(
            configured=True,
            runtime_mode="LIVE",
            runtime_available=True,
            entry_authority="MANUAL",
            loop_enabled=False,
            position_flat=True,
            pending_known=True,
            pending=False,
            margin_mode_known=True,
            margin_mode="ISOLATED",
            margin_mode_compatible=True,
            leverage_explicit=True,
            leverage=3,
            max_leverage=3,
            symbol="XRPUSDTM",
            allowed_symbol="XRPUSDTM",
            configured_symbol="XRPUSDTM",
            last_sizing=None,
        )
        values.update(overrides)
        return classify_small_account(**values)

    def test_disabled_when_not_configured(self):
        result = self._classify(configured=False)
        self.assertEqual(result["state"], SmallAccountState.DISABLED.value)
        self.assertFalse(result["effective"])

    def test_unknown_when_runtime_unavailable(self):
        result = self._classify(runtime_available=False)
        self.assertEqual(result["state"], SmallAccountState.UNKNOWN.value)
        result = self._classify(runtime_mode=None)
        self.assertEqual(result["state"], SmallAccountState.UNKNOWN.value)

    def test_paper_is_not_eligible(self):
        result = self._classify(runtime_mode="PAPER")
        self.assertEqual(result["state"], SmallAccountState.NOT_ELIGIBLE.value)
        self.assertEqual(result["reason"], "RUNTIME_MODE_NOT_LIVE")

    def test_bot_loop_is_not_eligible(self):
        result = self._classify(entry_authority="BOT", loop_enabled=True)
        self.assertEqual(result["state"], SmallAccountState.NOT_ELIGIBLE.value)
        self.assertFalse(result["eligible"])

    def test_configuration_alone_is_not_effective(self):
        result = self._classify()
        self.assertEqual(result["state"], SmallAccountState.ELIGIBLE.value)
        self.assertTrue(result["eligible"])
        self.assertFalse(result["effective"])

    def test_actual_sizing_exception_is_effective(self):
        result = self._classify(
            last_sizing={
                "sizingPolicyMode": "SMALL_ACCOUNT_MINIMUM_CONTRACT",
                "smallAccountExceptionApplied": True,
                "normalSizingResult": "NO_VALID_QUANTITY_FOR_RISK_POLICY",
            }
        )
        self.assertEqual(result["state"], SmallAccountState.EFFECTIVE.value)
        self.assertTrue(result["effective"])
        self.assertEqual(
            result["lastSizingPolicyMode"],
            "SMALL_ACCOUNT_MINIMUM_CONTRACT",
        )

    def test_unknown_margin_authority_cannot_be_effective(self):
        result = self._classify(margin_mode_known=None)
        self.assertEqual(result["state"], SmallAccountState.UNKNOWN.value)
        self.assertFalse(result["effective"])


class ExecutionTraceTests(unittest.TestCase):
    class _Engine:
        def __init__(self, submit_result):
            self.mode = "live"
            self.config = {"mode": "live", "dry_run": False}
            self.exchange = None
            self.symbol = "XRPUSDTM"
            self.paper_orders = []
            self.actual_position = None
            self.submit_result = submit_result
            self.submit_calls = 0

        def build_live_readiness(self):
            return {"realOrderAllowed": True, "blockReasons": []}

        def submit_signal(self, signal):
            self.submit_calls += 1
            return self.submit_result

    def _handoff(self, submit_result):
        engine = self._Engine(submit_result)
        runtime = ExecutionRuntime()
        runtime.set_engine(engine)
        runtime.handoff_adapter_output({"id": 1, "side": "BUY"})
        return runtime, engine

    def test_rejected_live_entry_is_not_recorded_as_submitted(self):
        runtime, engine = self._handoff(
            {
                "success": False,
                "status": "rejected",
                "submitted": False,
                "accepted": False,
                "reason": "MM_BLOCKED",
            }
        )
        self.assertEqual(engine.submit_calls, 1)
        self.assertFalse(runtime.handoff_executed)
        self.assertEqual(runtime.handoff_blocked_reason, "MM_BLOCKED")
        self.assertFalse(runtime.handoff_result["submitted"])

    def test_accepted_live_entry_is_submitted(self):
        runtime, engine = self._handoff(None)
        self.assertEqual(engine.submit_calls, 1)
        self.assertTrue(runtime.handoff_executed)
        self.assertIsNone(runtime.handoff_blocked_reason)


class StatusContractTests(unittest.TestCase):
    def test_status_exposes_three_layer_provenance_and_small_account(self):
        from tests.test_money_management_api import ready_boundary

        boundary, _app, _dispatcher, _lifecycle, _clock = ready_boundary()
        status = boundary.get_status().to_dict()
        self.assertIn("provenance", status)
        provenance = status["provenance"]
        for key in (
            "savedRevision",
            "savedGlobalEnabled",
            "savedRuleStates",
            "runtimeMode",
            "runtimeAvailable",
            "runtimeAuthority",
            "effectiveRevision",
            "effectiveGlobalEnabled",
            "effectiveRules",
            "executionRevision",
            "executionAuthority",
            "executionDecision",
            "executionTimestamp",
        ):
            self.assertIn(key, provenance)
        self.assertIn("smallAccountAuthority", status)
        self.assertIn(
            status["smallAccountAuthority"]["state"],
            {state.value for state in SmallAccountState},
        )

    def test_monitoring_keeps_last_known_out_of_current(self):
        from tests.test_money_management_api import ready_boundary

        boundary, _app, _dispatcher, _lifecycle, _clock = ready_boundary()
        response = boundary.get_monitoring(view_authority="PAPER")
        self.assertEqual(response["currentRuntime"], "UNKNOWN")
        self.assertEqual(response["effectiveAuthority"], "UNKNOWN")
        self.assertEqual(response["executedAuthority"], "UNKNOWN")
        self.assertEqual(response["currentMMBlock"], "UNKNOWN")
        self.assertIn("provenance", response)


class PropIsolationTests(unittest.TestCase):
    def test_normal_mm_source_never_imports_prop_trading(self):
        import ast
        from pathlib import Path

        root = (
            Path(__file__).resolve().parents[1]
            / "backend"
            / "money_management"
        )
        offenders = []
        for path in root.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    if node.module and "prop_trading" in node.module:
                        offenders.append((path.name, node.module))
                elif isinstance(node, ast.Import):
                    for alias in node.names:
                        if "prop_trading" in alias.name:
                            offenders.append((path.name, alias.name))
        self.assertEqual(offenders, [])

    def test_normal_mm_config_has_no_prop_rule_fields(self):
        import dataclasses

        from backend.money_management.loss_application_registration import (
            build_default_money_management_config,
        )

        config = build_default_money_management_config()
        prop_fields = [
            field.name
            for field in dataclasses.fields(config)
            if "prop" in field.name.lower()
            or "challenge" in field.name.lower()
        ]
        self.assertEqual(prop_fields, [])


if __name__ == "__main__":
    unittest.main()
