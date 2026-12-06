"""V5.6 Money Management authority -> runtime execution integration tests.

These are isolated unit/integration tests (no exchange, no real order). They
verify the agreed contract:

* MASTER OFF disables every optional MM rule and produces zero optional blocks,
* individual OFF and zero-threshold rules never block,
* MASTER ON only applies explicitly enabled rules,
* legacy/unknown authority preserves the established runtime policy,
* NORMAL and PROP contexts are isolated,
* SAVED / EFFECTIVE / EXECUTED provenance only uses real runtime evidence,
* disabled optional sizing rules stop blocking while non-MM safety remains.
"""

import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from backend.money_management.authority import (
    build_authority,
    build_legacy_authority,
)
from backend.money_management.authority_resolver import (
    AuthorityResolutionReason,
    apply_authority_to_loss_decision,
    build_runtime_authority_evidence,
    extract_rule_thresholds,
    resolve_money_management_authority,
    set_runtime_authority_evidence,
)
from backend.money_management.enums import RiskState, TradingMode
from backend.money_management.loss_decision import evaluate_loss_decision
from backend.money_management.loss_models import (
    CashFlowAdjustmentState,
    LossLimitConfig,
    LossReason,
    MoneyManagementLossDecisionInput,
)
from backend.money_management.loss_reason_models import (
    LossReasonContract,
    ReasonCode,
    RecommendedAction,
)
from backend.money_management.loss_runtime_evaluation_bridge import (
    LossRuntimeEvaluationBridge,
    LossRuntimeEvaluationStatus,
)
from backend.money_management.loss_runtime_integration_models import (
    GovernanceProjection,
)
from backend.money_management.order_sizing import OrderSizingAuthority, SizingRejected
from backend.money_management.period_aggregation import period_for, build_period_aggregate
from backend.money_management.period_models import (
    EquitySource,
    MoneyManagementEquitySnapshot,
    MoneyManagementPnlEvent,
    PERIOD_SCHEMA_VERSION,
    PeriodType,
    PnlEventSource,
    PnlEventType,
)

from tests.test_money_management_loss_runtime_evaluation_bridge import (
    metrics,
    snapshot as runtime_snapshot,
)
from tests.test_money_management_v55_authority_port import (
    _boundary_with_store,
    _store2,
)

D = Decimal
NOW = datetime(2026, 7, 26, 12, tzinfo=timezone.utc)
CONFIG = LossLimitConfig()


