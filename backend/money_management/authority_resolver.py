"""Canonical Money Management authority resolver for runtime consumption.

This module turns the persisted per-rule authority (:mod:`authority`) plus the
saved numeric thresholds into the deterministic set of rules the runtime is
allowed to consume for a given account context.

Design contract
---------------
* Only an *explicit* (``PERSISTED``) authority may change runtime behaviour.
  A legacy / unset / corrupt authority preserves the established runtime
  policy and is reported honestly as ``UNKNOWN`` - it is never guessed ON.
* ``globalEnabled`` false disables every optional MM rule. Non-MM safety
  conditions (negative equity, unresolved cash flow, missing drawdown data,
  exchange minimums, margin, authentication) are never disabled here.
* A rule acts only when it is saved ON, globally ON, and its threshold is
  present and strictly positive. A zero / missing threshold disables the rule
  instead of being replaced by a default.
* NORMAL and PROP account contexts are isolated. A PROP context never inherits
  NORMAL MM rules; without an explicit PROP authority it stays ``UNKNOWN``.

Nothing here performs I/O or mutates trading state.
"""

import hashlib
import json
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from decimal import Decimal
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

from .authority import (
    ALL_RULE_KEYS,
    MoneyManagementAuthority,
    MoneyManagementAuthoritySource,
    QUARANTINED_RULE_KEYS,
    RULE_COMPOUNDING,
    RULE_DAILY_LOSS,
    RULE_MAXIMUM_DRAWDOWN,
    RULE_MAXIMUM_LEVERAGE,
    RULE_MAXIMUM_POSITION_NOTIONAL,
    RULE_MONTHLY_LOSS,
    RULE_RISK_PER_TRADE,
    RULE_SINGLE_SYMBOL_EXPOSURE,
    RULE_SMALL_ACCOUNT,
    RULE_TOTAL_EXPOSURE,
    RULE_WEEKLY_LOSS,
)
from .enums import RiskState
from .loss_models import (
    ActionDecision,
    LossReason,
    MoneyManagementLossDecision,
    ThresholdState,
)


ACCOUNT_CONTEXT_NORMAL = "NORMAL"
ACCOUNT_CONTEXT_PROP = "PROP"

LOSS_RULE_PERIODS = {
    RULE_DAILY_LOSS: "daily",
    RULE_WEEKLY_LOSS: "weekly",
    RULE_MONTHLY_LOSS: "monthly",
    RULE_MAXIMUM_DRAWDOWN: "drawdown",
}

_LOSS_BLOCK_REASON_TO_RULE = {
    LossReason.DAILY_LOSS_BLOCK: RULE_DAILY_LOSS,
    LossReason.WEEKLY_LOSS_BLOCK: RULE_WEEKLY_LOSS,
    LossReason.MONTHLY_LOSS_BLOCK: RULE_MONTHLY_LOSS,
    LossReason.MAX_DRAWDOWN_BLOCK: RULE_MAXIMUM_DRAWDOWN,
}

_LOSS_WARNING_REASON_TO_RULE = {
    LossReason.DAILY_LOSS_WARNING: RULE_DAILY_LOSS,
    LossReason.WEEKLY_LOSS_WARNING: RULE_WEEKLY_LOSS,
    LossReason.MONTHLY_LOSS_WARNING: RULE_MONTHLY_LOSS,
}

_WARNING_REASONS = frozenset(
    {
        LossReason.DAILY_LOSS_WARNING,
        LossReason.WEEKLY_LOSS_WARNING,
        LossReason.MONTHLY_LOSS_WARNING,
        LossReason.MULTIPLE_WARNINGS,
    }
)

_INDETERMINATE_REASONS = frozenset(
    {
        LossReason.DRAWDOWN_PERCENT_UNKNOWN,
        LossReason.INPUT_UNKNOWN,
        LossReason.CONFIG_INVALID,
        LossReason.CURRENCY_MISMATCH,
        LossReason.PERIOD_DATA_MISMATCH,
        LossReason.PERIOD_DATA_MISSING,
        LossReason.BASE_EQUITY_INVALID,
        LossReason.CASH_FLOW_ADJUSTMENT_UNRESOLVED,
    }
)

