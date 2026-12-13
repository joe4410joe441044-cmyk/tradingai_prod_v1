"""NORMAL Money Management: all-rules-OFF must never block on MM alone.

The saved authority, the runtime-effective authority and the executed
authority are separate layers.  These tests pin the operator-facing contract:

* every individual rule OFF (global ON)  -> no MM-specific entry restriction
* a rule ON with a real threshold         -> the configured restriction applies
* threshold 0                            -> the rule is disabled
* unknown / corrupt authority             -> fail closed, never "all OFF"
* runtime metrics unavailable             -> unknown, never "all OFF"
"""

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

from backend.money_management.authority import (
    RULE_DAILY_LOSS,
    RULE_MAXIMUM_DRAWDOWN,
    RULE_RISK_PER_TRADE,
    MoneyManagementAuthoritySource,
    build_authority,
    build_legacy_authority,
)
from backend.money_management.authority_provenance import (
    RuntimeEvaluationState,
    classify_runtime_evaluation,
    monitoring_runtime_evaluation,
)
from backend.money_management.authority_resolver import (
    apply_authority_to_loss_decision,
    resolve_money_management_authority,
)
from backend.money_management.enums import RiskState
from backend.money_management.loss_decision import evaluate_loss_decision
from backend.money_management.loss_models import (
    ActionDecision,
    CashFlowAdjustmentState,
    LossLimitConfig,
    MoneyManagementLossDecisionInput,
)
from backend.money_management.period_aggregation import (
    build_period_aggregate,
    period_for,
)
from backend.money_management.period_models import (
    EquitySource,
    MoneyManagementEquitySnapshot,
    MoneyManagementPnlEvent,
    PERIOD_SCHEMA_VERSION,
    PeriodType,
    PnlEventSource,
    PnlEventType,
)

D = Decimal
NOW = datetime(2026, 12, 13, 7, 30, tzinfo=timezone.utc)

ALL_RULES_OFF = {
    "dailyLoss": False,
    "weeklyLoss": False,
    "monthlyLoss": False,
    "maximumDrawdown": False,
    "riskPerTrade": False,
    "totalExposure": False,
    "singleSymbolExposure": False,
    "maximumPositionNotional": False,
    "maximumLeverage": False,
    "compounding": False,
    "smallAccount": False,
}


def _aggregate(net, period_type=PeriodType.DAILY):
    period = period_for(NOW, period_type)
    event = MoneyManagementPnlEvent(
        PERIOD_SCHEMA_VERSION,
        "e-" + period_type.value,
        NOW,
        NOW,
        PnlEventType.REALIZED_PNL,
        "X",
        D(net),
        D("0"),
        D("0"),
        "USDT",
        PnlEventSource.EXECUTION_NORMALIZED,
        1,
    )
    return build_period_aggregate((event,), period)


def _snapshot(current="1000", peak="1000"):
    current = D(current)
    peak = D(peak)
    drawdown = max(D("0"), peak - current)
    percent = None if peak == 0 else drawdown / peak * D("100")
    return MoneyManagementEquitySnapshot(
        PERIOD_SCHEMA_VERSION,
        NOW,
        "USDT",
        D("1000"),
        current,
        peak,
        drawdown,
        percent,
        EquitySource.NORMALIZED_EQUITY,
    )


def _decision_input(daily="0", weekly="0", monthly="0", snapshot=None):
    return MoneyManagementLossDecisionInput(
        schema_version=PERIOD_SCHEMA_VERSION,
        evaluated_at=NOW,
        currency="USDT",
        daily_aggregate=_aggregate(daily, PeriodType.DAILY),
        weekly_aggregate=_aggregate(weekly, PeriodType.WEEKLY),
        monthly_aggregate=_aggregate(monthly, PeriodType.MONTHLY),
        daily_starting_equity=D("1000"),
        weekly_starting_equity=D("1000"),
        monthly_starting_equity=D("1000"),
        equity_snapshot=snapshot or _snapshot(),
        config=LossLimitConfig(),
        cash_flow_adjustment_state=CashFlowAdjustmentState.NONE,
    )


