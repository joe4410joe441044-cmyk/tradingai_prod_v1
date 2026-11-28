"""SAVED / EFFECTIVE / EXECUTED authority provenance for Money Management.

The three layers are deliberately kept apart:

* SAVED      - what the user persisted (configuration revision + authority).
* EFFECTIVE  - what the currently connected runtime would apply. It is only
               known while a runtime is actually connected; a stale snapshot
               is never relabelled as current.
* EXECUTED   - what the last authoritative runtime evaluation actually used.

Nothing in this module performs I/O, mutates trading state, or infers an
explicit ON/OFF from a legacy/unknown configuration.
"""

from datetime import timezone
from enum import Enum
from typing import Iterable, Mapping, Optional

from .authority import (
    ALL_RULE_KEYS,
    QUARANTINED_RULE_KEYS,
    RULE_DAILY_LOSS,
    RULE_MAXIMUM_DRAWDOWN,
    RULE_MONTHLY_LOSS,
    RULE_WEEKLY_LOSS,
    MoneyManagementAuthority,
)

PROVENANCE_SCHEMA_VERSION = "money-management-authority-provenance/v1"

UNKNOWN = "UNKNOWN"
KNOWN = "KNOWN"


def _iso(value):
    if value is None:
        return None
    if isinstance(value, str):
        return value
    try:
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return str(value)


class RuleRuntimeState(str, Enum):
    """How far a saved rule has progressed through the runtime."""

    CONFIGURED = "CONFIGURED"
    ENABLED = "ENABLED"
    EFFECTIVE = "EFFECTIVE"
    EVALUATED = "EVALUATED"
    BLOCKED = "BLOCKED"
    NOT_APPLIED = "NOT_APPLIED"
    UNKNOWN = "UNKNOWN"


class SmallAccountState(str, Enum):
    CONFIGURED = "CONFIGURED"
    ELIGIBLE = "ELIGIBLE"
    EFFECTIVE = "EFFECTIVE"
    NOT_ELIGIBLE = "NOT_ELIGIBLE"
    DISABLED = "DISABLED"
    UNKNOWN = "UNKNOWN"


_BLOCK_REASON_TO_RULE = {
    "DAILY_LOSS_BLOCK": RULE_DAILY_LOSS,
    "WEEKLY_LOSS_BLOCK": RULE_WEEKLY_LOSS,
    "MONTHLY_LOSS_BLOCK": RULE_MONTHLY_LOSS,
    "DRAWDOWN_BLOCK": RULE_MAXIMUM_DRAWDOWN,
}

_PERIOD_CODE_TO_RULE = {
    "DAILY": RULE_DAILY_LOSS,
    "WEEKLY": RULE_WEEKLY_LOSS,
    "MONTHLY": RULE_MONTHLY_LOSS,
    "DRAWDOWN": RULE_MAXIMUM_DRAWDOWN,
}


def saved_authority_state(authority: MoneyManagementAuthority) -> str:
    """Presentation-only label for the persisted authority."""

    if authority.is_explicitly_enabled:
        return "EXPLICIT_ON"
    if authority.is_explicitly_disabled:
        return "EXPLICIT_OFF"
    if authority.source.value == "CORRUPT":
        return "CORRUPT"
    if authority.needs_reconfirmation:
        return "UNKNOWN"
    return "UNSET"


def saved_rule_states(authority: MoneyManagementAuthority) -> dict:
    return {
        key: bool(authority.rule_saved_enabled(key)) for key in ALL_RULE_KEYS
    }