_REASON_PRIORITY = (
    LossReason.NEGATIVE_EQUITY,
    LossReason.CASH_FLOW_ADJUSTMENT_UNRESOLVED,
    LossReason.DRAWDOWN_PERCENT_UNKNOWN,
    LossReason.INPUT_UNKNOWN,
    LossReason.CONFIG_INVALID,
    LossReason.CURRENCY_MISMATCH,
    LossReason.PERIOD_DATA_MISMATCH,
    LossReason.BASE_EQUITY_INVALID,
    LossReason.PERIOD_DATA_MISSING,
    LossReason.MAX_DRAWDOWN_BLOCK,
    LossReason.DAILY_LOSS_BLOCK,
    LossReason.WEEKLY_LOSS_BLOCK,
    LossReason.MONTHLY_LOSS_BLOCK,
    LossReason.MULTIPLE_WARNINGS,
    LossReason.DAILY_LOSS_WARNING,
    LossReason.WEEKLY_LOSS_WARNING,
    LossReason.MONTHLY_LOSS_WARNING,
    LossReason.NONE,
)


class AuthorityResolutionReason(str, Enum):
    APPLIED_EXPLICIT_ON = "APPLIED_EXPLICIT_ON"
    APPLIED_EXPLICIT_OFF = "APPLIED_EXPLICIT_OFF"
    AUTHORITY_UNKNOWN = "AUTHORITY_UNKNOWN"
    AUTHORITY_UNAVAILABLE = "AUTHORITY_UNAVAILABLE"
    ACCOUNT_CONTEXT_NOT_SUPPORTED = "ACCOUNT_CONTEXT_NOT_SUPPORTED"


def _decimal_or_none(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))
    except Exception:
        return None


def _threshold(value):
    """Return a positive threshold, else ``None`` (disabled / unconfigured)."""

    parsed = _decimal_or_none(value)
    if parsed is None or not parsed.is_finite() or parsed <= 0:
        return None
    return parsed


def _get(source, name):
    if source is None:
        return None
    if isinstance(source, Mapping):
        return source.get(name)
    return getattr(source, name, None)


def extract_rule_thresholds(*, loss_config=None, base_config=None):
    """Read the numeric threshold that backs each optional rule.

    Missing / zero / invalid thresholds resolve to ``None`` and disable the
    rule instead of silently substituting a default.
    """

    thresholds = {
        RULE_DAILY_LOSS: _threshold(
            _get(loss_config, "daily_block_pct")
            if loss_config is not None
            else _get(base_config, "daily_loss_block_pct")
        ),
        RULE_WEEKLY_LOSS: _threshold(
            _get(loss_config, "weekly_block_pct")
            if loss_config is not None
            else _get(base_config, "weekly_loss_block_pct")
        ),
        RULE_MONTHLY_LOSS: _threshold(
            _get(loss_config, "monthly_block_pct")
            if loss_config is not None
            else _get(base_config, "monthly_loss_block_pct")
        ),
        RULE_MAXIMUM_DRAWDOWN: _threshold(
            _get(loss_config, "maximum_drawdown_pct")
            if loss_config is not None
            else _get(base_config, "maximum_drawdown_pct")
        ),
        RULE_RISK_PER_TRADE: _threshold(_get(base_config, "risk_per_trade_pct")),
        RULE_TOTAL_EXPOSURE: _threshold(_get(base_config, "total_exposure_pct")),
        RULE_SINGLE_SYMBOL_EXPOSURE: _threshold(
            _get(base_config, "single_symbol_exposure_pct")
        ),
        RULE_MAXIMUM_POSITION_NOTIONAL: _threshold(
            _get(base_config, "maximum_position_notional")
        ),
        RULE_MAXIMUM_LEVERAGE: _threshold(_get(base_config, "maximum_leverage")),
        RULE_COMPOUNDING: None,
        RULE_SMALL_ACCOUNT: None,
    }
    return thresholds


def _authority_revision(authority):
    if authority is None:
        return None
    try:
        payload = json.dumps(
            authority.to_dict(), sort_keys=True, separators=(",", ":")
        )
    except Exception:
        return None
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"mmauth:{digest[:16]}"


