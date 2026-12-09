"""Read-only projection of an anonymized Hyro observation snapshot.

The saved observation is an immutable evidence artifact.  A separate,
anonymized snapshot is generated once from it and stored as operator-only
operational data.  This module validates that snapshot against a strict schema
and serves an allow-listed projection.  It never calls Hyro, never reads the raw
observation, never mutates state, and never accepts a caller-supplied path.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any, Mapping

STATE_DIR_ENV = "HYRO_OBSERVATION_STATE_DIR"
TARGET_KEY_ENV = "HYRO_OBSERVATION_TARGET_KEY"
STATE_PREFIX = "cc_hyro_observation_snapshot_"
STATE_SUFFIX = ".json"
MAX_STATE_AGE_SECONDS = 900
MAX_STATE_BYTES = 64 * 1024

SCHEMA_VERSION = "hyro-observation-read-model/v1"
READ_KIND = "SAVED_SNAPSHOT"

_STATE_NAME = re.compile(r"^cc_hyro_observation_snapshot_\d{8}_\d{6}Z\.json$")
# Opaque, non-reversible target fingerprint emitted by the runner.  Raw Trial
# public id / stage id / token is never stored here or accepted from a caller.
_TARGET_KEY = re.compile(r"^[a-f0-9]{16,64}$")
_FORBIDDEN_KEY = re.compile(
    r"token|secret|credential|authorization|publicid|trialid|accountid|stageid",
    re.IGNORECASE,
)

_CHALLENGE_STATUSES = {"active", "halted", "passed", "failed", "expired", "cancelled", "unknown"}
_STAGE_TYPES = {"evaluation", "funded", "unknown"}
_UNIVERSE_STATUSES = {
    "UNKNOWN_UNIVERSE", "RESTRICTED_REGISTERED_UNIVERSE", "PARTIAL_UNIVERSE",
    "FULL_PROVIDER_SNAPSHOT",
}
_COMPLETENESS_STATUSES = {
    "COMPLETE", "PARTIAL", "UNCONFIRMED_NOT_CALLED", "UNKNOWN", "FLAT_CONFIRMED",
}
_SAFE_STATUSES = {"OBSERVED_COMPLETE", "OBSERVED_PARTIAL", "OBSERVED_BLOCKED"}
_FF_AT_OBSERVATION = {"ABSENT_PROPOSAL_ONLY", "PRESENT", "UNKNOWN"}
_FF_CURRENT = {
    "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED", "ABSENT", "UNKNOWN",
}
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")
_SYMBOL = re.compile(r"^[A-Z0-9]{2,20}$")


class HyroObservationStateError(RuntimeError):
    def __init__(self, safe_code: str, status_code: int = 503) -> None:
        self.safe_code = safe_code
        self.status_code = status_code
        super().__init__(safe_code)


def _state_directory() -> Path:
    override = os.environ.get(STATE_DIR_ENV)
    if override:
        return Path(override)
    from backend.prop_trading.hyro_state_paths import hyro_state_root
    return hyro_state_root()


def _contains_forbidden_key(value: object) -> bool:
    if isinstance(value, Mapping):
        for key, nested in value.items():
            if not isinstance(key, str) or _FORBIDDEN_KEY.search(key):
                return True
            if _contains_forbidden_key(nested):
                return True
    elif isinstance(value, list):
        return any(_contains_forbidden_key(item) for item in value)
    return False


def _timestamp(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(timezone.utc)


def _text(value: object) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip()


def _opt_text(value: object) -> str | None:
    if value is None:
        return None
    return _text(value)


def _mapping(value: object, code: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise HyroObservationStateError(code, 409)
    return value


def _bool(value: object, code: str) -> bool:
    if not isinstance(value, bool):
        raise HyroObservationStateError(code, 409)
    return value


def _int(value: object, code: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise HyroObservationStateError(code, 409)
    return value


def _enum(value: object, allowed: set[str], code: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise HyroObservationStateError(code, 409)
    return value


def _safe_codes(value: object) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise HyroObservationStateError("HYRO_OBSERVATION_STATE_INVALID", 409)
    result: list[str] = []
    for item in value:
        if not isinstance(item, str) or not _SAFE_CODE.fullmatch(item):
            raise HyroObservationStateError("HYRO_OBSERVATION_STATE_INVALID", 409)
    for item in value:
        result.append(item)
    return result


def _instrument(value: object) -> dict[str, Any]:
    item = _mapping(value, "HYRO_OBSERVATION_STATE_INVALID")
    return {
        "symbol": _text(item.get("symbol")),
        "exchangeSymbol": _text(item.get("exchangeSymbol")),
        "venue": _text(item.get("venue")),
        "contractType": _text(item.get("contractType")),
        "category": _opt_text(item.get("category")),
        "contractMultiplier": _opt_text(item.get("contractMultiplier")),
        "qtyUnit": _opt_text(item.get("qtyUnit")),
        "qtyStep": _opt_text(item.get("qtyStep")),
        "minQty": _opt_text(item.get("minQty")),
        "maxQty": _opt_text(item.get("maxQty")),
        "maxLeverage": _opt_text(item.get("maxLeverage")),
        "takerFee": _opt_text(item.get("takerFee")),
        "tickSize": _opt_text(item.get("tickSize")),
        "minNotional": _opt_text(item.get("minNotional")),
        "observedAt": _text(item.get("observedAt")),
        "source": _text(item.get("source")),
    }


def _scope(value: object) -> dict[str, Any]:
    scope = _mapping(value, "HYRO_OBSERVATION_STATE_INVALID")
    symbols = scope.get("symbols")
    if not isinstance(symbols, list) or not all(isinstance(s, str) for s in symbols):
        raise HyroObservationStateError("HYRO_OBSERVATION_STATE_INVALID", 409)
    instruments = scope.get("instruments")
    if not isinstance(instruments, list):
        raise HyroObservationStateError("HYRO_OBSERVATION_STATE_INVALID", 409)
    return {
        "status": _enum(scope.get("status"), _UNIVERSE_STATUSES, "HYRO_OBSERVATION_STATE_INVALID"),
        "complete": _bool(scope.get("complete"), "HYRO_OBSERVATION_STATE_INVALID"),
        "providerComplete": _bool(scope.get("providerComplete"), "HYRO_OBSERVATION_STATE_INVALID"),
        "pages": _int(scope.get("pages"), "HYRO_OBSERVATION_STATE_INVALID"),
        "symbols": list(symbols),
        "notes": _safe_codes(scope.get("notes")),
        "instruments": [_instrument(entry) for entry in instruments],
    }


_CODE = "HYRO_OBSERVATION_STATE_INVALID"


def _optional_code(item: Mapping[str, Any], name: str) -> str | None:
    raw = item.get(name)
    if raw is None:
        return None
    if not isinstance(raw, str) or not _SAFE_CODE.fullmatch(raw):
        raise HyroObservationStateError(_CODE, 409)
    return raw


def _saved_analysis(value: object) -> dict[str, Any]:
    """Saved analysis facts.  They are not a live state or an order permission."""

    item = _mapping(value, _CODE)
    if _bool(item.get("notLiveObservation"), _CODE) is not True:
        raise HyroObservationStateError("HYRO_OBSERVATION_LIVE_CLAIM_REJECTED", 409)
    if _bool(item.get("orderAuthority"), _CODE) is not False:
        raise HyroObservationStateError("HYRO_OBSERVATION_ORDER_AUTHORITY_REJECTED", 409)
    if _bool(item.get("strategyEvaluated"), _CODE) is not False:
        raise HyroObservationStateError(_CODE, 409)
    symbol = item.get("analysisTopSymbol")
    if symbol is not None and (not isinstance(symbol, str) or not _SYMBOL.fullmatch(symbol)):
        raise HyroObservationStateError(_CODE, 409)
    return {
        "notLiveObservation": True,
        "orderAuthority": False,
        "analysisStrategyEvaluated": _bool(item.get("analysisStrategyEvaluated"), _CODE),
        "strategyEvaluated": False,
        "analysisRankingStatus": _optional_code(item, "analysisRankingStatus"),
        "analysisTopSymbol": symbol,
        "microEdgeAction": _optional_code(item, "microEdgeAction"),
        "microEdgeDecision": _optional_code(item, "microEdgeDecision"),
        "microEdgeReason": _optional_code(item, "microEdgeReason"),
        "executionStatus": _optional_code(item, "executionStatus"),
        "executionRootReasons": _safe_codes(item.get("executionRootReasons")),
        "moneyManagementStatus": _optional_code(item, "moneyManagementStatus"),
    }


def _project(payload: object, *, now: datetime) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or _contains_forbidden_key(payload):
        raise HyroObservationStateError(_CODE, 409)
    if payload.get("schemaVersion") != SCHEMA_VERSION:
        raise HyroObservationStateError("HYRO_OBSERVATION_SCHEMA_UNSUPPORTED", 409)
    if payload.get("readKind") != READ_KIND:
        raise HyroObservationStateError(_CODE, 409)
    if payload.get("notLiveObservation") is not True:
        raise HyroObservationStateError("HYRO_OBSERVATION_LIVE_CLAIM_REJECTED", 409)

    observed_at = _timestamp(payload.get("observedAt"))
    if observed_at is None:
        raise HyroObservationStateError(_CODE, 409)

    source = _mapping(payload.get("source"), _CODE)
    target = _mapping(payload.get("target"), _CODE)
    account = _mapping(payload.get("account"), _CODE)
    completeness = _mapping(account.get("completeness"), _CODE)
    universe = _mapping(payload.get("universe"), _CODE)
    market_data = _mapping(payload.get("marketData"), _CODE)
    decision = _mapping(payload.get("decisionOnly"), _CODE)
    ff = _mapping(payload.get("ffContract"), _CODE)
    readiness = _mapping(payload.get("readiness"), _CODE)
    safety = _mapping(payload.get("safety"), _CODE)

    opaque_key = _text(target.get("opaqueKey"))
    if opaque_key is None or not _TARGET_KEY.fullmatch(opaque_key):
        raise HyroObservationStateError("HYRO_OBSERVATION_TARGET_UNVERIFIED", 409)

    if _int(safety.get("mutationCallCount"), _CODE) != 0:
        raise HyroObservationStateError("HYRO_OBSERVATION_MUTATION_CLAIM_REJECTED", 409)
    if _int(safety.get("orderCallCount"), _CODE) != 0:
        raise HyroObservationStateError("HYRO_OBSERVATION_MUTATION_CLAIM_REJECTED", 409)
    if _bool(ff.get("orderAuthority"), _CODE) is not False:
        raise HyroObservationStateError("HYRO_OBSERVATION_ORDER_AUTHORITY_REJECTED", 409)
    if _bool(readiness.get("autopilotReady"), _CODE) is not False:
        raise HyroObservationStateError("HYRO_OBSERVATION_AUTOPILOT_CLAIM_REJECTED", 409)

    age_seconds = max(0, int((now - observed_at).total_seconds()))
    stale = age_seconds > MAX_STATE_AGE_SECONDS

    return {
        "schemaVersion": SCHEMA_VERSION,
        "readKind": READ_KIND,
        "notLiveObservation": True,
        "observedAt": observed_at.isoformat(),
        "ageSeconds": age_seconds,
        "stale": stale,
        "freshness": "STALE" if stale else "FRESH",
        "source": {
            "provider": _text(source.get("provider")),
            "observationVersion": _text(source.get("observationVersion")),
            "evidenceSha256": _text(source.get("evidenceSha256")),
            "planSha256": _text(source.get("planSha256")),
        },
        "target": {
            "provider": _text(target.get("provider")),
            "executionVenue": _text(target.get("executionVenue")),
            "accountScope": _text(target.get("accountScope")),
            "challengeStatus": _enum(
                target.get("challengeStatus"), _CHALLENGE_STATUSES, _CODE,
            ),
            "stagePresent": _bool(target.get("stagePresent"), _CODE),
            "stageType": _enum(target.get("stageType"), _STAGE_TYPES, _CODE),
            "identityVerified": _bool(target.get("identityVerified"), _CODE),
            "opaqueKey": opaque_key,
            "binding": "BOUND",
        },
        "safeStatus": _enum(payload.get("safeStatus"), _SAFE_STATUSES, _CODE),
        "account": {
            "complete": _bool(account.get("complete"), _CODE),
            "targetActive": _bool(account.get("targetActive"), _CODE),
            "equity": _opt_text(account.get("equity")),
            "currentLoss": _opt_text(account.get("currentLoss")),
            "violationCount": _int(account.get("violationCount"), _CODE),
            "positionCount": _int(account.get("positionCount"), _CODE),
            "openOrderCount": _int(account.get("openOrderCount"), _CODE),
            "completeness": {
                "positions": _enum(completeness.get("positions"), _COMPLETENESS_STATUSES, _CODE),
                "openOrders": _enum(completeness.get("openOrders"), _COMPLETENESS_STATUSES, _CODE),
                "conditionalOpenOrders": _enum(
                    completeness.get("conditionalOpenOrders"), _COMPLETENESS_STATUSES, _CODE,
                ),
                "flatClaim": _enum(completeness.get("flatClaim"), _COMPLETENESS_STATUSES, _CODE),
                "positionsPages": _int(completeness.get("positionsPages"), _CODE),
                "openOrdersPages": _int(completeness.get("openOrdersPages"), _CODE),
            },
        },
        "universe": {
            "accountEligibilityIsNotListing": _bool(
                universe.get("accountEligibilityIsNotListing"), _CODE,
            ),
            "symbolOmittedAccepted": _bool(universe.get("symbolOmittedAccepted"), _CODE),
            "btcPresentInProviderList": _bool(universe.get("btcPresentInProviderList"), _CODE),
            "btcPresentInRegisteredList": _bool(universe.get("btcPresentInRegisteredList"), _CODE),
            "scopeNote": _text(universe.get("scopeNote")),
            "providerScope": _scope(universe.get("providerScope")),
            "registeredScope": _scope(universe.get("registeredScope")),
        },
        "marketData": {
            "dataVenue": _text(market_data.get("dataVenue")),
            "executionVenue": _text(market_data.get("executionVenue")),
            "liveEligibility": _text(market_data.get("liveEligibility")),
            "officialReadOnlyMarketFeedConfirmed": _bool(
                market_data.get("officialReadOnlyMarketFeedConfirmed"), _CODE,
            ),
            "liveObservationProducerImplemented": _bool(
                market_data.get("liveObservationProducerImplemented"), _CODE,
            ),
            "producerKindsImplemented": list(market_data.get("producerKindsImplemented") or []),
            "snapshotTaken": _bool(market_data.get("snapshotTaken"), _CODE),
            "reason": _text(market_data.get("reason")),
        },
        "decisionOnly": {
            "status": _text(decision.get("status")),
            "reason": _text(decision.get("reason")),
            "selectionStatus": _text(decision.get("selectionStatus")),
            "orderSent": _bool(decision.get("orderSent"), _CODE),
            "signal": decision.get("signal"),
            "sizing": decision.get("sizing"),
        },
        "ffContract": {
            "atObservation": _enum(ff.get("atObservation"), _FF_AT_OBSERVATION, _CODE),
            "current": _enum(ff.get("current"), _FF_CURRENT, _CODE),
            "orderAuthority": False,
            "contractVersion": _text(ff.get("contractVersion")),
            "referenceCommit": _text(ff.get("referenceCommit")),
            "contractSha256": _text(ff.get("contractSha256")),
        },
        "readiness": {
            "autopilotReady": False,
            "liveMarketFeedConnected": _bool(readiness.get("liveMarketFeedConnected"), _CODE),
            "liveEligibility": _text(readiness.get("liveEligibility")),
            "microEdgeMM": _text(readiness.get("microEdgeMM")),
            "reason": _text(readiness.get("reason")),
        },
        "safety": {
            "productionImpact": _text(safety.get("productionImpact")),
            "mutationCallCount": 0,
            "orderCallCount": 0,
            "previewCallCount": _int(safety.get("previewCallCount"), _CODE),
            "cancelCallCount": _int(safety.get("cancelCallCount"), _CODE),
            "closeCallCount": _int(safety.get("closeCallCount"), _CODE),
            "leverageChangeCount": _int(safety.get("leverageChangeCount"), _CODE),
            "protectionCallCount": _int(safety.get("protectionCallCount"), _CODE),
            "rawPayloadStored": _bool(safety.get("rawPayloadStored"), _CODE),
        },
        "blockers": _safe_codes(payload.get("blockers")),
        "savedAnalysis": (
            _saved_analysis(payload.get("savedAnalysis"))
            if "savedAnalysis" in payload else None
        ),
        "limits": {
            key: _int(value, _CODE)
            for key, value in _mapping(payload.get("limits"), _CODE).items()
            if isinstance(key, str)
        },
    }


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise HyroObservationStateError(_CODE, 409)
        result[key] = value
    return result


class HyroObservationStateService:
    def __init__(
        self,
        *,
        directory: Path | None = None,
        clock=lambda: datetime.now(timezone.utc),
    ) -> None:
        self._directory = directory or _state_directory()
        self._clock = clock

    def _candidate_paths(self) -> list[Path]:
        try:
            candidates = [
                path for path in self._directory.glob(f"{STATE_PREFIX}*{STATE_SUFFIX}")
                if _STATE_NAME.match(path.name) and path.is_file() and not path.is_symlink()
            ]
        except OSError:
            raise HyroObservationStateError("HYRO_OBSERVATION_STATE_NOT_FOUND", 404) from None
        if not candidates:
            raise HyroObservationStateError("HYRO_OBSERVATION_STATE_NOT_FOUND", 404)
        return sorted(
            candidates,
            key=lambda path: (path.stat().st_mtime_ns, path.name),
            reverse=True,
        )

    @staticmethod
    def _read_payload(path: Path) -> dict[str, Any]:
        descriptor = None
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = None
                raw = handle.read(MAX_STATE_BYTES + 1)
        except OSError:
            raise HyroObservationStateError("HYRO_OBSERVATION_STATE_UNREADABLE", 503) from None
        finally:
            if descriptor is not None:
                os.close(descriptor)
        if len(raw) > MAX_STATE_BYTES:
            raise HyroObservationStateError("HYRO_OBSERVATION_STATE_TOO_LARGE", 409)
        try:
            return json.loads(
                raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys,
            )
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HyroObservationStateError("HYRO_OBSERVATION_STATE_INVALID", 409) from None

    @staticmethod
    def _target_key_of(payload: object) -> str | None:
        if not isinstance(payload, Mapping):
            return None
        target = payload.get("target")
        if not isinstance(target, Mapping):
            return None
        key = target.get("opaqueKey")
        return key.strip() if isinstance(key, str) and _TARGET_KEY.fullmatch(key.strip()) else None

    def latest(self, target_key: str | None = None) -> dict[str, Any]:
        expected = target_key if target_key is not None else os.environ.get(TARGET_KEY_ENV)
        if expected is not None:
            expected = expected.strip()
            if not _TARGET_KEY.fullmatch(expected):
                raise HyroObservationStateError("HYRO_OBSERVATION_TARGET_KEY_INVALID", 409)
        now = self._clock().astimezone(timezone.utc)
        candidates = self._candidate_paths()
        if expected is None:
            keyed: list[tuple[dict[str, Any], str]] = []
            for path in candidates:
                payload = self._read_payload(path)
                key = self._target_key_of(payload)
                if key is not None:
                    keyed.append((payload, key))
            if len({key for _payload, key in keyed}) > 1:
                raise HyroObservationStateError("HYRO_OBSERVATION_TARGET_AMBIGUOUS", 409)
            if keyed:
                return _project(keyed[0][0], now=now)
            raise HyroObservationStateError("HYRO_OBSERVATION_TARGET_UNVERIFIED", 409)
        for path in candidates:
            payload = self._read_payload(path)
            if self._target_key_of(payload) == expected:
                return _project(payload, now=now)
        raise HyroObservationStateError("HYRO_OBSERVATION_TARGET_NOT_FOUND", 404)
