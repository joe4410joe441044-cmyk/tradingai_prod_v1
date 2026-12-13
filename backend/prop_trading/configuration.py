"""PROP Challenge configuration contracts (V5).

This module owns the *configuration authority* for PROP challenge settings. It
deliberately separates two data classes that must never be merged:

* ``contractRules`` -- values stated by the provider contract, always carrying
  an explicit verification status. Unknown contract facts are ``UNKNOWN`` and
  a confirmed "no limit" is the distinct token ``NONE`` (never ``0``).
* ``userPreferences`` -- the operator's internal money-management posture.

No runtime, execution, exchange, or order capability is reachable from here.
Saving a configuration never marks it runtime effective.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any, Dict, Mapping, Optional

from backend.accounts.models import AccountId


PROP_CONFIGURATION_SCHEMA_VERSION = "tradingai-prop-configuration/v1"
PROP_CONFIGURATION_STORE_SCHEMA_VERSION = 1
UNLINKED_ACCOUNT_ID = "UNLINKED"

CONTRACT_UNKNOWN = "UNKNOWN"
CONTRACT_NONE = "NONE"
CONTRACT_YES = "YES"
CONTRACT_NO = "NO"


class PropProvider(str, Enum):
    HYROTRADER = "HYROTRADER"


class PropChallenge(str, Enum):
    CORE = "CORE"
    ONE_STEP = "ONE_STEP"
    TWO_STEP = "TWO_STEP"
    INSTANT = "INSTANT"
    # The free trial is its own product with its own published rules; it is not
    # a renamed paid challenge.  Before this existed a trial account could only
    # be configured under a paid challenge id, which recorded another
    # product's contract values against it.
    FREE_TRIAL = "FREE_TRIAL"


class PropChallengePhase(str, Enum):
    PHASE_1 = "PHASE_1"
    PHASE_2 = "PHASE_2"
    FUNDED = "FUNDED"


class PropConfigurationStatus(str, Enum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    SAVED = "SAVED"
    VALIDATED = "VALIDATED"


class ContractVerificationStatus(str, Enum):
    UNKNOWN = "UNKNOWN"
    UNVERIFIED = "UNVERIFIED"
    VERIFIED = "VERIFIED"


class RuntimeConnectionStatus(str, Enum):
    NOT_CONNECTED = "NOT_CONNECTED"
    # A saved revision was explicitly applied to the runtime boundary and the
    # saved revision has not moved since.
    APPLIED = "APPLIED"
    # An older revision was applied and the saved document has since advanced.
    APPLICATION_STALE = "APPLICATION_STALE"
    UNKNOWN = "UNKNOWN"


# ---------------------------------------------------------------------------
# Field specifications (kept in sync with the frontend PROP model)
# ---------------------------------------------------------------------------

_NUMBER = "number"
_BOOLEAN = "boolean"
_SELECT = "select"
_PERCENT_OR_NONE = "percent_or_none"
_YES_NO_UNKNOWN = "yes_no_unknown"


def _num(minimum: str, maximum: str, default: str) -> Dict[str, Any]:
    return {
        "type": _NUMBER,
        "min": minimum,
        "max": maximum,
        "default": default,
    }


def _select(options, default: str) -> Dict[str, Any]:
    return {"type": _SELECT, "options": tuple(options), "default": default}


def _boolean(default: bool) -> Dict[str, Any]:
    return {"type": _BOOLEAN, "default": default}


# Internal operator preferences (the frontend "ACCOUNT SURVIVAL MM" groups).
USER_PREFERENCE_SPECS: Dict[str, Dict[str, Any]] = {
    "riskBudget": _num("1", "10000", "50"),
    "maximumRiskPerTrade": _num("0.01", "1000", "5"),
    "budgetWarningThreshold": _num("1", "99", "70"),
    "budgetProtectionThreshold": _num("1", "100", "90"),
    "minimumRemainingBudget": _num("0", "10000", "10"),
    "scalingEnabled": _boolean(True),
    "riskReductionStart": _num("0.1", "20", "1"),
    "riskReductionEnd": _num("0.2", "50", "4"),
    "minimumRiskMultiplier": _num("0.1", "1", "0.25"),
    "scalingCurve": _select(
        ["LINEAR", "CONSERVATIVE", "AGGRESSIVE"], "LINEAR"
    ),
    "internalMaximumDrawdown": _num("0.1", "50", "3"),
    "dailyProtectionThreshold": _num("0.1", "25", "1.2"),
    "weeklyProtectionThreshold": _num("0.1", "50", "2"),
    "monthlyProtectionThreshold": _num("0.1", "50", "2.5"),
    "emergencyProtectionThreshold": _num("0.1", "50", "2.8"),
    "profitProtectionEnabled": _boolean(True),
    "profitLockStart": _num("0.1", "100", "3"),
    "profitLockRatio": _num("0", "100", "50"),
    "protectedProfitThreshold": _num("0", "100", "2"),
    "profitGivebackLimit": _num("0", "100", "1"),
    "recoveryEnabled": _boolean(True),
    "recoveryTrigger": _num("0.1", "50", "2"),
    "recoveryRiskMultiplier": _num("0.1", "1", "0.5"),
    "recoveryCompletionThreshold": _num("0", "50", "0.5"),
    "reentryCondition": _select(
        ["MANUAL_REVIEW", "LOSS_RECOVERED", "NEW_EQUITY_HIGH"],
        "MANUAL_REVIEW",
    ),
}

# Provider contract facts. These keys are intentionally distinct from the
# internal preference keys so the two authority domains cannot be confused.
CONTRACT_RULE_SPECS: Dict[str, Dict[str, Any]] = {
    "profitTarget": _num("0", "1000", CONTRACT_UNKNOWN),
    "dailyLossLimit": _num("0", "1000", CONTRACT_UNKNOWN),
    "maximumLossLimit": _num("0", "1000", CONTRACT_UNKNOWN),
    "maximumLossPerTrade": {
        "type": _PERCENT_OR_NONE,
        "min": "0",
        "max": "1000",
        "default": CONTRACT_UNKNOWN,
    },
    "minimumTradingDays": _num("0", "365", CONTRACT_UNKNOWN),
    "profitSplit": _num("0", "100", CONTRACT_UNKNOWN),
    "perTradeProfitCap": _num("0", "1000", CONTRACT_UNKNOWN),
    "maximumTotalMargin": _num("0", "1000", CONTRACT_UNKNOWN),
    "dayBoundaryTimezone": _select(
        ["UTC", "UTC-5", "UTC+1", "PROVIDER_DEFINED_UNKNOWN"],
        CONTRACT_UNKNOWN,
    ),
    "breachPolicy": _select(
        ["HARD_BREACH", "SOFT_BREACH", "PROVIDER_DEFINED_UNKNOWN"],
        CONTRACT_UNKNOWN,
    ),
    "profitDistribution": {
        "type": _YES_NO_UNKNOWN,
        "default": CONTRACT_UNKNOWN,
    },
    "feeRefundable": {
        "type": _YES_NO_UNKNOWN,
        "default": CONTRACT_UNKNOWN,
    },
    "depositRefundable": {
        "type": _YES_NO_UNKNOWN,
        "default": CONTRACT_UNKNOWN,
    },
    "fundedFromDayOne": {
        "type": _YES_NO_UNKNOWN,
        "default": CONTRACT_UNKNOWN,
    },
}

_USER_PREFERENCE_KEYS = frozenset(USER_PREFERENCE_SPECS)
_CONTRACT_RULE_KEYS = frozenset(CONTRACT_RULE_SPECS)


# ---------------------------------------------------------------------------
# Provider / challenge / phase catalogue
# ---------------------------------------------------------------------------

_HYRO_REFERENCE_SOURCE = "PRIOR_REFERENCE_UNVERIFIED"
_HYRO_REFERENCE_VERSION = "hyro-reference-unverified"
_HYRO_VERIFIED_AT = None
_HYRO_EFFECTIVE_DATE = None


def _reference(**overrides: str) -> Dict[str, str]:
    rules = {key: CONTRACT_UNKNOWN for key in _CONTRACT_RULE_KEYS}
    rules.update(overrides)
    return rules


_PROVIDER_CATALOG: Dict[str, Dict[str, Any]] = {
    PropProvider.HYROTRADER.value: {
        "challenges": {
            PropChallenge.CORE.value: {
                "phases": [PropChallengePhase.PHASE_1.value, PropChallengePhase.FUNDED.value],
                "contractRules": {
                    PropChallengePhase.PHASE_1.value: _reference(
                        maximumLossLimit="5",
                        dailyLossLimit="3",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="10",
                        minimumTradingDays="4",
                        profitSplit="80",
                        profitDistribution=CONTRACT_YES,
                        feeRefundable=CONTRACT_NO,
                    ),
                    PropChallengePhase.FUNDED.value: _reference(
                        maximumLossLimit="5",
                        dailyLossLimit="3",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="10",
                        minimumTradingDays="4",
                        profitSplit="80",
                        profitDistribution=CONTRACT_YES,
                        feeRefundable=CONTRACT_NO,
                    ),
                },
            },
            PropChallenge.ONE_STEP.value: {
                "phases": [PropChallengePhase.PHASE_1.value, PropChallengePhase.FUNDED.value],
                "contractRules": {
                    PropChallengePhase.PHASE_1.value: _reference(
                        maximumLossLimit="8",
                        dailyLossLimit="4",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="10",
                        minimumTradingDays="3",
                        profitSplit="80",
                        depositRefundable=CONTRACT_YES,
                    ),
                    PropChallengePhase.FUNDED.value: _reference(
                        maximumLossLimit="8",
                        dailyLossLimit="4",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="10",
                        minimumTradingDays="3",
                        profitSplit="80",
                        depositRefundable=CONTRACT_YES,
                    ),
                },
            },
            PropChallenge.TWO_STEP.value: {
                "phases": [
                    PropChallengePhase.PHASE_1.value,
                    PropChallengePhase.PHASE_2.value,
                    PropChallengePhase.FUNDED.value,
                ],
                "contractRules": {
                    PropChallengePhase.PHASE_1.value: _reference(
                        maximumLossLimit="10",
                        dailyLossLimit="5",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="10",
                        minimumTradingDays="4",
                        profitSplit="80",
                        depositRefundable=CONTRACT_YES,
                    ),
                    PropChallengePhase.PHASE_2.value: _reference(
                        maximumLossLimit="10",
                        dailyLossLimit="5",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="5",
                        minimumTradingDays="4",
                        profitSplit="80",
                        depositRefundable=CONTRACT_YES,
                    ),
                    PropChallengePhase.FUNDED.value: _reference(
                        maximumLossLimit="10",
                        dailyLossLimit="5",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="5",
                        minimumTradingDays="4",
                        profitSplit="80",
                        depositRefundable=CONTRACT_YES,
                    ),
                },
            },
            PropChallenge.INSTANT.value: {
                "phases": [PropChallengePhase.FUNDED.value],
                "contractRules": {
                    PropChallengePhase.FUNDED.value: _reference(
                        fundedFromDayOne=CONTRACT_YES,
                    ),
                },
            },
            # Published free-trial terms (read 2026-12-12, see
            # ``hyro_trading_rules.OFFICIAL_SOURCE_URLS``): 5% profit target, 5%
            # daily loss limit, 10% maximum loss, seven-day trial, no payouts.
            # The trial publishes no minimum-trading-day figure, so that rule
            # stays UNKNOWN rather than borrowing a paid programme's number.
            PropChallenge.FREE_TRIAL.value: {
                "phases": [PropChallengePhase.PHASE_1.value],
                "contractRules": {
                    PropChallengePhase.PHASE_1.value: _reference(
                        maximumLossLimit="10",
                        dailyLossLimit="5",
                        maximumLossPerTrade=CONTRACT_NONE,
                        profitTarget="5",
                        minimumTradingDays=CONTRACT_UNKNOWN,
                        profitSplit=CONTRACT_UNKNOWN,
                        profitDistribution=CONTRACT_UNKNOWN,
                        fundedFromDayOne=CONTRACT_NO,
                    ),
                },
            },
        },
        "contractVersion": _HYRO_REFERENCE_VERSION,
        "contractSource": _HYRO_REFERENCE_SOURCE,
        "verifiedAt": _HYRO_VERIFIED_AT,
        "effectiveDate": _HYRO_EFFECTIVE_DATE,
    },
}


class PropConfigurationError(ValueError):
    """Invalid PROP configuration input with a stable, safe code."""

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


OFFICIAL_CONTRACT_VERIFICATION_CONFIRMATION = "RECORD_OFFICIAL_CONTRACT_VERIFICATION"
OFFICIAL_CONTRACT_VERIFICATION_SCHEMA_VERSION = (
    "tradingai-prop-contract-verification-evidence/v2"
)
ODD_EVIDENCE_FIELDS = frozenset(
    {
        "sourceKind",
        "sourceReference",
        "documentSha256",
        "observedAt",
        "verifiedBy",
        "confirmation",
    }
)


class ContractVerificationEvidenceError(ValueError):
    """Refusal to record an official contract verification, with a safe code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.safe_code = code
        self.message = message