@dataclass(frozen=True)
class ResolvedMoneyManagementAuthority:
    """Deterministic runtime view of the saved authority for one context."""

    applies: bool
    reason: AuthorityResolutionReason
    account_context: str
    source: str
    global_enabled: Optional[bool]
    authority_revision: Optional[str]
    config_revision: Optional[int]
    runtime_mode: Optional[str]
    effective_rules: Tuple[str, ...]
    disabled_rules: Tuple[str, ...]
    unknown_rules: Tuple[str, ...]
    ineffective_rules: Tuple[str, ...]
    rule_effective: Mapping = field(default_factory=dict)
    thresholds: Mapping = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(
            self, "reason", AuthorityResolutionReason(self.reason)
        )
        object.__setattr__(
            self, "effective_rules", tuple(self.effective_rules)
        )
        object.__setattr__(
            self, "disabled_rules", tuple(self.disabled_rules)
        )
        object.__setattr__(self, "unknown_rules", tuple(self.unknown_rules))
        object.__setattr__(
            self, "ineffective_rules", tuple(self.ineffective_rules)
        )
        object.__setattr__(self, "rule_effective", MappingProxyType(dict(self.rule_effective)))
        object.__setattr__(self, "thresholds", MappingProxyType(dict(self.thresholds)))

    def rule_effective_in_runtime(self, key):
        return bool(self.rule_effective.get(key, False))

    def enabled_loss_periods(self):
        if not self.applies:
            return ()
        return tuple(
            period
            for rule, period in LOSS_RULE_PERIODS.items()
            if self.rule_effective.get(rule, False)
        )

    def loss_rule_enabled(self, key):
        return self.applies and self.rule_effective.get(key, False)

    def sizing_rule_enabled(self, key):
        return self.applies and self.rule_effective.get(key, False)

    def to_dict(self):
        return {
            "applies": self.applies,
            "reason": self.reason.value,
            "accountContext": self.account_context,
            "source": self.source,
            "globalEnabled": self.global_enabled,
            "authorityRevision": self.authority_revision,
            "configRevision": self.config_revision,
            "runtimeMode": self.runtime_mode,
            "effectiveRules": list(self.effective_rules),
            "disabledRules": list(self.disabled_rules),
            "unknownRules": list(self.unknown_rules),
            "ineffectiveRules": list(self.ineffective_rules),
            "ruleEffective": {
                key: bool(value) for key, value in self.rule_effective.items()
            },
            "thresholds": {
                key: (format(value, "f") if value is not None else None)
                for key, value in self.thresholds.items()
            },
        }


def _empty_resolution(*, reason, account_context, runtime_mode, config_revision,
                      authority=None, loss_config=None, base_config=None, applies=False):
    thresholds = extract_rule_thresholds(
        loss_config=loss_config, base_config=base_config
    )
    return ResolvedMoneyManagementAuthority(
        applies=applies,
        reason=reason,
        account_context=account_context,
        source=(
            authority.source.value if authority is not None else "UNAVAILABLE"
        ),
        global_enabled=(
            authority.global_enabled if authority is not None else None
        ),
        authority_revision=_authority_revision(authority),
        config_revision=config_revision,
        runtime_mode=runtime_mode,
        effective_rules=(),
        disabled_rules=tuple(ALL_RULE_KEYS),
        unknown_rules=tuple(ALL_RULE_KEYS),
        ineffective_rules=(),
        rule_effective={},
        thresholds=thresholds,
    )


def resolve_money_management_authority(
    authority,
    *,
    loss_config=None,
    base_config=None,
    config_revision=None,
    runtime_mode=None,
    account_context=ACCOUNT_CONTEXT_NORMAL,
):
    """Resolve the runtime-effective authority for one account context."""

    context = (
        account_context.strip().upper()
        if isinstance(account_context, str) and account_context.strip()
        else ACCOUNT_CONTEXT_NORMAL
    )
    if authority is None or not isinstance(
        authority, MoneyManagementAuthority
    ):
        return _empty_resolution(
            reason=AuthorityResolutionReason.AUTHORITY_UNAVAILABLE,
            account_context=context,
            runtime_mode=runtime_mode,
            config_revision=config_revision,
            loss_config=loss_config,
            base_config=base_config,
        )
    # NORMAL settings must never be applied to a PROP account. There is no
    # persisted PROP authority yet, so a PROP context is explicitly UNKNOWN.
    if context != ACCOUNT_CONTEXT_NORMAL:
        return _empty_resolution(
            reason=AuthorityResolutionReason.ACCOUNT_CONTEXT_NOT_SUPPORTED,
            account_context=context,
            runtime_mode=runtime_mode,
            config_revision=config_revision,
            authority=authority,
            loss_config=loss_config,
            base_config=base_config,
        )
    if authority.source is not MoneyManagementAuthoritySource.PERSISTED:
        # Legacy / unset / corrupt: preserve the established runtime policy.
        return _empty_resolution(
            reason=AuthorityResolutionReason.AUTHORITY_UNKNOWN,
            account_context=context,
            runtime_mode=runtime_mode,
            config_revision=config_revision,
            authority=authority,
            loss_config=loss_config,
            base_config=base_config,
        )

    thresholds = extract_rule_thresholds(
        loss_config=loss_config, base_config=base_config
    )
    rule_effective = {}
    ineffective = []
    disabled = []
    if not authority.global_enabled:
        for key in ALL_RULE_KEYS:
            rule_effective[key] = False
            disabled.append(key)
        effective = ()
        reason = AuthorityResolutionReason.APPLIED_EXPLICIT_OFF
    else:
        effective = []
        for key in ALL_RULE_KEYS:
            saved = authority.rule_saved_enabled(key)
            if key in QUARANTINED_RULE_KEYS:
                rule_effective[key] = False
                disabled.append(key)
                if saved:
                    ineffective.append(key)
                continue
            if not saved:
                rule_effective[key] = False
                disabled.append(key)
                continue
            if key in (RULE_COMPOUNDING, RULE_SMALL_ACCOUNT):
                # Boolean flags are configured by their own saved switch.
                rule_effective[key] = True
                effective.append(key)
                continue
            if thresholds.get(key) is None:
                # Missing / zero / invalid threshold disables the rule.
                rule_effective[key] = False
                disabled.append(key)
                ineffective.append(key)
                continue
            rule_effective[key] = True
            effective.append(key)
        reason = AuthorityResolutionReason.APPLIED_EXPLICIT_ON

    unknown = tuple(
        key for key in ALL_RULE_KEYS if key not in rule_effective
    )
    return ResolvedMoneyManagementAuthority(
        applies=True,
        reason=reason,
        account_context=context,
        source=authority.source.value,
        global_enabled=authority.global_enabled,
        authority_revision=_authority_revision(authority),
        config_revision=config_revision,
        runtime_mode=runtime_mode,
        effective_rules=tuple(effective),
        disabled_rules=tuple(disabled),
        unknown_rules=unknown,
        ineffective_rules=tuple(ineffective),
        rule_effective=rule_effective,
        thresholds=thresholds,
    )


