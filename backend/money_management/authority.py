"""User-owned Money Management authority.

This module is the single source of truth for *whether* a Money Management
rule is allowed to act. It is deliberately separate from the numeric rule
thresholds in :mod:`backend.money_management.models`:

* persistence stores the user's explicit global and per-rule ON/OFF choice,
* runtime evaluation consumes only rules that are both globally and
  individually enabled,
* monitoring presents saved configuration, runtime effective state and
  historical decisions as distinct provenance values.

Nothing here mutates trading state or performs I/O.
"""

from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Mapping, Optional, Tuple

AUTHORITY_SCHEMA_VERSION = "money-management-authority/v1"

RULE_DAILY_LOSS = "dailyLoss"
RULE_WEEKLY_LOSS = "weeklyLoss"
RULE_MONTHLY_LOSS = "monthlyLoss"
RULE_MAXIMUM_DRAWDOWN = "maximumDrawdown"
RULE_RISK_PER_TRADE = "riskPerTrade"
RULE_TOTAL_EXPOSURE = "totalExposure"
RULE_SINGLE_SYMBOL_EXPOSURE = "singleSymbolExposure"
RULE_MAXIMUM_POSITION_NOTIONAL = "maximumPositionNotional"
RULE_MAXIMUM_LEVERAGE = "maximumLeverage"
RULE_COMPOUNDING = "compounding"
RULE_SMALL_ACCOUNT = "smallAccount"
# Persisted but with no runtime consumer today. They may be saved, but must
# never be presented as effective protection.
RULE_PROFIT_LOCK = "profitLock"
RULE_COOLDOWNS = "cooldowns"
RULE_RECOVERY_MULTIPLIERS = "recoveryMultipliers"
RULE_MULTI_BOT = "multiBot"

LOSS_RULE_KEYS = (
    RULE_DAILY_LOSS,
    RULE_WEEKLY_LOSS,
    RULE_MONTHLY_LOSS,
    RULE_MAXIMUM_DRAWDOWN,
)
SIZING_RULE_KEYS = (
    RULE_RISK_PER_TRADE,
    RULE_TOTAL_EXPOSURE,
    RULE_SINGLE_SYMBOL_EXPOSURE,
    RULE_MAXIMUM_POSITION_NOTIONAL,
    RULE_MAXIMUM_LEVERAGE,
)
EFFECTIVE_RULE_KEYS = (
    *LOSS_RULE_KEYS,
    *SIZING_RULE_KEYS,
    RULE_COMPOUNDING,
    RULE_SMALL_ACCOUNT,
)
QUARANTINED_RULE_KEYS = (
    RULE_PROFIT_LOCK,
    RULE_COOLDOWNS,
    RULE_RECOVERY_MULTIPLIERS,
    RULE_MULTI_BOT,
)
ALL_RULE_KEYS = (*EFFECTIVE_RULE_KEYS, *QUARANTINED_RULE_KEYS)

_LOSS_RULE_TO_PERIOD = {
    RULE_DAILY_LOSS: "daily",
    RULE_WEEKLY_LOSS: "weekly",
    RULE_MONTHLY_LOSS: "monthly",
    RULE_MAXIMUM_DRAWDOWN: "drawdown",
}


class MoneyManagementAuthoritySource(str, Enum):
    """Where the current authority came from.

    Only ``PERSISTED`` is a user-declared choice. ``LEGACY_UNKNOWN`` means an
    older configuration existed but never recorded ON/OFF; it must not be
    treated as either an explicit ON or an explicit OFF.
    """

    PERSISTED = "PERSISTED"
    LEGACY_UNKNOWN = "LEGACY_UNKNOWN"
    UNSET = "UNSET"
    CORRUPT = "CORRUPT"
    RUNTIME_ONLY = "RUNTIME_ONLY"


class MoneyManagementRuleEvaluationState(str, Enum):
    ENABLED = "ENABLED"
    DISABLED = "DISABLED"
    INVALID_CONFIGURATION = "INVALID_CONFIGURATION"
    CONFIGURED_NOT_EFFECTIVE = "CONFIGURED_NOT_EFFECTIVE"
    LEGACY_UNKNOWN = "LEGACY_UNKNOWN"
    UNKNOWN = "UNKNOWN"