def rule_runtime_application_states(
    authority: MoneyManagementAuthority,
    *,
    runtime_available: bool,
    evaluated_rules: Iterable[str] = (),
    blocked_rules: Iterable[str] = (),
    ineffective_rules: Iterable[str] = (),
) -> dict:
    """Classify every rule for honest presentation.

    A quarantine rule is never reported as effective, a rule that is not
    explicitly enabled is never reported as applied, and a rule whose saved
    switch does not match what the runtime would actually consume is reported
    as ``NOT_APPLIED`` instead of ``EFFECTIVE``.
    """

    evaluated = set(evaluated_rules)
    blocked = set(blocked_rules)
    ineffective = set(ineffective_rules)
    states = {}
    for key in ALL_RULE_KEYS:
        saved = authority.rule_saved_enabled(key)
        if key in QUARANTINED_RULE_KEYS:
            states[key] = (
                RuleRuntimeState.NOT_APPLIED
                if saved
                else RuleRuntimeState.UNKNOWN
            )
            continue
        if authority.needs_reconfirmation:
            states[key] = RuleRuntimeState.UNKNOWN
            continue
        if not authority.is_explicitly_enabled:
            # Global OFF is an explicit user decision: configured rules exist
            # but must not act.
            states[key] = (
                RuleRuntimeState.NOT_APPLIED if saved else RuleRuntimeState.UNKNOWN
            )
            continue
        if not saved:
            states[key] = RuleRuntimeState.CONFIGURED
            continue
        if not runtime_available:
            # Saved and switched on, but there is no runtime to apply it.
            states[key] = RuleRuntimeState.ENABLED
            continue
        if key in ineffective:
            # The saved switch is not what the runtime actually consumes.
            states[key] = RuleRuntimeState.NOT_APPLIED
        elif key in blocked:
            states[key] = RuleRuntimeState.BLOCKED
        elif key in evaluated:
            states[key] = RuleRuntimeState.EVALUATED
        else:
            states[key] = RuleRuntimeState.EFFECTIVE
    return {key: states[key].value for key in ALL_RULE_KEYS}


def evaluated_and_blocked_rules(decision) -> tuple:
    """Derive loss-rule evaluation evidence from a LossReasonContract."""

    if decision is None:
        return (), ()
    evaluated = set()
    for metric in getattr(decision, "metrics", ()) or ():
        period = getattr(getattr(metric, "period", None), "value", None)
        rule = _PERIOD_CODE_TO_RULE.get(period)
        if rule is not None:
            evaluated.add(rule)
    blocked = set()
    for reason in getattr(decision, "block_reasons", ()) or ():
        value = getattr(reason, "value", reason)
        rule = _BLOCK_REASON_TO_RULE.get(value)
        if rule is not None:
            blocked.add(rule)
    return tuple(sorted(evaluated)), tuple(sorted(blocked))


def unused_field_classification(
    authority: MoneyManagementAuthority,
) -> dict:
    """Quarantined fields are never presented as ACTIVE."""

    return {
        key: (
            "CONFIGURED_NOT_EFFECTIVE"
            if authority.rule_saved_enabled(key)
            else "FUTURE_FEATURE"
        )
        for key in QUARANTINED_RULE_KEYS
    }