def validate_contract_verification_evidence(
    evidence: Any,
    *,
    now: datetime,
    max_age_days: int = 365,
) -> Dict[str, str]:
    """Validate the document that authorises a VERIFIED contract revision.

    Nothing here is inferred: the operator (or an offline import step) must
    present an explicit evidence record naming the official document, its
    SHA256, and who read it.  A record that is malformed, incomplete, in the
    future, or older than ``max_age_days`` is refused rather than repaired.
    """

    if not isinstance(evidence, Mapping):
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "evidence must be an object",
        )
    if set(evidence) != ODD_EVIDENCE_FIELDS:
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "evidence must carry exactly the documented fields",
        )
    if evidence.get("confirmation") != OFFICIAL_CONTRACT_VERIFICATION_CONFIRMATION:
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_CONFIRMATION_REQUIRED",
            "an explicit confirmation token is required",
        )
    if evidence.get("sourceKind") != "OFFICIAL_DOCUMENT":
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_SOURCE_REQUIRED",
            "only an official document may verify a contract",
        )
    reference = evidence.get("sourceReference")
    if (
        not isinstance(reference, str)
        or not reference.strip()
        or len(reference) > 500
        or any(character.isspace() for character in reference.strip())
    ):
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "sourceReference must be a single non-empty reference",
        )
    digest = evidence.get("documentSha256")
    if (
        not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "documentSha256 must be a lowercase SHA256 hex digest",
        )
    verifier = evidence.get("verifiedBy")
    if (
        not isinstance(verifier, str)
        or not verifier.strip()
        or len(verifier) > 200
    ):
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "verifiedBy must name the verification owner",
        )
    observed_text = evidence.get("observedAt")
    if not isinstance(observed_text, str):
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "observedAt must be an ISO-8601 timestamp",
        )
    try:
        observed = datetime.fromisoformat(observed_text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "observedAt must be an ISO-8601 timestamp",
        ) from exc
    if observed.tzinfo is None or observed.utcoffset() is None:
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_INVALID",
            "observedAt must carry an offset",
        )
    observed = observed.astimezone(timezone.utc)
    moment = _utc(now)
    if observed > moment:
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_FROM_FUTURE",
            "observedAt is in the future",
        )
    if (moment - observed).days > max_age_days:
        raise ContractVerificationEvidenceError(
            "PROP_CONTRACT_VERIFICATION_EVIDENCE_STALE",
            "observedAt is older than the accepted window",
        )
    return {
        "sourceKind": "OFFICIAL_DOCUMENT",
        "sourceReference": reference.strip(),
        "documentSha256": digest,
        "observedAt": observed.isoformat().replace("+00:00", "Z"),
        "verifiedBy": verifier.strip(),
        "confirmation": OFFICIAL_CONTRACT_VERIFICATION_CONFIRMATION,
    }