def _strict_bool(name, value):
    if type(value) is not bool:
        raise TypeError(f"{name} must be a strict boolean")
    return value


@dataclass(frozen=True)
class MoneyManagementAuthority:
    """Immutable user authority over Money Management rules."""

    global_enabled: bool
    rules: Mapping = field(default_factory=dict)
    source: MoneyManagementAuthoritySource = (
        MoneyManagementAuthoritySource.UNSET
    )
    schema_version: str = AUTHORITY_SCHEMA_VERSION

    def __post_init__(self):
        object.__setattr__(
            self, "global_enabled", _strict_bool("global_enabled", self.global_enabled)
        )
        object.__setattr__(
            self,
            "source",
            MoneyManagementAuthoritySource(self.source),
        )
        if self.schema_version != AUTHORITY_SCHEMA_VERSION:
            raise ValueError("unsupported authority schema")
        normalized = {}
        for key in ALL_RULE_KEYS:
            normalized[key] = _strict_bool(
                f"rules.{key}", bool(self.rules.get(key, False))
            )
        for key, value in self.rules.items():
            if key not in normalized:
                raise ValueError(f"unknown authority rule: {key}")
            normalized[key] = _strict_bool(f"rules.{key}", value)
        object.__setattr__(self, "rules", MappingProxyType(normalized))

    @property
    def explicit(self):
        """True only when the user has recorded an explicit choice."""

        return self.source is MoneyManagementAuthoritySource.PERSISTED

    @property
    def is_explicitly_disabled(self):
        return self.explicit and self.global_enabled is False

    @property
    def is_explicitly_enabled(self):
        return self.explicit and self.global_enabled is True

    @property
    def needs_reconfirmation(self):
        return self.source in (
            MoneyManagementAuthoritySource.LEGACY_UNKNOWN,
            MoneyManagementAuthoritySource.UNSET,
            MoneyManagementAuthoritySource.CORRUPT,
        )

    def rule_saved_enabled(self, key):
        return bool(self.rules.get(key, False))

    def rule_enabled(self, key):
        """A rule only acts when global AND individual switches are on."""

        if not self.is_explicitly_enabled:
            return False
        return bool(self.rules.get(key, False))

    def enabled_loss_periods(self):
        """Loss-period keys consumed by the loss decision.

        Returns ``None`` when the caller should not narrow the decision (for
        backward compatibility), otherwise the enabled period names.
        """

        if not self.is_explicitly_enabled:
            return ()
        periods = [
            period
            for key, period in _LOSS_RULE_TO_PERIOD.items()
            if self.rule_enabled(key)
        ]
        return tuple(periods)

    def effective_rules(self):
        return tuple(key for key in EFFECTIVE_RULE_KEYS if self.rule_enabled(key))

    def quarantined_rules(self):
        return QUARANTINED_RULE_KEYS

    def to_dict(self):
        return {
            "schemaVersion": self.schema_version,
            "globalEnabled": self.global_enabled,
            "explicit": self.explicit,
            "source": self.source.value,
            "needsReconfirmation": self.needs_reconfirmation,
            "rules": {
                key: bool(self.rules.get(key, False)) for key in ALL_RULE_KEYS
            },
            "effectiveRules": list(self.effective_rules()),
            "quarantinedRules": list(self.quarantined_rules()),
        }


def build_default_authority():
    """No configuration exists yet: nothing is implicitly enabled."""

    return MoneyManagementAuthority(
        global_enabled=False,
        rules={},
        source=MoneyManagementAuthoritySource.UNSET,
    )


def build_legacy_authority(global_enabled=False):
    """An older configuration exists but never recorded explicit switches."""

    return MoneyManagementAuthority(
        global_enabled=global_enabled,
        rules={},
        source=MoneyManagementAuthoritySource.LEGACY_UNKNOWN,
    )


def build_runtime_only_authority(*, global_enabled, rules=None):
    """An in-memory (non-persisted) authority for legacy call sites."""

    return MoneyManagementAuthority(
        global_enabled=global_enabled,
        rules=rules or {},
        source=MoneyManagementAuthoritySource.RUNTIME_ONLY,
    )