def _neutral_period_evaluation(evaluation):
    return replace(
        evaluation,
        threshold_state=ThresholdState.BELOW_WARNING,
        decision=ActionDecision.ALLOW,
        reason=LossReason.NONE,
    )


def apply_authority_to_loss_decision(decision, resolution):
    """Remove optional MM block/warn reasons that the user disabled.

    Non-MM safety reasons (negative equity, unresolved cash flow, missing
    drawdown data, incomplete input, ...) are always preserved. When the
    resolution does not apply (legacy / unknown authority) the decision is
    returned unchanged so the established runtime policy is never altered.
    """

    if not isinstance(decision, MoneyManagementLossDecision):
        raise TypeError("typed loss decision required")
    if not isinstance(resolution, ResolvedMoneyManagementAuthority):
        raise TypeError("resolved authority required")
    if not resolution.applies:
        return decision

    enabled_periods = set(resolution.enabled_loss_periods())
    daily = decision.daily_evaluation
    weekly = decision.weekly_evaluation
    monthly = decision.monthly_evaluation
    evaluations = {
        "daily": daily,
        "weekly": weekly,
        "monthly": monthly,
    }
    period_rule = {
        "daily": RULE_DAILY_LOSS,
        "weekly": RULE_WEEKLY_LOSS,
        "monthly": RULE_MONTHLY_LOSS,
    }
    neutral = {}
    for period, evaluation in evaluations.items():
        enabled = resolution.loss_rule_enabled(period_rule[period])
        neutral[period] = evaluation if enabled else _neutral_period_evaluation(
            evaluation
        )

    reasons = []
    for reason in decision.reasons:
        rule = _LOSS_BLOCK_REASON_TO_RULE.get(reason)
        if rule is not None:
            if resolution.loss_rule_enabled(rule):
                reasons.append(reason)
            continue
        if reason in _LOSS_WARNING_REASON_TO_RULE or reason is LossReason.MULTIPLE_WARNINGS:
            # Recomputed from the surviving per-period evaluations below.
            continue
        reasons.append(reason)

    warnings = []
    for period in ("daily", "weekly", "monthly"):
        if (
            resolution.loss_rule_enabled(period_rule[period])
            and neutral[period].threshold_state is ThresholdState.WARNING
        ):
            warnings.append(neutral[period].reason)
    if len(warnings) >= 2:
        reasons.append(LossReason.MULTIPLE_WARNINGS)
    elif len(warnings) == 1:
        reasons.extend(warnings)

    unique = tuple(dict.fromkeys(reason for reason in reasons))
    if not unique:
        unique = (LossReason.NONE,)
    if LossReason.NONE in unique and len(unique) > 1:
        unique = tuple(reason for reason in unique if reason is not LossReason.NONE)

    primary = next(
        (reason for reason in _REASON_PRIORITY if reason in unique),
        unique[0],
    )
    non_warning = any(
        reason not in _WARNING_REASONS and reason is not LossReason.NONE
        for reason in unique
    )
    if non_warning:
        risk_state = RiskState.LOCKED
        action = ActionDecision.BLOCK
    elif LossReason.MULTIPLE_WARNINGS in unique:
        risk_state = RiskState.DEFENSIVE
        action = ActionDecision.WARN
    elif warnings:
        risk_state = RiskState.CAUTION
        action = ActionDecision.WARN
    else:
        risk_state = RiskState.NORMAL
        action = ActionDecision.ALLOW
    fail_closed = any(
        reason in _INDETERMINATE_REASONS for reason in unique
    )

    explanation = decision.explanation
    suffix = (
        f" | mm-authority:{resolution.reason.value}"
        f" effective={','.join(resolution.effective_rules) or 'NONE'}"
    )
    if not explanation.endswith(suffix):
        explanation = explanation + suffix

    return replace(
        decision,
        risk_state=risk_state,
        action=action,
        primary_reason=primary,
        reasons=unique,
        daily_evaluation=neutral["daily"],
        weekly_evaluation=neutral["weekly"],
        monthly_evaluation=neutral["monthly"],
        fail_closed=bool(fail_closed),
        explanation=explanation,
    )