# A recorded verification is not a permanent fact.  ``apply`` may only declare
# it "in force" while the observation behind it is recent enough that the
# provider document it cites can be assumed unchanged.  This window is shorter
# than the 365-day limit that bounds the observation at recording time: a
# verification accepted in December must not still arm a route the next autumn
# without anyone re-reading the contract.
CONTRACT_VERIFICATION_MAX_AGE_DAYS = 180


def contract_verification_age_days(
    configuration: Any, *, now: datetime
) -> Optional[int]:
    """Whole days since the verification was recorded, or ``None`` if unusable.

    A missing, malformed, offset-less or future timestamp returns ``None``, so a
    caller can never treat an unreadable record as fresh.
    """

    text = getattr(configuration, "contract_verified_at", None)
    if not isinstance(text, str) or not text.strip():
        return None
    try:
        verified_at = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if verified_at.tzinfo is None or verified_at.utcoffset() is None:
        return None
    verified_at = verified_at.astimezone(timezone.utc)
    moment = _utc(now)
    if verified_at > moment:
        return None
    return (moment - verified_at).days


def contract_verification_is_fresh(
    configuration: Any,
    *,
    now: datetime,
    max_age_days: int = CONTRACT_VERIFICATION_MAX_AGE_DAYS,
) -> bool:
    """Whether the recorded verification may still authorise ``apply``."""

    if not getattr(configuration, "is_contract_verified", False):
        return False
    age = contract_verification_age_days(configuration, now=now)
    if age is None:
        return False
    return age <= max_age_days