def parse_authority(payload):
    if not isinstance(payload, Mapping):
        raise TypeError("authority must be an object")
    if payload.get("schemaVersion") != AUTHORITY_SCHEMA_VERSION:
        raise ValueError("unsupported authority schema version")
    global_enabled = _strict_bool("globalEnabled", payload.get("globalEnabled"))
    raw_rules = payload.get("rules")
    if not isinstance(raw_rules, Mapping):
        raise TypeError("authority rules must be an object")
    unknown = set(raw_rules) - set(ALL_RULE_KEYS)
    if unknown:
        raise ValueError("authority rules contain unknown keys")
    raw_source = payload.get("source", MoneyManagementAuthoritySource.PERSISTED.value)
    try:
        source = MoneyManagementAuthoritySource(raw_source)
    except ValueError as exc:
        raise ValueError("unsupported authority source") from exc
    if source is MoneyManagementAuthoritySource.RUNTIME_ONLY:
        raise ValueError("runtime-only authority cannot be persisted")
    return MoneyManagementAuthority(
        global_enabled=global_enabled,
        rules={
            key: _strict_bool(f"rules.{key}", value)
            for key, value in raw_rules.items()
        },
        source=source,
    )


def build_authority(*, global_enabled, rules, source=MoneyManagementAuthoritySource.PERSISTED):
    if type(global_enabled) is not bool:
        raise TypeError("global_enabled must be boolean")
    if not isinstance(rules, Mapping):
        raise TypeError("rules must be an object")
    return MoneyManagementAuthority(
        global_enabled=global_enabled,
        rules=rules,
        source=source,
    )


def rule_evaluation_states(authority, base_config=None):
    """Classify every rule for honest UI/monitoring presentation.

    ``base_config`` is optional and only used to distinguish a configured but
    invalid threshold. The authority itself never infers thresholds.
    """

    states = {}
    legacy = authority.needs_reconfirmation
    for key in ALL_RULE_KEYS:
        saved = authority.rule_saved_enabled(key)
        if key in QUARANTINED_RULE_KEYS:
            states[key] = (
                MoneyManagementRuleEvaluationState.CONFIGURED_NOT_EFFECTIVE
                if saved
                else MoneyManagementRuleEvaluationState.DISABLED
            )
            continue
        if legacy:
            states[key] = MoneyManagementRuleEvaluationState.LEGACY_UNKNOWN
            continue
        if not authority.is_explicitly_enabled:
            states[key] = MoneyManagementRuleEvaluationState.DISABLED
            continue
        if saved:
            states[key] = MoneyManagementRuleEvaluationState.ENABLED
        else:
            states[key] = MoneyManagementRuleEvaluationState.DISABLED
    return {
        key: states[key].value
        for key in ALL_RULE_KEYS
    }


class MoneyManagementAuthorityProvider:
    """Thread-safe holder for the app-scoped authority snapshot."""

    __slots__ = ("_authority", "_lock")

    def __init__(self, authority=None):
        from threading import RLock

        if authority is None:
            authority = build_default_authority()
        if not isinstance(authority, MoneyManagementAuthority):
            raise TypeError("authority required")
        self._authority = authority
        self._lock = RLock()

    def snapshot(self):
        with self._lock:
            return self._authority

    def replace(self, authority):
        if not isinstance(authority, MoneyManagementAuthority):
            raise TypeError("authority required")
        with self._lock:
            previous = self._authority
            self._authority = authority
            return previous


AUTHORITY_STATE_ATTRIBUTE = "money_management_authority"


def get_authority(app):
    provider = getattr(
        getattr(app, "state", None),
        AUTHORITY_STATE_ATTRIBUTE,
        None,
    )
    if isinstance(provider, MoneyManagementAuthorityProvider):
        return provider.snapshot()
    return None


def set_authority(app, authority):
    provider = getattr(
        getattr(app, "state", None),
        AUTHORITY_STATE_ATTRIBUTE,
        None,
    )
    if not isinstance(provider, MoneyManagementAuthorityProvider):
        provider = MoneyManagementAuthorityProvider(authority)
        setattr(
            getattr(app, "state"),
            AUTHORITY_STATE_ATTRIBUTE,
            provider,
        )
        return provider
    provider.replace(authority)
    return provider
