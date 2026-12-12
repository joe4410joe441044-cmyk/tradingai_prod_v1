"""INTERNAL PROP PAPER PROFILE (configuration authority for the in-process simulator).

This module is deliberately separate from :mod:`backend.prop_trading.configuration`.
That module models an *external* provider contract with a verification status.
This module models the operator's internal PAPER simulation profile:

* the simulation capital that must already exist in the internal PAPER account,
* the optional daily / maximum / per-trade loss limits,
* the explicitly supported calculation methods,
* the daily reset time and timezone,
* the stop / restart conditions,
* and the profile lifecycle DRAFT -> VALIDATED -> CONFIRMED -> ACTIVE.

Nothing here creates a broker account, contacts a provider, or places an order.
A profile is *not* runtime effective until :class:`PaperProfileRuntime` binds it
to the already-running internal PAPER engine on an explicit operator request.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Mapping, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

PROFILE_SCHEMA_VERSION = "tradingai-internal-prop-paper-profile/v1"
PROFILE_ID = "internal-paper"

#: The engine only implements these two daily-loss bases. Anything else is
#: reported as unsupported instead of being silently calculated differently.
DAILY_METHODS: Dict[str, Dict[str, str]] = {
    "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT": {
        "label": "EQUITY_BASED",
        "description": "(day-open equity - current equity) / simulation capital",
    },
    "START_OF_DAY_BALANCE_MINUS_INITIAL_BALANCE_PERCENT": {
        "label": "BALANCE_BASED",
        "description": "(day-open balance - current balance) / simulation capital",
    },
}

#: The engine only implements a static and a trailing maximum-loss basis.
MAXIMUM_METHODS: Dict[str, Dict[str, str]] = {
    "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT": {
        "label": "STATIC",
        "description": "(simulation capital - current equity) / simulation capital",
        "measurementBasis": "EQUITY",
    },
    "PEAK_EQUITY_MINUS_INITIAL_BALANCE_PERCENT": {
        "label": "TRAILING",
        "description": "(peak equity - current equity) / simulation capital",
        "measurementBasis": "PEAK_EQUITY",
    },
}

#: Labels the UI may offer but which this runtime does not implement. Selecting
#: one is rejected instead of being mapped onto a different calculation.
UNSUPPORTED_DAILY_METHODS = ("HIGH_WATER_MARK", "ROLLING_24H", "BALANCE_SNAPSHOT_ROLLING")
UNSUPPORTED_MAXIMUM_METHODS = ("UNREALIZED_INCLUDED_ONLY", "INTRADAY_TRAILING")

STOP_RESTART_CONDITIONS = {
    "OPERATOR_RESTART": "MAXIMUM / PER-TRADE stop requires revalidation and an operator restart.",
    "DAILY_RESET_OR_OPERATOR_RESTART": "DAILY stop releases at the next reset; MAXIMUM / PER-TRADE stop requires an operator restart.",
}

STATUS_DRAFT = "DRAFT"
STATUS_VALIDATED = "VALIDATED"
STATUS_CONFIRMED = "CONFIRMED"
STATUS_ACTIVE = "ACTIVE"

BINDING_UNBOUND = "UNBOUND"
BINDING_BOUND = "BOUND"
BINDING_DETACHED = "DETACHED"
BINDING_UNAVAILABLE = "UNAVAILABLE"

STATUS_VALUES = (STATUS_DRAFT, STATUS_VALIDATED, STATUS_CONFIRMED, STATUS_ACTIVE)
BINDING_VALUES = (BINDING_UNBOUND, BINDING_BOUND, BINDING_DETACHED, BINDING_UNAVAILABLE)

MAX_CAPITAL = Decimal("1000000000")
MIN_CAPITAL = Decimal("0.01")
MAX_PERCENT = Decimal("100")
Q_ZERO = Decimal("0")


class PaperProfileError(ValueError):
    """Invalid profile input or an illegal lifecycle transition."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "fields": ({self.field: self.message} if self.field else {}),
        }


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def _format_timestamp(value: Optional[datetime]) -> Optional[str]:
    if value is None:
        return None
    return _utc(value).isoformat().replace("+00:00", "Z")


def _parse_timestamp(value: Any) -> Optional[datetime]:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp is invalid")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamp is invalid") from exc
    return _utc(parsed)