def provider_ids():
    return tuple(_PROVIDER_CATALOG)


def provider_descriptor(provider_id: str) -> Dict[str, Any]:
    descriptor = _PROVIDER_CATALOG.get(provider_id)
    if descriptor is None:
        raise PropConfigurationError(
            "PROP_PROVIDER_INVALID", "unsupported provider", "providerId"
        )
    return descriptor


def challenge_ids(provider_id: str):
    return tuple(provider_descriptor(provider_id)["challenges"])


def phase_ids(provider_id: str, challenge_id: str):
    challenges = provider_descriptor(provider_id)["challenges"]
    challenge = challenges.get(challenge_id)
    if challenge is None:
        raise PropConfigurationError(
            "PROP_CHALLENGE_INVALID", "unsupported challenge", "challengeId"
        )
    return tuple(challenge["phases"])


def validate_profile(provider_id: str, challenge_id: str, phase_id: str) -> None:
    phases = phase_ids(provider_id, challenge_id)
    if phase_id not in phases:
        raise PropConfigurationError(
            "PROP_PHASE_INVALID", "unsupported phase for this challenge", "phaseId"
        )


def provider_catalog() -> Dict[str, Any]:
    providers = []
    for provider_id, descriptor in _PROVIDER_CATALOG.items():
        challenges = []
        for challenge_id, challenge in descriptor["challenges"].items():
            challenges.append(
                {
                    "challengeId": challenge_id,
                    "phases": list(challenge["phases"]),
                }
            )
        providers.append(
            {
                "providerId": provider_id,
                "challenges": challenges,
                "contractVersion": descriptor["contractVersion"],
                "contractSource": descriptor["contractSource"],
                "verificationStatus": ContractVerificationStatus.UNVERIFIED.value,
            }
        )
    return {"providers": providers}