def build_authority_provenance(
    *,
    authority: MoneyManagementAuthority,
    saved_revision: Optional[int],
    saved_source: Optional[str],
    saved_updated_at=None,
    runtime_mode: Optional[str],
    runtime_available: bool,
    decision=None,
    decision_fresh: bool = False,
    evaluated_rules: Iterable[str] = (),
    blocked_rules: Iterable[str] = (),
    ineffective_rules: Iterable[str] = (),
) -> dict:
    """Build the three-layer SAVED / EFFECTIVE / EXECUTED contract."""

    saved_explicit = authority.explicit
    saved_state = saved_authority_state(authority)
    saved_global = authority.global_enabled if saved_explicit else None
    saved_rules = saved_rule_states(authority)

    if not runtime_available or not saved_explicit:
        runtime_authority = UNKNOWN
        effective_state = UNKNOWN
        effective_revision = None
        effective_global = None
        effective_rules = []
    else:
        runtime_authority = saved_state
        effective_state = (
            "ENABLED" if authority.global_enabled else "DISABLED"
        )
        effective_revision = saved_revision
        effective_global = authority.global_enabled
        effective_rules = list(authority.effective_rules())

    runtime_states = rule_runtime_application_states(
        authority,
        runtime_available=runtime_available,
        evaluated_rules=evaluated_rules,
        blocked_rules=blocked_rules,
        ineffective_rules=ineffective_rules,
    )

    if not runtime_available or not saved_explicit:
        effective_runtime_states = {
            key: RuleRuntimeState.UNKNOWN.value for key in ALL_RULE_KEYS
        }
    else:
        effective_runtime_states = runtime_states

    execution_authority = UNKNOWN
    execution_revision = None
    execution_decision = UNKNOWN
    execution_timestamp = None
    execution_reasons = []
    if runtime_available and saved_explicit and decision is not None:
        decision_at = getattr(decision, "evaluated_at", None)
        after_saved_change = bool(
            decision_at is not None
            and (
                saved_updated_at is None
                or decision_at >= saved_updated_at
            )
        )
        if after_saved_change:
            execution_authority = KNOWN
            execution_revision = saved_revision
            execution_decision = getattr(
                getattr(decision, "decision_state", None), "value", UNKNOWN
            )
            execution_timestamp = decision_at
            execution_reasons = [
                getattr(reason, "value", str(reason))
                for reason in getattr(decision, "block_reasons", ()) or ()
            ]

    return {
        "schemaVersion": PROVENANCE_SCHEMA_VERSION,
        "savedRevision": saved_revision,
        "savedGlobalEnabled": saved_global,
        "savedAuthorityState": saved_state,
        "savedExplicit": saved_explicit,
        "savedSource": saved_source,
        "savedUpdatedAt": _iso(saved_updated_at),
        "savedRuleStates": saved_rules,
        "runtimeMode": runtime_mode,
        "runtimeAvailable": bool(runtime_available),
        "runtimeAuthority": runtime_authority,
        "effectiveRevision": effective_revision,
        "effectiveGlobalEnabled": effective_global,
        "effectiveState": effective_state,
        "effectiveRules": effective_rules,
        "effectiveRuleStates": effective_runtime_states,
        "executionRevision": execution_revision,
        "executionAuthority": execution_authority,
        "executionDecision": execution_decision,
        "executionTimestamp": _iso(execution_timestamp),
        "executionReasons": execution_reasons,
        "ruleStates": runtime_states,
        "ineffectiveRules": sorted(set(ineffective_rules)),
        "unusedFieldClassification": unused_field_classification(authority),
    }