def _decimal_text(value: Decimal) -> str:
    """Stable two-decimal text for percentages / capital."""

    return format(value.quantize(Decimal("0.01")), "f")


def _parse_decimal(name: str, value: Any, *, minimum: Decimal, maximum: Decimal) -> Decimal:
    if isinstance(value, bool) or value is None:
        raise PaperProfileError("PROFILE_NUMBER_INVALID", "finite numeric value required", name)
    if not isinstance(value, (str, int, float, Decimal)):
        raise PaperProfileError("PROFILE_NUMBER_INVALID", "finite numeric value required", name)
    text = str(value).strip()
    if not text:
        raise PaperProfileError("PROFILE_NUMBER_INVALID", "finite numeric value required", name)
    try:
        parsed = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise PaperProfileError("PROFILE_NUMBER_INVALID", "finite numeric value required", name) from exc
    if not parsed.is_finite():
        raise PaperProfileError("PROFILE_NUMBER_INVALID", "finite numeric value required", name)
    if parsed < minimum or parsed > maximum:
        raise PaperProfileError(
            "PROFILE_NUMBER_INVALID",
            f"value must be within {minimum}..{maximum}",
            name,
        )
    if parsed.as_tuple().exponent < -2:
        raise PaperProfileError("PROFILE_NUMBER_INVALID", "at most two decimals are supported", name)
    return parsed.quantize(Decimal("0.01"))