def reference_contract_rules(
    provider_id: str, challenge_id: str, phase_id: str
) -> Dict[str, str]:
    validate_profile(provider_id, challenge_id, phase_id)
    descriptor = provider_descriptor(provider_id)
    rules = descriptor["challenges"][challenge_id]["contractRules"][phase_id]
    return dict(rules)


def contract_metadata(provider_id: str) -> Dict[str, Any]:
    descriptor = provider_descriptor(provider_id)
    return {
        "contractVersion": descriptor["contractVersion"],
        "contractSource": descriptor["contractSource"],
        "verificationStatus": ContractVerificationStatus.UNVERIFIED.value,
        "verifiedAt": descriptor["verifiedAt"],
        "effectiveDate": descriptor["effectiveDate"],
    }


# ---------------------------------------------------------------------------
# Account identity
# ---------------------------------------------------------------------------


def normalize_account_id(value: Any) -> str:
    """Return a canonical account ID or the explicit ``UNLINKED`` sentinel.

    A real account is never inferred. Only ``UNLINKED`` or a TradingAI-issued
    ``acc_<uuid4>`` identifier is accepted.
    """
    if value is None:
        return UNLINKED_ACCOUNT_ID
    if not isinstance(value, str):
        raise PropConfigurationError(
            "PROP_ACCOUNT_INVALID", "accountId must be a string", "accountId"
        )
    candidate = value.strip()
    if not candidate:
        return UNLINKED_ACCOUNT_ID
    if candidate == UNLINKED_ACCOUNT_ID:
        return UNLINKED_ACCOUNT_ID
    try:
        return str(AccountId(candidate))
    except (TypeError, ValueError) as exc:
        raise PropConfigurationError(
            "PROP_ACCOUNT_INVALID",
            "accountId must be UNLINKED or a TradingAI-issued account id",
            "accountId",
        ) from exc


def configuration_key(
    provider_id: str, challenge_id: str, phase_id: str, account_id: str
) -> str:
    return "|".join((provider_id, challenge_id, phase_id, account_id))


# ---------------------------------------------------------------------------
# Value validation
# ---------------------------------------------------------------------------


def _fail(code: str, message: str, field: str):
    raise PropConfigurationError(code, message, field)


def _validate_number(name: str, spec: Mapping[str, Any], value: Any) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        _fail("PROP_PREFERENCE_INVALID", "finite numeric value required", name)
    text = str(value).strip()
    if not text:
        _fail("PROP_PREFERENCE_INVALID", "finite numeric value required", name)
    try:
        parsed = Decimal(text)
    except (InvalidOperation, ValueError) as exc:
        raise PropConfigurationError(
            "PROP_PREFERENCE_INVALID", "finite numeric value required", name
        ) from exc
    if not parsed.is_finite():
        _fail("PROP_PREFERENCE_INVALID", "finite numeric value required", name)
    if parsed < Decimal(spec["min"]) or parsed > Decimal(spec["max"]):
        _fail(
            "PROP_PREFERENCE_INVALID",
            f"value must be within {spec['min']}..{spec['max']}",
            name,
        )
    return text


def _validate_contract_value(name: str, spec: Mapping[str, Any], value: Any) -> str:
    kind = spec["type"]
    if kind == _YES_NO_UNKNOWN:
        if value not in (CONTRACT_YES, CONTRACT_NO, CONTRACT_UNKNOWN):
            _fail(
                "PROP_CONTRACT_INVALID",
                "value must be YES, NO, or UNKNOWN",
                name,
            )
        return value
    if kind == _PERCENT_OR_NONE:
        if value == CONTRACT_NONE:
            return CONTRACT_NONE
        if value == CONTRACT_UNKNOWN:
            return CONTRACT_UNKNOWN
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            _fail(
                "PROP_CONTRACT_INVALID",
                "value must be NONE, UNKNOWN, or a finite number",
                name,
            )
        text = str(value).strip()
        try:
            parsed = Decimal(text)
        except (InvalidOperation, ValueError) as exc:
            raise PropConfigurationError(
                "PROP_CONTRACT_INVALID",
                "value must be NONE, UNKNOWN, or a finite number",
                name,
            ) from exc
        if not parsed.is_finite() or parsed < Decimal(spec["min"]) or parsed > Decimal(
            spec["max"]
        ):
            _fail("PROP_CONTRACT_INVALID", "numeric contract value out of range", name)
        return text
    if kind == _SELECT:
        if value == CONTRACT_UNKNOWN:
            return CONTRACT_UNKNOWN
        if not isinstance(value, str) or value not in spec["options"]:
            _fail(
                "PROP_CONTRACT_INVALID",
                "value must be a supported option",
                name,
            )
        return value
    # numeric contract value or explicit unknown token
    if value == CONTRACT_UNKNOWN:
        return CONTRACT_UNKNOWN
    return _validate_number(name, spec, value)