def classify_small_account(
    *,
    configured: bool,
    runtime_mode: Optional[str],
    runtime_available: bool,
    entry_authority: Optional[str] = None,
    loop_enabled: Optional[bool] = None,
    position_flat: Optional[bool] = None,
    pending_known: Optional[bool] = None,
    pending: Optional[bool] = None,
    margin_mode_known: Optional[bool] = None,
    margin_mode: Optional[str] = None,
    margin_mode_compatible: Optional[bool] = None,
    leverage_explicit: Optional[bool] = None,
    leverage=None,
    max_leverage=None,
    symbol: Optional[str] = None,
    allowed_symbol: Optional[str] = None,
    configured_symbol: Optional[str] = None,
    last_sizing: Optional[Mapping] = None,
) -> dict:
    """Report the honest runtime state of Small Account MM.

    ``EFFECTIVE`` requires evidence that the last sizing actually took the
    Small Account exception. Merely being configured or eligible is never
    reported as effective.
    """

    result = {
        "configured": bool(configured),
        "state": SmallAccountState.DISABLED.value,
        "eligible": False,
        "effective": False,
        "reason": None,
        "lastSizingPolicyMode": None,
        "lastSizingApplied": False,
        "lastSizingReason": None,
    }
    if not configured:
        return result
    if not runtime_available or runtime_mode is None:
        result.update(state=SmallAccountState.UNKNOWN.value, reason="RUNTIME_UNAVAILABLE")
        return result

    last_sizing = last_sizing if isinstance(last_sizing, Mapping) else None
    if last_sizing is not None:
        result["lastSizingPolicyMode"] = last_sizing.get("sizingPolicyMode")
        result["lastSizingApplied"] = (
            last_sizing.get("smallAccountExceptionApplied") is True
        )
        result["lastSizingReason"] = last_sizing.get("normalSizingResult")

    if runtime_mode != "LIVE":
        result.update(
            state=SmallAccountState.NOT_ELIGIBLE.value,
            reason="RUNTIME_MODE_NOT_LIVE",
        )
        return result

    context = {
        "entryAuthority": entry_authority,
        "loopEnabled": loop_enabled,
        "positionFlat": position_flat,
        "pendingKnown": pending_known,
        "pending": pending,
        "marginModeKnown": margin_mode_known,
        "actualMarginMode": margin_mode,
        "marginModeCompatible": margin_mode_compatible,
        "leverageExplicit": leverage_explicit,
        "symbol": symbol,
        "allowedSymbol": allowed_symbol,
        "configuredSymbol": configured_symbol,
    }
    missing = sorted(
        name for name, value in context.items() if value is None
    )
    if missing:
        # Missing runtime context is not a proven ineligibility, and it can
        # never be presented as eligible or effective.
        result.update(
            state=SmallAccountState.UNKNOWN.value,
            reason="SMALL_ACCOUNT_CONTEXT_UNKNOWN",
            missingContext=missing,
        )
        return result

    checks = (
        (entry_authority == "MANUAL", "SMALL_ACCOUNT_REQUIRES_MANUAL"),
        (loop_enabled is False, "SMALL_ACCOUNT_LOOP_BLOCKED"),
        (position_flat is True, "SMALL_ACCOUNT_REQUIRES_FLAT"),
        (pending_known is True and pending is False, "SMALL_ACCOUNT_PENDING_UNSAFE"),
        (
            margin_mode_known is True
            and margin_mode == "ISOLATED"
            and margin_mode_compatible is True,
            "SMALL_ACCOUNT_REQUIRES_ISOLATED",
        ),
        (leverage_explicit is True, "SMALL_ACCOUNT_LEVERAGE_UNKNOWN"),
        (
            symbol == allowed_symbol == configured_symbol,
            "SMALL_ACCOUNT_SYMBOL_MISMATCH",
        ),
    )
    for allowed, reason in checks:
        if not allowed:
            result.update(
                state=SmallAccountState.NOT_ELIGIBLE.value,
                reason=reason,
            )
            return result

    if leverage is None or max_leverage is None:
        result.update(
            state=SmallAccountState.UNKNOWN.value,
            reason="SMALL_ACCOUNT_LEVERAGE_UNKNOWN",
        )
        return result
    try:
        if float(leverage) > float(max_leverage):
            result.update(
                state=SmallAccountState.NOT_ELIGIBLE.value,
                reason="SMALL_ACCOUNT_LEVERAGE_EXCEEDED",
            )
            return result
    except (TypeError, ValueError):
        result.update(state=SmallAccountState.UNKNOWN.value, reason="SMALL_ACCOUNT_LEVERAGE_UNKNOWN")
        return result

    result.update(state=SmallAccountState.ELIGIBLE.value, eligible=True)
    if result["lastSizingApplied"]:
        result.update(state=SmallAccountState.EFFECTIVE.value, effective=True)
    return result


__all__ = [
    "PROVENANCE_SCHEMA_VERSION",
    "RuleRuntimeState",
    "SmallAccountState",
    "build_authority_provenance",
    "classify_small_account",
    "evaluated_and_blocked_rules",
    "rule_runtime_application_states",
    "saved_authority_state",
    "saved_rule_states",
    "unused_field_classification",
]