def _all_off_authority():
    return build_authority(global_enabled=True, rules=dict(ALL_RULES_OFF))


class AllRulesOffBehaviourTests(unittest.TestCase):
    def test_explicit_all_off_resolution_has_no_effective_rule(self):
        resolution = resolve_money_management_authority(
            _all_off_authority(),
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertTrue(resolution.applies)
        self.assertEqual(resolution.effective_rules, ())
        for key in ALL_RULES_OFF:
            self.assertFalse(resolution.loss_rule_enabled(key), key)

    def test_all_off_neutralizes_a_would_be_daily_block(self):
        decision = evaluate_loss_decision(_decision_input(daily="-900"))
        self.assertEqual(decision.action, ActionDecision.BLOCK)

        resolution = resolve_money_management_authority(
            _all_off_authority(),
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        adjusted = apply_authority_to_loss_decision(decision, resolution)
        self.assertEqual(adjusted.action, ActionDecision.ALLOW)
        self.assertEqual(adjusted.risk_state, RiskState.NORMAL)
        self.assertFalse(adjusted.fail_closed)

    def test_all_off_neutralizes_a_would_be_drawdown_block(self):
        decision = evaluate_loss_decision(
            _decision_input(snapshot=_snapshot("500", "1000"))
        )
        self.assertEqual(decision.action, ActionDecision.BLOCK)

        resolution = resolve_money_management_authority(
            _all_off_authority(),
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        adjusted = apply_authority_to_loss_decision(decision, resolution)
        self.assertEqual(adjusted.action, ActionDecision.ALLOW)
        self.assertFalse(adjusted.fail_closed)

    def test_all_off_never_clears_independent_safety(self):
        # Negative equity is not an MM rule: it must survive an all-OFF MM.
        decision = evaluate_loss_decision(
            _decision_input(snapshot=_snapshot("-1", "1000"))
        )
        resolution = resolve_money_management_authority(
            _all_off_authority(),
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        adjusted = apply_authority_to_loss_decision(decision, resolution)
        self.assertEqual(adjusted.action, ActionDecision.BLOCK)

    def test_rule_on_applies_the_configured_restriction(self):
        authority = build_authority(
            global_enabled=True,
            rules={**ALL_RULES_OFF, RULE_DAILY_LOSS: True},
        )
        resolution = resolve_money_management_authority(
            authority,
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertIn(RULE_DAILY_LOSS, resolution.effective_rules)
        decision = evaluate_loss_decision(_decision_input(daily="-900"))
        adjusted = apply_authority_to_loss_decision(decision, resolution)
        self.assertEqual(adjusted.action, ActionDecision.BLOCK)
        self.assertEqual(adjusted.risk_state, RiskState.LOCKED)

    def test_rule_on_below_threshold_allows(self):
        authority = build_authority(
            global_enabled=True,
            rules={**ALL_RULES_OFF, RULE_DAILY_LOSS: True},
        )
        resolution = resolve_money_management_authority(
            authority,
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        adjusted = apply_authority_to_loss_decision(
            evaluate_loss_decision(_decision_input(daily="0")), resolution
        )
        self.assertEqual(adjusted.action, ActionDecision.ALLOW)

    def test_zero_threshold_disables_the_rule(self):
        # A zero *base* threshold means "not configured": the rule must not act
        # and must not be reported as effective.
        authority = build_authority(
            global_enabled=True,
            rules={**ALL_RULES_OFF, RULE_RISK_PER_TRADE: True},
        )
        resolution = resolve_money_management_authority(
            authority,
            base_config=SimpleNamespace(risk_per_trade_pct=Decimal("0")),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertEqual(resolution.effective_rules, ())
        self.assertIn(RULE_RISK_PER_TRADE, resolution.ineffective_rules)

    def test_global_off_also_applies_nothing(self):
        authority = build_authority(
            global_enabled=False,
            rules={**ALL_RULES_OFF, RULE_DAILY_LOSS: True},
        )
        resolution = resolve_money_management_authority(
            authority,
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertEqual(resolution.effective_rules, ())
        adjusted = apply_authority_to_loss_decision(
            evaluate_loss_decision(_decision_input(daily="-900")), resolution
        )
        self.assertEqual(adjusted.action, ActionDecision.ALLOW)


class UnknownAuthorityFailsClosedTests(unittest.TestCase):
    def test_legacy_authority_is_never_treated_as_all_off(self):
        resolution = resolve_money_management_authority(
            build_legacy_authority(global_enabled=False),
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertFalse(resolution.applies)
        decision = evaluate_loss_decision(_decision_input(daily="-900"))
        adjusted = apply_authority_to_loss_decision(decision, resolution)
        # Unchanged: the established MM policy is preserved, not disabled.
        self.assertEqual(adjusted.action, ActionDecision.BLOCK)

    def test_missing_authority_never_disables_rules(self):
        resolution = resolve_money_management_authority(
            None,
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertFalse(resolution.applies)
        self.assertEqual(resolution.effective_rules, ())

    def test_non_persisted_source_is_unknown(self):
        authority = build_authority(
            global_enabled=True,
            rules=dict(ALL_RULES_OFF),
            source=MoneyManagementAuthoritySource.LEGACY_UNKNOWN,
        )
        resolution = resolve_money_management_authority(
            authority,
            loss_config=LossLimitConfig(),
            config_revision=6,
            runtime_mode="PAPER",
        )
        self.assertFalse(resolution.applies)


class RuntimeEvaluationClassificationTests(unittest.TestCase):
    def test_disabled_mm_is_not_evaluated_not_fault(self):
        result = classify_runtime_evaluation(
            enabled=False,
            lifecycle_running=True,
            runtime_available=True,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(result["reason"], "MONEY_MANAGEMENT_DISABLED")

    def test_bot_stopped_is_not_evaluated(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=False,
            runtime_available=False,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(result["reason"], "MONEY_MANAGEMENT_NOT_RUNNING")

    def test_bot_session_stopped_is_not_evaluated(self):
        # MM is still up but no trading session feeds it, so the last metrics
        # age out. That is a state, not a Money Management fault.
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=False,
            metrics_status="STALE",
            projection_status="ALLOW",
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(result["reason"], "BOT_SESSION_STOPPED")

    def test_right_after_start_is_not_evaluated(self):
        # The hook has not produced its first dispatch yet.
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=True,
            safe_reason="AUTHORITATIVE_EVALUATION_NOT_ESTABLISHED",
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(
            result["reason"], "AUTHORITATIVE_EVALUATION_NOT_ESTABLISHED"
        )

    def test_first_cycle_without_projection_is_not_evaluated(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=True,
            metrics_status="AVAILABLE",
            projection_status=None,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(result["reason"], "FIRST_CYCLE_NOT_EVALUATED")

    def test_never_captured_metrics_are_not_evaluated(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=True,
            metrics_status="UNAVAILABLE",
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(result["reason"], "METRICS_UNAVAILABLE")

    def test_after_the_first_cycle_is_evaluated(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=True,
            bot_session_running=True,
            metrics_status="AVAILABLE",
            projection_status="ALLOW",
            execution_entry_allowed=True,
            active_rule_count=0,
            saved_explicit=True,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.EVALUATED.value)

    def test_metrics_failure_is_a_fault(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=True,
            metrics_status="STALE",
            projection_status="ALLOW",
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.FAULT.value)
        self.assertEqual(result["reason"], "METRICS_STALE")

    def test_failed_evaluation_is_a_fault(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=True,
            safe_reason="AUTHORITATIVE_EVALUATION_FAILED",
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.FAULT.value)
        self.assertEqual(result["reason"], "AUTHORITATIVE_EVALUATION_FAILED")

    def test_recovery_required_is_a_fault(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            recovery_required=True,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.FAULT.value)
        self.assertEqual(result["reason"], "RECOVERY_REQUIRED")

    def test_recovery_required_survives_a_stopped_session(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=False,
            bot_session_running=False,
            recovery_required=True,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.FAULT.value)
        self.assertEqual(result["reason"], "RECOVERY_REQUIRED")

    def test_evaluated_all_off_reports_no_active_rules(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=True,
            metrics_status="AVAILABLE",
            projection_status="ALLOW",
            execution_entry_allowed=True,
            active_rule_count=0,
            saved_explicit=True,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.EVALUATED.value)
        self.assertEqual(result["reason"], "MM_NO_ACTIVE_RULES")
        self.assertEqual(result["entryEffect"], "MM_NO_ACTIVE_RULES")

    def test_evaluated_with_rules_and_block(self):
        result = classify_runtime_evaluation(
            enabled=True,
            lifecycle_running=True,
            runtime_available=True,
            metrics_status="AVAILABLE",
            projection_status="BLOCK",
            execution_entry_allowed=False,
            block_reasons=("DAILY_LOSS_BLOCK",),
            active_rule_count=1,
        )
        self.assertEqual(result["state"], RuntimeEvaluationState.EVALUATED.value)
        self.assertEqual(result["reason"], "MM_BLOCKED")

    def test_monitoring_view_explains_the_unknown(self):
        result = monitoring_runtime_evaluation("STALE")
        self.assertEqual(result["state"], RuntimeEvaluationState.NOT_EVALUATED.value)
        self.assertEqual(result["reason"], "MONITORING_VIEW_IS_LAST_KNOWN")
        self.assertEqual(
            result["liveAuthorityEndpoint"], "/api/money-management/status"
        )
        self.assertEqual(result["snapshotFreshness"], "STALE")


class StatusContractExposesRuntimeEvaluationTests(unittest.TestCase):
    def _boundary(self):
        from tests.test_money_management_api import ready_boundary

        return ready_boundary()[0]

    def test_status_reports_an_evaluated_runtime(self):
        payload = self._boundary().get_status().to_dict()
        evaluation = payload["runtimeEvaluation"]
        self.assertIsNotNone(evaluation)
        self.assertEqual(evaluation["state"], "EVALUATED")
        self.assertIn(
            evaluation["reason"],
            {"MM_ALLOW", "MM_NO_ACTIVE_RULES", "MM_BLOCKED", "MM_EVALUATED", "MM_AUTHORITY_NOT_EXPLICIT"},
        )
        self.assertIn(evaluation["entryEffect"], {"MM_EVALUATED", "MM_NO_ACTIVE_RULES"})

    def test_monitoring_keeps_unknown_but_explains_why(self):
        payload = self._boundary().get_monitoring(view_authority="PAPER")
        self.assertEqual(payload["effectiveAuthority"], "UNKNOWN")
        self.assertEqual(payload["currentRuntime"], "UNKNOWN")
        evaluation = payload["runtimeEvaluation"]
        self.assertEqual(evaluation["state"], "NOT_EVALUATED")
        self.assertEqual(evaluation["reason"], "MONITORING_VIEW_IS_LAST_KNOWN")

    def test_status_reports_a_stopped_session_as_not_evaluated(self):
        boundary = self._boundary()
        registration = boundary._app.state.money_management_runtime_hook
        registration.bot_manager.lifecycle_state = "STOPPED"
        payload = boundary.get_status().to_dict()
        evaluation = payload["runtimeEvaluation"]
        self.assertEqual(evaluation["state"], "NOT_EVALUATED")
        self.assertEqual(evaluation["reason"], "BOT_SESSION_STOPPED")
        self.assertEqual(evaluation["entryEffect"], "NOT_EVALUATED")
        # The independent status contract is unchanged: still fail-closed.
        self.assertFalse(payload["available"])
        self.assertFalse(payload["executionEntryAllowed"])

    def test_authority_payload_marks_all_rules_off_without_implying_a_block(self):
        boundary = self._boundary()
        payload = boundary._authority_payload()
        effective = list(boundary._authority.effective_rules())
        self.assertEqual(payload["effectiveRuleCount"], len(effective))
        if payload["entryEffect"] not in {"MM_DISABLED", "AUTHORITY_UNKNOWN"}:
            self.assertEqual(
                payload["entryEffect"],
                "MM_NO_ACTIVE_RULES" if not effective else "MM_EVALUATED",
            )


if __name__ == "__main__":
    unittest.main()