def validate_user_preferences(mapping: Any) -> Dict[str, Any]:
    if not isinstance(mapping, Mapping):
        raise PropConfigurationError(
            "PROP_PREFERENCE_INVALID",
            "userPreferences must be an object",
            "userPreferences",
        )
    unknown = set(mapping) - _USER_PREFERENCE_KEYS
    if unknown:
        raise PropConfigurationError(
            "PROP_PREFERENCE_INVALID",
            "userPreferences contains unknown fields",
            "userPreferences",
        )
    missing = _USER_PREFERENCE_KEYS - set(mapping)
    if missing:
        raise PropConfigurationError(
            "PROP_PREFERENCE_INVALID",
            "userPreferences is missing required fields",
            "userPreferences",
        )
    normalized: Dict[str, Any] = {}
    for name, spec in USER_PREFERENCE_SPECS.items():
        value = mapping[name]
        kind = spec["type"]
        if kind == _BOOLEAN:
            if type(value) is not bool:
                _fail("PROP_PREFERENCE_INVALID", "boolean value required", name)
            normalized[name] = value
        elif kind == _SELECT:
            if not isinstance(value, str) or value not in spec["options"]:
                _fail(
                    "PROP_PREFERENCE_INVALID",
                    "value must be a supported option",
                    name,
                )
            normalized[name] = value
        else:
            normalized[name] = _validate_number(name, spec, value)
    _validate_preference_relations(normalized)
    return normalized


def _validate_preference_relations(values: Mapping[str, Any]) -> None:
    def number(name: str) -> Decimal:
        return Decimal(values[name])

    if number("budgetWarningThreshold") >= number("budgetProtectionThreshold"):
        _fail(
            "PROP_PREFERENCE_INVALID",
            "protection threshold must exceed warning threshold",
            "budgetProtectionThreshold",
        )
    if number("riskReductionStart") >= number("riskReductionEnd"):
        _fail(
            "PROP_PREFERENCE_INVALID",
            "reduction end must exceed start",
            "riskReductionEnd",
        )
    if number("recoveryCompletionThreshold") >= number("recoveryTrigger"):
        _fail(
            "PROP_PREFERENCE_INVALID",
            "completion threshold must be below trigger",
            "recoveryCompletionThreshold",
        )
    if number("emergencyProtectionThreshold") > number("internalMaximumDrawdown"):
        _fail(
            "PROP_PREFERENCE_INVALID",
            "emergency threshold cannot exceed internal maximum drawdown",
            "emergencyProtectionThreshold",
        )


def validate_contract_rules(
    mapping: Any,
    *,
    provider_id: str,
    challenge_id: str,
    phase_id: str,
) -> Dict[str, str]:
    if not isinstance(mapping, Mapping):
        raise PropConfigurationError(
            "PROP_CONTRACT_INVALID",
            "contractRules must be an object",
            "contractRules",
        )
    unknown = set(mapping) - _CONTRACT_RULE_KEYS
    if unknown:
        raise PropConfigurationError(
            "PROP_CONTRACT_INVALID",
            "contractRules contains unknown fields",
            "contractRules",
        )
    merged = reference_contract_rules(provider_id, challenge_id, phase_id)
    for name, value in mapping.items():
        merged[name] = _validate_contract_value(
            name, CONTRACT_RULE_SPECS[name], value
        )
    return merged


def default_user_preferences() -> Dict[str, Any]:
    return {
        name: spec["default"] for name, spec in USER_PREFERENCE_SPECS.items()
    }