def aggregate(net, typ=PeriodType.DAILY):
    period = period_for(NOW, typ)
    event = MoneyManagementPnlEvent(
        PERIOD_SCHEMA_VERSION,
        "e-" + typ.value,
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


def equity_snapshot(current="1000", peak="1000"):
    c = D(current)
    p = D(peak)
    dd = max(D("0"), p - c)
    pct = None if p == 0 else dd / p * 100
    return MoneyManagementEquitySnapshot(
        PERIOD_SCHEMA_VERSION,
        NOW,
        "USDT",
        D("1000"),
        c,
        p,
        dd,
        pct,
        EquitySource.NORMALIZED_EQUITY,
    )


def decision_input(daily="0", weekly="0", monthly="0", **overrides):
    values = dict(
        schema_version=PERIOD_SCHEMA_VERSION,
        evaluated_at=NOW,
        currency="USDT",
        daily_aggregate=aggregate(daily, PeriodType.DAILY),
        weekly_aggregate=aggregate(weekly, PeriodType.WEEKLY),
        monthly_aggregate=aggregate(monthly, PeriodType.MONTHLY),
        daily_starting_equity=D("1000"),
        weekly_starting_equity=D("1000"),
        monthly_starting_equity=D("1000"),
        equity_snapshot=equity_snapshot(),
        config=CONFIG,
    )
    values.update(overrides)
    return MoneyManagementLossDecisionInput(**values)


def blocked_decision():
    return evaluate_loss_decision(decision_input(daily="-15", monthly="-50"))


def resolve(authority, **kwargs):
    return resolve_money_management_authority(
        authority, loss_config=CONFIG, runtime_mode="PAPER", **kwargs
    )


class ResolverContractTests(unittest.TestCase):
    def test_master_off_disables_every_optional_rule(self):
        authority = build_authority(
            global_enabled=False,
            rules={"dailyLoss": True, "monthlyLoss": True},
        )
        resolution = resolve(authority)
        assert resolution.applies is True
        assert resolution.reason is AuthorityResolutionReason.APPLIED_EXPLICIT_OFF
        assert resolution.effective_rules == ()
        assert resolution.enabled_loss_periods() == ()
        filtered = apply_authority_to_loss_decision(
            blocked_decision(), resolution
        )
        assert filtered.risk_state is RiskState.NORMAL
        assert filtered.reasons == (LossReason.NONE,)

    def test_individual_off_rule_does_not_block(self):
        authority = build_authority(
            global_enabled=True,
            rules={"dailyLoss": False, "monthlyLoss": True},
        )
        filtered = apply_authority_to_loss_decision(
            blocked_decision(), resolve(authority)
        )
        assert filtered.risk_state is RiskState.LOCKED
        assert LossReason.DAILY_LOSS_BLOCK not in filtered.reasons
        assert LossReason.MONTHLY_LOSS_BLOCK in filtered.reasons

    def test_all_rules_off_with_master_on_has_no_optional_block(self):
        authority = build_authority(global_enabled=True, rules={})
        resolution = resolve(authority)
        assert resolution.effective_rules == ()
        filtered = apply_authority_to_loss_decision(
            blocked_decision(), resolution
        )
        assert filtered.risk_state is RiskState.NORMAL

    def test_zero_threshold_disables_rule(self):
        authority = build_authority(
            global_enabled=True, rules={"dailyLoss": True}
        )
        resolution = resolve_money_management_authority(
            authority,
            loss_config={"daily_block_pct": 0},
            runtime_mode="PAPER",
        )
        assert "dailyLoss" in resolution.ineffective_rules
        assert resolution.rule_effective_in_runtime("dailyLoss") is False
        filtered = apply_authority_to_loss_decision(
            evaluate_loss_decision(decision_input(daily="-15")), resolution
        )
        assert filtered.risk_state is RiskState.NORMAL

    def test_legacy_authority_preserves_existing_policy(self):
        resolution = resolve(build_legacy_authority(False))
        assert resolution.applies is False
        assert resolution.reason is AuthorityResolutionReason.AUTHORITY_UNKNOWN
        original = blocked_decision()
        assert apply_authority_to_loss_decision(original, resolution) is original

    def test_non_mm_safety_is_preserved_when_master_off(self):
        authority = build_authority(global_enabled=False, rules={})
        unsafe = evaluate_loss_decision(
            decision_input(equity_snapshot=equity_snapshot("-1", "1000"))
        )
        filtered = apply_authority_to_loss_decision(unsafe, resolve(authority))
        assert filtered.risk_state is RiskState.LOCKED
        assert filtered.primary_reason is LossReason.NEGATIVE_EQUITY

    def test_cash_flow_safety_is_preserved_when_master_off(self):
        authority = build_authority(global_enabled=False, rules={})
        unsafe = evaluate_loss_decision(
            decision_input(
                cash_flow_adjustment_state=CashFlowAdjustmentState.DEPOSIT
            )
        )
        filtered = apply_authority_to_loss_decision(unsafe, resolve(authority))
        assert filtered.primary_reason is LossReason.CASH_FLOW_ADJUSTMENT_UNRESOLVED

    def test_prop_context_never_inherits_normal_rules(self):
        authority = build_authority(
            global_enabled=True, rules={"dailyLoss": True}
        )
        resolution = resolve(authority, account_context="PROP")
        assert resolution.applies is False
        assert (
            resolution.reason
            is AuthorityResolutionReason.ACCOUNT_CONTEXT_NOT_SUPPORTED
        )
        assert resolution.effective_rules == ()

    def test_threshold_extraction_treats_missing_and_zero_as_disabled(self):
        thresholds = extract_rule_thresholds(loss_config={"daily_block_pct": 0})
        assert thresholds["dailyLoss"] is None
        assert thresholds["weeklyLoss"] is None


class BridgeRuntimeConsumptionTests(unittest.TestCase):
    def _bridge(self, authority, evidence_sink=None, context="NORMAL"):
        return LossRuntimeEvaluationBridge(
            trading_mode=TradingMode.PAPER,
            authority_provider=lambda: authority,
            authority_evidence_sink=(
                evidence_sink.append if evidence_sink is not None else None
            ),
            config_revision_provider=lambda: 7,
            account_context_provider=lambda: context,
        )

    def test_master_off_entry_evaluates_to_continue(self):
        bridge = self._bridge(
            build_authority(
                global_enabled=False,
                rules={"dailyLoss": True, "monthlyLoss": True},
            )
        )
        result = bridge.evaluate(
            metrics(daily_pnl=D("-15"), monthly_pnl=D("-50")),
            runtime_snapshot(),
            "evt-master-off",
        )
        assert result.status is LossRuntimeEvaluationStatus.SUCCEEDED
        context = result.build_context
        assert context.governance_projection is GovernanceProjection.CONTINUE
        assert (
            context.next_state.last_decision.recommended_action
            is RecommendedAction.CONTINUE
        )
        assert not context.next_state.last_decision.block_reasons

    def test_master_on_monthly_only_blocks_for_enabled_rule(self):
        authority = build_authority(
            global_enabled=True,
            rules={"dailyLoss": True, "monthlyLoss": True},
        )
        bridge = self._bridge(authority)
        result = bridge.evaluate(
            metrics(monthly_pnl=D("-50")),
            runtime_snapshot(),
            "evt-monthly-on",
        )
        context = result.build_context
        assert context.governance_projection is GovernanceProjection.BLOCK_EXECUTION
        assert (
            context.next_state.last_decision.recommended_action
            is RecommendedAction.BLOCK_EXECUTION
        )

    def test_master_on_individual_off_does_not_block(self):
        authority = build_authority(
            global_enabled=True,
            rules={"dailyLoss": True, "monthlyLoss": False},
        )
        bridge = self._bridge(authority)
        result = bridge.evaluate(
            metrics(monthly_pnl=D("-50")),
            runtime_snapshot(),
            "evt-monthly-off",
        )
        context = result.build_context
        assert context.governance_projection is GovernanceProjection.CONTINUE

    def test_runtime_evidence_is_recorded_and_sink_called(self):
        sink = []
        authority = build_authority(
            global_enabled=True, rules={"dailyLoss": True}
        )
        bridge = self._bridge(authority, evidence_sink=sink)
        result = bridge.evaluate(
            metrics(daily_pnl=D("-15")), runtime_snapshot(), "evt-evidence"
        )
        assert result.status is LossRuntimeEvaluationStatus.SUCCEEDED
        evidence = bridge.last_authority_evidence
        assert evidence is not None
        assert "dailyLoss" in evidence.evaluated_rules
        assert "dailyLoss" in evidence.blocked_rules
        assert evidence.event_id == "evt-evidence"
        assert sink and sink[0] is evidence

    def test_paper_and_live_share_the_same_mm_decision_contract(self):
        authority = build_authority(
            global_enabled=False,
            rules={"dailyLoss": True, "monthlyLoss": True},
        )
        paper = resolve_money_management_authority(
            authority, loss_config=CONFIG, runtime_mode="PAPER"
        )
        live = resolve_money_management_authority(
            authority, loss_config=CONFIG, runtime_mode="LIVE"
        )
        assert paper.effective_rules == live.effective_rules == ()
        assert paper.enabled_loss_periods() == live.enabled_loss_periods() == ()
        decision = evaluate_loss_decision(decision_input(monthly="-50"))
        paper_decision = apply_authority_to_loss_decision(decision, paper)
        live_decision = apply_authority_to_loss_decision(decision, live)
        assert paper_decision.risk_state is live_decision.risk_state
        assert paper_decision.reasons == live_decision.reasons
        assert paper_decision.risk_state is RiskState.NORMAL

    def test_prop_context_runtime_preserves_policy(self):
        authority = build_authority(
            global_enabled=True, rules={"monthlyLoss": True}
        )
        bridge = self._bridge(authority, context="PROP")
        result = bridge.evaluate(
            metrics(monthly_pnl=D("-50")),
            runtime_snapshot(),
            "evt-prop",
        )
        resolution = bridge.last_authority_resolution
        assert resolution.applies is False
        assert (
            result.build_context.governance_projection
            is GovernanceProjection.BLOCK_EXECUTION
        )


class ProvenanceIsolationTests(unittest.TestCase):
    def _reason_contract(self, at):
        return LossReasonContract(
            "money-management-loss-reason/v1",
            at,
            RiskState.NORMAL,
            RecommendedAction.CONTINUE,
            ReasonCode.NONE,
            (),
            (),
            (),
            (),
            (),
            (),
            False,
        )

    def test_status_only_promotes_effective_with_fresh_matching_evidence(self):
        store = _store2()
        boundary, app, *_ = _boundary_with_store(store)
        revision = boundary.get_configuration().to_dict()["revision"]
        boundary.update_configuration(
            {
                "enabled": True,
                "rules": {"dailyLoss": True},
                "expectedRevision": revision,
            }
        )
        authority = boundary._authority
        revision = boundary.configuration_revision
        at = boundary._configuration_updated_at + timedelta(seconds=1)
        decision = self._reason_contract(at)
        resolution = resolve_money_management_authority(
            authority,
            loss_config=boundary._configuration,
            config_revision=revision,
            runtime_mode="PAPER",
        )
        evidence = build_runtime_authority_evidence(
            resolution=resolution,
            evaluated_at=at,
            account_context="NORMAL",
            runtime_mode="PAPER",
            config_revision=revision,
            event_id="exec-1",
            reason_contract=decision,
        )
        set_runtime_authority_evidence(app, evidence)
        provenance = boundary._readonly_provenance(
            runtime_mode="PAPER",
            runtime_available=True,
            decision=decision,
            decision_fresh=True,
        )
        assert provenance["savedAuthorityState"] == "EXPLICIT_ON"
        assert provenance["effectiveGlobalEnabled"] is True
        assert provenance["effectiveRules"] == ["dailyLoss"]
        assert provenance["executionAuthority"] == "KNOWN"
        assert provenance["executionRevision"] == revision
        assert provenance["executionEventId"] == "exec-1"

    def test_stale_or_mismatched_evidence_is_rejected(self):
        store = _store2()
        boundary, app, *_ = _boundary_with_store(store)
        revision = boundary.get_configuration().to_dict()["revision"]
        boundary.update_configuration(
            {
                "enabled": True,
                "rules": {"dailyLoss": True},
                "expectedRevision": revision,
            }
        )
        authority = boundary._authority
        at = boundary._configuration_updated_at + timedelta(seconds=1)
        decision = self._reason_contract(at)
        resolution = resolve_money_management_authority(
            authority,
            loss_config=boundary._configuration,
            config_revision=boundary.configuration_revision + 99,
            runtime_mode="PAPER",
        )
        evidence = build_runtime_authority_evidence(
            resolution=resolution,
            evaluated_at=at,
            account_context="NORMAL",
            runtime_mode="PAPER",
            config_revision=boundary.configuration_revision + 99,
            event_id="exec-stale",
            reason_contract=decision,
        )
        set_runtime_authority_evidence(app, evidence)
        provenance = boundary._readonly_provenance(
            runtime_mode="PAPER",
            runtime_available=True,
            decision=decision,
            decision_fresh=True,
        )
        assert provenance["effectiveGlobalEnabled"] is None
        assert provenance["executionAuthority"] == "UNKNOWN"
        assert set(provenance["effectiveRuleStates"].values()) == {"UNKNOWN"}


class SizingAuthorityTests(unittest.TestCase):
    def _authority(self, **overrides):
        values = dict(
            symbol="XRPUSDTM",
            price=D("1"),
            equity=D("1000"),
            available=D("1000"),
            risk_percent=D("0.5"),
            sl_percent=D("1"),
            leverage=D("3"),
            fixed_notional=D("0"),
            position_cap=D("100"),
            symbol_capacity=D("100"),
            total_capacity=D("200"),
            multiplier=D("1"),
            minimum=D("1"),
            step=D("1"),
            maximum=D("1000"),
        )
        values.update(overrides)
        return OrderSizingAuthority(**values)

    def test_disabled_risk_rule_does_not_reject_while_exchange_safety_holds(self):
        enforcing = self._authority(risk_percent=D("0.05"))
        with self.assertRaises(SizingRejected):
            enforcing.validate(D("100"))
        relaxed = self._authority(
            risk_percent=D("0.05"),
            enforce_risk_budget=False,
            position_cap=D("1000"),
            symbol_capacity=D("1000"),
            total_capacity=D("1000"),
        )
        base, notional = relaxed.validate(D("100"))
        assert base == D("100")
        assert notional == D("100")

    def test_exchange_minimum_still_required_when_risk_rule_disabled(self):
        relaxed = self._authority(
            enforce_risk_budget=False,
            minimum=D("5"),
        )
        with self.assertRaises(SizingRejected):
            relaxed.validate(D("1"))


if __name__ == "__main__":
    import unittest

    unittest.main()