RUNTIME_AUTHORITY_EVIDENCE_ATTRIBUTE = (
    "money_management_runtime_authority_evidence"
)


@dataclass(frozen=True)
class RuntimeAuthorityEvidence:
    """What the runtime actually evaluated during one execution observation."""

    resolution: ResolvedMoneyManagementAuthority
    evaluated_at: datetime
    account_context: str
    runtime_mode: Optional[str]
    config_revision: Optional[int]
    event_id: Optional[str]
    evaluated_rules: Tuple[str, ...]
    blocked_rules: Tuple[str, ...]
    ineffective_rules: Tuple[str, ...]

    def to_dict(self):
        return {
            "schemaVersion": "money-management-runtime-authority-evidence/v1",
            "evaluatedAt": self.evaluated_at.astimezone(
                timezone.utc
            ).isoformat().replace("+00:00", "Z"),
            "accountContext": self.account_context,
            "runtimeMode": self.runtime_mode,
            "configRevision": self.config_revision,
            "executionEventId": self.event_id,
            "evaluatedRules": list(self.evaluated_rules),
            "blockedRules": list(self.blocked_rules),
            "ineffectiveRules": list(self.ineffective_rules),
            "resolution": self.resolution.to_dict(),
        }


def set_runtime_authority_evidence(app, evidence):
    state = getattr(app, "state", None)
    if state is None:
        return False
    setattr(
        state,
        RUNTIME_AUTHORITY_EVIDENCE_ATTRIBUTE,
        evidence if isinstance(evidence, RuntimeAuthorityEvidence) else None,
    )
    return True


def get_runtime_authority_evidence(app):
    state = getattr(app, "state", None)
    value = getattr(state, RUNTIME_AUTHORITY_EVIDENCE_ATTRIBUTE, None)
    return value if isinstance(value, RuntimeAuthorityEvidence) else None


def build_runtime_authority_evidence(
    *,
    resolution,
    evaluated_at,
    account_context,
    runtime_mode,
    config_revision,
    event_id,
    reason_contract=None,
):
    evaluated = tuple(resolution.enabled_loss_periods())
    rule_periods = {
        period: rule for rule, period in LOSS_RULE_PERIODS.items()
    }
    evaluated_rules = tuple(
        rule_periods[period] for period in evaluated if period in rule_periods
    )
    blocked_rules = []
    if reason_contract is not None:
        for reason in getattr(reason_contract, "block_reasons", ()) or ():
            value = getattr(reason, "value", reason)
            rule = {
                "DAILY_LOSS_BLOCK": RULE_DAILY_LOSS,
                "WEEKLY_LOSS_BLOCK": RULE_WEEKLY_LOSS,
                "MONTHLY_LOSS_BLOCK": RULE_MONTHLY_LOSS,
                "DRAWDOWN_BLOCK": RULE_MAXIMUM_DRAWDOWN,
            }.get(str(value))
            if rule is not None and rule in evaluated_rules:
                blocked_rules.append(rule)
    return RuntimeAuthorityEvidence(
        resolution=resolution,
        evaluated_at=evaluated_at,
        account_context=account_context,
        runtime_mode=runtime_mode,
        config_revision=config_revision,
        event_id=event_id,
        evaluated_rules=tuple(dict.fromkeys(evaluated_rules)),
        blocked_rules=tuple(dict.fromkeys(blocked_rules)),
        ineffective_rules=tuple(resolution.ineffective_rules),
    )