def _normalize_timezone(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PaperProfileError("PROFILE_TIMEZONE_INVALID", "IANA timezone is required", "timezone")
    candidate = value.strip()
    try:
        ZoneInfo(candidate)
    except (ZoneInfoNotFoundError, ValueError, KeyError) as exc:
        raise PaperProfileError(
            "PROFILE_TIMEZONE_INVALID", "unsupported IANA timezone", "timezone"
        ) from exc
    return candidate


def _normalize_reset_time(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PaperProfileError("PROFILE_RESET_TIME_INVALID", "HH:MM is required", "dailyResetTime")
    candidate = value.strip()
    parts = candidate.split(":")
    if len(parts) != 2 or not all(part.isdigit() and len(part) == 2 for part in parts):
        raise PaperProfileError("PROFILE_RESET_TIME_INVALID", "HH:MM is required", "dailyResetTime")
    hours, minutes = int(parts[0]), int(parts[1])
    if hours > 23 or minutes > 59:
        raise PaperProfileError("PROFILE_RESET_TIME_INVALID", "HH:MM is required", "dailyResetTime")
    return f"{hours:02d}:{minutes:02d}"


def _normalize_text(name: str, value: Any, *, limit: int = 80) -> str:
    if value is None:
        return ""
    if not isinstance(value, str):
        raise PaperProfileError("PROFILE_TEXT_INVALID", "text value required", name)
    text = value.strip()
    if len(text) > limit:
        raise PaperProfileError("PROFILE_TEXT_INVALID", "value is too long", name)
    return text


def _normalize_bool(name: str, value: Any) -> bool:
    if type(value) is not bool:
        raise PaperProfileError("PROFILE_BOOLEAN_INVALID", "boolean value required", name)
    return value


def _normalize_method(value: Any, supported: Mapping[str, Any], name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise PaperProfileError("PROFILE_METHOD_UNSUPPORTED", "supported method required", name)
    candidate = value.strip()
    if candidate not in supported:
        raise PaperProfileError(
            "PROFILE_METHOD_UNSUPPORTED",
            "calculation method is not supported by this runtime",
            name,
        )
    return candidate


@dataclass(frozen=True)
class InternalPaperProfile:
    profile_id: str = PROFILE_ID
    profile_revision: int = 0
    profile_name: str = "INTERNAL PAPER"
    provider_reference: str = ""
    challenge_reference: str = ""
    phase: str = "CHALLENGE"

    simulation_capital: Optional[Decimal] = None
    daily_loss_limit: Optional[Decimal] = None
    maximum_loss_limit: Optional[Decimal] = None
    max_loss_per_trade: Optional[Decimal] = None

    daily_limit_enabled: bool = False
    maximum_limit_enabled: bool = False
    per_trade_limit_enabled: bool = False

    daily_loss_method: str = "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT"
    maximum_loss_method: str = "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT"
    daily_reset_time: str = "00:00"
    timezone: str = "UTC"

    protection_enabled: bool = True
    stop_restart_conditions: str = "OPERATOR_RESTART"

    profile_status: str = STATUS_DRAFT
    validated_revision: Optional[int] = None
    confirmed_revision: Optional[int] = None
    activated_revision: Optional[int] = None

    activation_generation: int = 0
    activation_timestamp: Optional[datetime] = None
    runtime_binding_state: str = BINDING_UNBOUND
    runtime_binding_reason: Optional[str] = None

    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    schema_version: str = PROFILE_SCHEMA_VERSION

    def __post_init__(self) -> None:
        if self.profile_id != PROFILE_ID:
            raise ValueError("profile id is fixed")
        if type(self.profile_revision) is not int or self.profile_revision < 0:
            raise ValueError("profileRevision must be a non-negative integer")
        if self.profile_status not in STATUS_VALUES:
            raise ValueError("unknown profile status")
        if self.runtime_binding_state not in BINDING_VALUES:
            raise ValueError("unknown runtime binding state")
        if self.stop_restart_conditions not in STOP_RESTART_CONDITIONS:
            raise ValueError("unknown stop/restart condition")
        object.__setattr__(self, "timezone", _normalize_timezone(self.timezone))
        object.__setattr__(self, "daily_reset_time", _normalize_reset_time(self.daily_reset_time))
        if self.daily_loss_method not in DAILY_METHODS:
            raise ValueError("unsupported daily method")
        if self.maximum_loss_method not in MAXIMUM_METHODS:
            raise ValueError("unsupported maximum method")

    # ------------------------------------------------------------------
    # Derived helpers
    # ------------------------------------------------------------------

    @property
    def confirmed(self) -> bool:
        return self.confirmed_revision is not None and self.confirmed_revision == self.profile_revision

    @property
    def validated(self) -> bool:
        return self.validated_revision is not None and self.validated_revision == self.profile_revision

    @property
    def active(self) -> bool:
        return self.profile_status == STATUS_ACTIVE and self.runtime_binding_state == BINDING_BOUND

    @property
    def any_limit_enabled(self) -> bool:
        return bool(
            self.daily_limit_enabled
            or self.maximum_limit_enabled
            or self.per_trade_limit_enabled
        )

    def effective_limits(self) -> Dict[str, Optional[Decimal]]:
        return {
            "daily": self.daily_loss_limit if self.daily_limit_enabled else None,
            "maximum": self.maximum_loss_limit if self.maximum_limit_enabled else None,
            "perTrade": self.max_loss_per_trade if self.per_trade_limit_enabled else None,
        }

    def to_dict(self) -> Dict[str, Any]:
        def amount(value: Optional[Decimal]) -> Optional[str]:
            return None if value is None else _decimal_text(value)

        return {
            "schemaVersion": self.schema_version,
            "profileId": self.profile_id,
            "profileRevision": self.profile_revision,
            "profileName": self.profile_name,
            "providerReference": self.provider_reference,
            "challengeReference": self.challenge_reference,
            "phase": self.phase,
            "simulationCapital": amount(self.simulation_capital),
            "dailyLossLimit": amount(self.daily_loss_limit),
            "maximumLossLimit": amount(self.maximum_loss_limit),
            "maxLossPerTrade": amount(self.max_loss_per_trade),
            "dailyLimitEnabled": self.daily_limit_enabled,
            "maximumLimitEnabled": self.maximum_limit_enabled,
            "perTradeLimitEnabled": self.per_trade_limit_enabled,
            "dailyLossMethod": self.daily_loss_method,
            "maximumLossMethod": self.maximum_loss_method,
            "dailyResetTime": self.daily_reset_time,
            "timezone": self.timezone,
            "protectionEnabled": self.protection_enabled,
            "stopRestartConditions": self.stop_restart_conditions,
            "profileStatus": self.profile_status,
            "validatedRevision": self.validated_revision,
            "confirmedRevision": self.confirmed_revision,
            "activatedRevision": self.activated_revision,
            "activationGeneration": self.activation_generation,
            "activationTimestamp": _format_timestamp(self.activation_timestamp),
            "runtimeBindingState": self.runtime_binding_state,
            "runtimeBindingReason": self.runtime_binding_reason,
            "createdAt": _format_timestamp(self.created_at),
            "updatedAt": _format_timestamp(self.updated_at),
        }

    @classmethod
    def from_dict(cls, mapping: Mapping[str, Any]) -> "InternalPaperProfile":
        if not isinstance(mapping, Mapping):
            raise ValueError("profile must be an object")
        if mapping.get("schemaVersion") not in (None, PROFILE_SCHEMA_VERSION):
            raise ValueError("unsupported profile schema")
        status = mapping.get("profileStatus", STATUS_DRAFT)
        if status not in STATUS_VALUES:
            raise ValueError("unknown profile status")
        binding = mapping.get("runtimeBindingState", BINDING_UNBOUND)
        if binding not in BINDING_VALUES:
            raise ValueError("unknown runtime binding state")
        conditions = mapping.get("stopRestartConditions", "OPERATOR_RESTART")
        if conditions not in STOP_RESTART_CONDITIONS:
            raise ValueError("unknown stop/restart condition")

        def amount(name: str) -> Optional[Decimal]:
            raw = mapping.get(name)
            if raw is None:
                return None
            return _parse_decimal(name, raw, minimum=Decimal("0"), maximum=MAX_CAPITAL)

        def revision(name: str) -> Optional[int]:
            raw = mapping.get(name)
            if raw is None:
                return None
            if type(raw) is not int or raw < 0:
                raise ValueError(f"{name} is invalid")
            return raw

        generation = mapping.get("activationGeneration", 0)
        if type(generation) is not int or generation < 0:
            raise ValueError("activationGeneration is invalid")
        capital = amount("simulationCapital")
        if capital is not None and capital <= 0:
            raise ValueError("simulationCapital must be positive")

        return cls(
            profile_revision=revision("profileRevision") or 0,
            profile_name=_normalize_text("profileName", mapping.get("profileName", "INTERNAL PAPER")),
            provider_reference=_normalize_text("providerReference", mapping.get("providerReference")),
            challenge_reference=_normalize_text("challengeReference", mapping.get("challengeReference")),
            phase=_normalize_text("phase", mapping.get("phase", "CHALLENGE"), limit=32) or "CHALLENGE",
            simulation_capital=capital,
            daily_loss_limit=amount("dailyLossLimit"),
            maximum_loss_limit=amount("maximumLossLimit"),
            max_loss_per_trade=amount("maxLossPerTrade"),
            daily_limit_enabled=bool(mapping.get("dailyLimitEnabled")),
            maximum_limit_enabled=bool(mapping.get("maximumLimitEnabled")),
            per_trade_limit_enabled=bool(mapping.get("perTradeLimitEnabled")),
            daily_loss_method=mapping.get(
                "dailyLossMethod", "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT"
            ),
            maximum_loss_method=mapping.get(
                "maximumLossMethod", "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT"
            ),
            daily_reset_time=mapping.get("dailyResetTime", "00:00"),
            timezone=mapping.get("timezone", "UTC"),
            protection_enabled=bool(mapping.get("protectionEnabled", True)),
            stop_restart_conditions=conditions,
            profile_status=status,
            validated_revision=revision("validatedRevision"),
            confirmed_revision=revision("confirmedRevision"),
            activated_revision=revision("activatedRevision"),
            activation_generation=generation,
            activation_timestamp=_parse_timestamp(mapping.get("activationTimestamp")),
            runtime_binding_state=binding,
            runtime_binding_reason=(
                mapping.get("runtimeBindingReason")
                if isinstance(mapping.get("runtimeBindingReason"), str)
                else None
            ),
            created_at=_parse_timestamp(mapping.get("createdAt")),
            updated_at=_parse_timestamp(mapping.get("updatedAt")),
        )

    def with_changes(self, **changes: Any) -> "InternalPaperProfile":
        return replace(self, **changes)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


def _limit_pair(
    name: str,
    enabled: bool,
    value: Optional[Decimal],
    errors: Dict[str, str],
) -> None:
    if not enabled:
        if value is not None and value <= 0:
            # ``0`` explicitly means "rule off". A positive value with the
            # toggle off is allowed but is never used by the runtime.
            errors.setdefault(name, "a disabled limit must be 0 or unset")
        return
    if value is None or value <= 0:
        errors.setdefault(name, "an enabled limit must be greater than 0")
        return
    if value > MAX_PERCENT:
        errors.setdefault(name, "an enabled limit cannot exceed 100%")
        return
    if value.as_tuple().exponent < -2:
        errors.setdefault(name, "at most two decimals are supported")


def validate_profile_fields(profile: InternalPaperProfile) -> Dict[str, str]:
    """Return ``{field: message}``. An empty mapping means the profile is valid."""

    errors: Dict[str, str] = {}

    if profile.simulation_capital is None:
        errors["simulationCapital"] = "simulation capital must be set explicitly"
    elif profile.simulation_capital < MIN_CAPITAL:
        errors["simulationCapital"] = "simulation capital must be positive"
    elif profile.simulation_capital > MAX_CAPITAL:
        errors["simulationCapital"] = "simulation capital is out of range"
    elif profile.simulation_capital.as_tuple().exponent < -2:
        errors["simulationCapital"] = "at most two decimals are supported"

    _limit_pair("dailyLossLimit", profile.daily_limit_enabled, profile.daily_loss_limit, errors)
    _limit_pair("maximumLossLimit", profile.maximum_limit_enabled, profile.maximum_loss_limit, errors)
    _limit_pair("maxLossPerTrade", profile.per_trade_limit_enabled, profile.max_loss_per_trade, errors)

    if profile.per_trade_limit_enabled and profile.max_loss_per_trade is not None:
        if profile.max_loss_per_trade >= MAX_PERCENT:
            errors["maxLossPerTrade"] = "per-trade loss must be below 100%"

    if (
        profile.daily_limit_enabled
        and profile.maximum_limit_enabled
        and profile.daily_loss_limit is not None
        and profile.maximum_loss_limit is not None
        and profile.daily_loss_limit > profile.maximum_loss_limit
    ):
        errors["dailyLossLimit"] = "daily loss limit cannot exceed the maximum loss limit"

    if profile.daily_loss_method not in DAILY_METHODS:
        errors["dailyLossMethod"] = "calculation method is not supported by this runtime"
    if profile.maximum_loss_method not in MAXIMUM_METHODS:
        errors["maximumLossMethod"] = "calculation method is not supported by this runtime"

    try:
        _normalize_reset_time(profile.daily_reset_time)
    except PaperProfileError as exc:
        errors["dailyResetTime"] = exc.message
    try:
        _normalize_timezone(profile.timezone)
    except PaperProfileError as exc:
        errors["timezone"] = exc.message

    if profile.stop_restart_conditions not in STOP_RESTART_CONDITIONS:
        errors["stopRestartConditions"] = "unsupported stop/restart condition"

    return errors


def require_valid(profile: InternalPaperProfile) -> None:
    errors = validate_profile_fields(profile)
    if errors:
        first = next(iter(errors.items()))
        raise PaperProfileError("PROFILE_INVALID", first[1], first[0])


def build_profile_draft(
    payload: Mapping[str, Any],
    *,
    revision: int,
    existing: Optional[InternalPaperProfile],
    now: datetime,
) -> InternalPaperProfile:
    """Parse an authenticated operator write into a DRAFT profile.

    The operator must supply the simulation capital and every value they want
    enforced. No default capital, no inferred rule values.
    """

    if not isinstance(payload, Mapping):
        raise PaperProfileError("PROFILE_INVALID", "request body must be an object")

    def parse_limit(name: str, enabled_name: str) -> tuple[bool, Optional[Decimal]]:
        enabled = _normalize_bool(enabled_name, payload.get(enabled_name, False))
        raw = payload.get(name)
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            return enabled, None
        value = _parse_decimal(name, raw, minimum=Decimal("0"), maximum=MAX_CAPITAL)
        if value == 0:
            return False, None
        return enabled, value

    capital_raw = payload.get("simulationCapital")
    if capital_raw is None or (isinstance(capital_raw, str) and not capital_raw.strip()):
        capital = None
    else:
        capital = _parse_decimal(
            "simulationCapital", capital_raw, minimum=Q_ZERO, maximum=MAX_CAPITAL
        )
        if capital <= 0:
            capital = None

    daily_enabled, daily_limit = parse_limit("dailyLossLimit", "dailyLimitEnabled")
    maximum_enabled, maximum_limit = parse_limit("maximumLossLimit", "maximumLimitEnabled")
    per_trade_enabled, per_trade_limit = parse_limit("maxLossPerTrade", "perTradeLimitEnabled")

    draft = InternalPaperProfile(
        profile_revision=revision,
        profile_name=_normalize_text(
            "profileName", payload.get("profileName", (existing.profile_name if existing else "INTERNAL PAPER"))
        )
        or "INTERNAL PAPER",
        provider_reference=_normalize_text("providerReference", payload.get("providerReference")),
        challenge_reference=_normalize_text("challengeReference", payload.get("challengeReference")),
        phase=_normalize_text("phase", payload.get("phase", "CHALLENGE"), limit=32) or "CHALLENGE",
        simulation_capital=capital,
        daily_loss_limit=daily_limit,
        maximum_loss_limit=maximum_limit,
        max_loss_per_trade=per_trade_limit,
        daily_limit_enabled=daily_enabled,
        maximum_limit_enabled=maximum_enabled,
        per_trade_limit_enabled=per_trade_enabled,
        daily_loss_method=_normalize_method(
            payload.get(
                "dailyLossMethod",
                existing.daily_loss_method if existing else "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
            ),
            DAILY_METHODS,
            "dailyLossMethod",
        ),
        maximum_loss_method=_normalize_method(
            payload.get(
                "maximumLossMethod",
                existing.maximum_loss_method if existing else "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT",
            ),
            MAXIMUM_METHODS,
            "maximumLossMethod",
        ),
        daily_reset_time=_normalize_reset_time(payload.get("dailyResetTime", "00:00")),
        timezone=_normalize_timezone(payload.get("timezone", "UTC")),
        protection_enabled=_normalize_bool("protectionEnabled", payload.get("protectionEnabled", True)),
        stop_restart_conditions=payload.get("stopRestartConditions", "OPERATOR_RESTART"),
        profile_status=STATUS_DRAFT,
        validated_revision=None,
        confirmed_revision=None,
        activated_revision=existing.activated_revision if existing else None,
        activation_generation=existing.activation_generation if existing else 0,
        activation_timestamp=existing.activation_timestamp if existing else None,
        runtime_binding_state=existing.runtime_binding_state if existing else BINDING_UNBOUND,
        runtime_binding_reason=existing.runtime_binding_reason if existing else None,
        created_at=(existing.created_at if existing and existing.created_at else _utc(now)),
        updated_at=_utc(now),
    )
    if draft.stop_restart_conditions not in STOP_RESTART_CONDITIONS:
        raise PaperProfileError(
            "PROFILE_INVALID",
            "unsupported stop/restart condition",
            "stopRestartConditions",
        )
    require_valid(draft)
    return draft


def default_profile(*, now: Optional[datetime] = None) -> InternalPaperProfile:
    """A DRAFT with no capital and no limits. Never an assumed account size."""

    stamp = _utc(now) if now is not None else datetime.now(timezone.utc)
    return InternalPaperProfile(created_at=stamp, updated_at=stamp)


def capabilities() -> Dict[str, Any]:
    return {
        "profileId": PROFILE_ID,
        "dailyMethods": [
            {"id": method, "label": spec["label"], "description": spec["description"], "supported": True}
            for method, spec in DAILY_METHODS.items()
        ] + [
            {"id": method, "label": method, "description": None, "supported": False}
            for method in UNSUPPORTED_DAILY_METHODS
        ],
        "maximumMethods": [
            {
                "id": method,
                "label": spec["label"],
                "description": spec["description"],
                "measurementBasis": spec["measurementBasis"],
                "supported": True,
            }
            for method, spec in MAXIMUM_METHODS.items()
        ] + [
            {"id": method, "label": method, "description": None, "measurementBasis": None, "supported": False}
            for method in UNSUPPORTED_MAXIMUM_METHODS
        ],
        "stopRestartConditions": [
            {"id": key, "description": value} for key, value in STOP_RESTART_CONDITIONS.items()
        ],
        "simulationCapitalRequired": True,
        "externalContractVerificationRequired": False,
        "createsPaperAccount": False,
    }