def _utc(value: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise TypeError("timezone-aware datetime required")
    return value.astimezone(timezone.utc)


def _format_timestamp(value: datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


# ---------------------------------------------------------------------------
# Configuration value object
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class PropConfiguration:
    provider_id: str
    challenge_id: str
    phase_id: str
    account_id: str
    configuration_revision: int
    configuration_status: str
    contract_rules: Dict[str, str]
    user_preferences: Dict[str, Any]
    contract_version: str
    contract_source: str
    contract_verification_status: str
    contract_verified_at: Optional[str]
    contract_effective_date: Optional[str]
    created_at: datetime
    updated_at: datetime
    schema_version: str = PROP_CONFIGURATION_SCHEMA_VERSION

    def __post_init__(self) -> None:
        validate_profile(self.provider_id, self.challenge_id, self.phase_id)
        normalized_account = normalize_account_id(self.account_id)
        object.__setattr__(self, "account_id", normalized_account)
        if not isinstance(self.configuration_revision, int) or isinstance(
            self.configuration_revision, bool
        ):
            raise TypeError("configurationRevision must be an integer")
        if self.configuration_revision < 0:
            raise ValueError("configurationRevision must not be negative")
        try:
            status = PropConfigurationStatus(self.configuration_status)
        except ValueError as exc:
            raise ValueError("unknown configuration status") from exc
        object.__setattr__(self, "configuration_status", status.value)
        try:
            verification = ContractVerificationStatus(
                self.contract_verification_status
            )
        except ValueError as exc:
            raise ValueError("unknown contract verification status") from exc
        object.__setattr__(self, "contract_verification_status", verification.value)
        object.__setattr__(self, "contract_rules", dict(self.contract_rules))
        object.__setattr__(
            self, "user_preferences", dict(self.user_preferences)
        )
        object.__setattr__(self, "created_at", _utc(self.created_at))
        object.__setattr__(self, "updated_at", _utc(self.updated_at))

    @property
    def key(self) -> str:
        return configuration_key(
            self.provider_id, self.challenge_id, self.phase_id, self.account_id
        )

    @property
    def is_contract_verified(self) -> bool:
        return (
            self.contract_verification_status
            == ContractVerificationStatus.VERIFIED.value
        )

    @property
    def is_formally_bound(self) -> bool:
        """Whether this configuration names a registry-issued account.

        FIX-U2: ``UNLINKED`` is the draft state.  A draft can be saved and
        verified, but it has no account to govern, so it can never be the
        contract a runtime is adopted under.
        """

        return (
            isinstance(self.account_id, str)
            and bool(self.account_id.strip())
            and self.account_id != UNLINKED_ACCOUNT_ID
        )

    def authority(
        self, application: Mapping[str, Any] | None = None
    ) -> Dict[str, Any]:
        """Return the explicit SAVED / VALIDATED / VERIFIED separation.

        ``runtimeEffective`` is only ``APPLIED`` when an explicit application
        record names this exact configuration revision.  Without such a record
        the value stays ``NOT_CONNECTED``: saving a document never claims it is
        in force.  Execution is never reported from this projection at all.

        FIX-U2 adds a second, deliberately distinct field.  ``runtimeEffective``
        answers "was this revision recorded as applied"; ``runtimeAdopted``
        answers "is this revision the contract the runtime runs under".  An
        ``UNLINKED`` draft can answer the first with ``APPLIED`` (such a record
        may pre-date this fix) while the answer to the second is always
        ``False`` -- which is what the arming boundary enforces.
        """
        configured = (
            self.configuration_status
            != PropConfigurationStatus.NOT_CONFIGURED.value
        )
        runtime_effective = self._runtime_effective(application)
        runtime_adopted = (
            runtime_effective == RuntimeConnectionStatus.APPLIED.value
            and self.is_formally_bound
        )
        return {
            "saved": configured,
            "validated": self.configuration_status
            == PropConfigurationStatus.VALIDATED.value,
            "contractVerified": self.is_contract_verified,
            "contractVerificationStatus": self.contract_verification_status,
            "accountBinding": "BOUND" if self.is_formally_bound else "UNLINKED",
            "runtimeEffective": runtime_effective,
            "runtimeAdopted": runtime_adopted,
            "executed": RuntimeConnectionStatus.NOT_CONNECTED.value,
            "runtimeConnection": runtime_effective,
        }

    def _runtime_effective(self, application: Mapping[str, Any] | None) -> str:
        if not isinstance(application, Mapping):
            return RuntimeConnectionStatus.NOT_CONNECTED.value
        applied_revision = application.get("appliedRevision")
        if not isinstance(applied_revision, int) or isinstance(applied_revision, bool):
            return RuntimeConnectionStatus.NOT_CONNECTED.value
        if application.get("state") != "APPLIED":
            return RuntimeConnectionStatus.NOT_CONNECTED.value
        if applied_revision == self.configuration_revision:
            return RuntimeConnectionStatus.APPLIED.value
        if applied_revision < self.configuration_revision:
            return RuntimeConnectionStatus.APPLICATION_STALE.value
        # An applied revision ahead of the saved one means the two documents
        # disagree; never guess which one is authoritative.
        return RuntimeConnectionStatus.UNKNOWN.value

    def to_dict(
        self, application: Mapping[str, Any] | None = None
    ) -> Dict[str, Any]:
        return {
            "schemaVersion": self.schema_version,
            "providerId": self.provider_id,
            "challengeId": self.challenge_id,
            "phaseId": self.phase_id,
            "accountId": self.account_id,
            "configurationRevision": self.configuration_revision,
            "configurationStatus": self.configuration_status,
            "contractRules": dict(self.contract_rules),
            "userPreferences": dict(self.user_preferences),
            "contract": {
                "contractVersion": self.contract_version,
                "contractSource": self.contract_source,
                "verificationStatus": self.contract_verification_status,
                "verifiedAt": self.contract_verified_at,
                "effectiveDate": self.contract_effective_date,
            },
            "configurationAuthority": self.authority(application),
            "createdAt": _format_timestamp(self.created_at),
            "updatedAt": _format_timestamp(self.updated_at),
        }

    @classmethod
    def from_dict(cls, mapping: Mapping[str, Any]) -> "PropConfiguration":
        if not isinstance(mapping, Mapping):
            raise ValueError("configuration must be an object")
        contract = mapping.get("contract")
        if not isinstance(contract, Mapping):
            raise ValueError("contract metadata is required")
        created = _parse_timestamp(mapping.get("createdAt"))
        updated = _parse_timestamp(mapping.get("updatedAt"))
        contract_rules = mapping.get("contractRules")
        user_preferences = mapping.get("userPreferences")
        if not isinstance(contract_rules, Mapping) or not isinstance(
            user_preferences, Mapping
        ):
            raise ValueError("configuration is missing rule sections")
        provider_id = mapping.get("providerId")
        challenge_id = mapping.get("challengeId")
        phase_id = mapping.get("phaseId")
        validated_rules = validate_contract_rules(
            contract_rules,
            provider_id=provider_id,
            challenge_id=challenge_id,
            phase_id=phase_id,
        )
        validated_preferences = validate_user_preferences(user_preferences)
        return cls(
            provider_id=provider_id,
            challenge_id=challenge_id,
            phase_id=phase_id,
            account_id=mapping.get("accountId", UNLINKED_ACCOUNT_ID),
            configuration_revision=mapping.get("configurationRevision"),
            configuration_status=mapping.get("configurationStatus"),
            contract_rules=validated_rules,
            user_preferences=validated_preferences,
            contract_version=contract.get("contractVersion", CONTRACT_UNKNOWN),
            contract_source=contract.get("contractSource", CONTRACT_UNKNOWN),
            contract_verification_status=contract.get(
                "verificationStatus", ContractVerificationStatus.UNKNOWN.value
            ),
            contract_verified_at=contract.get("verifiedAt"),
            contract_effective_date=contract.get("effectiveDate"),
            created_at=created,
            updated_at=updated,
        )


def _parse_timestamp(value: Any) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp is required")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("timestamp is invalid") from exc
    return _utc(parsed)


def default_configuration(
    provider_id: str,
    challenge_id: str,
    phase_id: str,
    account_id: Any = UNLINKED_ACCOUNT_ID,
    *,
    now: datetime,
) -> PropConfiguration:
    validate_profile(provider_id, challenge_id, phase_id)
    metadata = contract_metadata(provider_id)
    return PropConfiguration(
        provider_id=provider_id,
        challenge_id=challenge_id,
        phase_id=phase_id,
        account_id=normalize_account_id(account_id),
        configuration_revision=0,
        configuration_status=PropConfigurationStatus.NOT_CONFIGURED.value,
        contract_rules=reference_contract_rules(
            provider_id, challenge_id, phase_id
        ),
        user_preferences=default_user_preferences(),
        contract_version=metadata["contractVersion"],
        contract_source=metadata["contractSource"],
        contract_verification_status=metadata["verificationStatus"],
        contract_verified_at=metadata["verifiedAt"],
        contract_effective_date=metadata["effectiveDate"],
        created_at=now,
        updated_at=now,
    )


def build_saved_configuration(
    *,
    provider_id: str,
    challenge_id: str,
    phase_id: str,
    account_id: Any,
    configuration_revision: int,
    contract_rules: Any,
    user_preferences: Any,
    created_at: datetime,
    now: datetime,
    preserve_verified: bool = False,
    existing: Optional[PropConfiguration] = None,
) -> PropConfiguration:
    """Build a VALIDATED configuration from an authenticated operator write.

    ``preserve_verified`` exists for internal migration only; the public API
    never supplies it, so operator writes always remain UNVERIFIED.
    """
    validate_profile(provider_id, challenge_id, phase_id)
    normalized_account = normalize_account_id(account_id)
    metadata = contract_metadata(provider_id)
    valid_rules = validate_contract_rules(
        contract_rules,
        provider_id=provider_id,
        challenge_id=challenge_id,
        phase_id=phase_id,
    )
    valid_preferences = validate_user_preferences(user_preferences)
    verification = ContractVerificationStatus.UNVERIFIED.value
    verified_at = None
    if (
        preserve_verified
        and existing is not None
        and existing.is_contract_verified
        and existing.contract_rules == valid_rules
    ):
        verification = ContractVerificationStatus.VERIFIED.value
        verified_at = existing.contract_verified_at
    return PropConfiguration(
        provider_id=provider_id,
        challenge_id=challenge_id,
        phase_id=phase_id,
        account_id=normalized_account,
        configuration_revision=configuration_revision,
        configuration_status=PropConfigurationStatus.VALIDATED.value,
        contract_rules=valid_rules,
        user_preferences=valid_preferences,
        contract_version=metadata["contractVersion"],
        contract_source=metadata["contractSource"],
        contract_verification_status=verification,
        contract_verified_at=verified_at,
        contract_effective_date=metadata["effectiveDate"],
        created_at=created_at,
        updated_at=now,
    )
