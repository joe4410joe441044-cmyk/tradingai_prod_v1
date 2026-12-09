"""Read-only projection of an owner-generated Hyro read-only acceptance snapshot.

The saved acceptance artifact is produced by Work CC.  This module never talks
to Hyro, never mutates state, and never publishes the raw artifact.  It projects
only the safe, displayable fields an authenticated operator may see.

The projection is always labelled ``SAVED_SNAPSHOT`` / ``notLiveObservation``
and never carries execution authority, raw account identifiers, or credentials.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from typing import Any, Mapping

SNAPSHOT_DIR_ENV = "HYRO_SNAPSHOT_STATE_DIR"
SNAPSHOT_SHA256_ENV = "HYRO_SNAPSHOT_SHA256"
SNAPSHOT_TARGET_ENV = "HYRO_SNAPSHOT_TARGET_KEY"

SNAPSHOT_PREFIX = "cc_hyro_read_only_acceptance_"
SNAPSHOT_SUFFIX = ".json"
MAX_SNAPSHOT_AGE_SECONDS = 30 * 24 * 60 * 60
MAX_SNAPSHOT_BYTES = 256 * 1024

SNAPSHOT_PROJECTION_SCHEMA_VERSION = "hyro-saved-snapshot-projection/v1"
ACCEPTANCE_SCHEMA_VERSION = "cc-hyro-read-only-acceptance/v1"

_SNAPSHOT_NAME = re.compile(r"^cc_hyro_read_only_acceptance_\d{8}_\d{6}Z\.json$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_TARGET_KEY = re.compile(r"^[a-f0-9]{8,64}$")
_SAFE_CODE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")

_REQUIRED_PROVIDER = "HYROTRADER"
_ACCEPTED_READ_ONLY = "ACCEPTED_READ_ONLY"
_REQUIRED_SOURCE = "HYRO_OFFICIAL_MCP_READ_ONLY"


class HyroSavedSnapshotError(RuntimeError):
    def __init__(self, safe_code: str, status_code: int = 409) -> None:
        self.safe_code = safe_code
        self.status_code = status_code
        super().__init__(safe_code)


def _snapshot_directory() -> Path:
    override = os.environ.get(SNAPSHOT_DIR_ENV)
    if override:
        return Path(override)
    from backend.prop_trading.hyro_state_paths import hyro_state_root
    return hyro_state_root()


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


def _integer(value: object) -> int | None:
    if type(value) is not int:
        return None
    return value


def _reason_codes(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and _SAFE_CODE.fullmatch(item)]


def _require_mapping(payload: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    value = payload.get(name)
    if not isinstance(value, Mapping):
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_INVALID", 409)
    return value


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_INVALID", 409)
        result[key] = value
    return result


def _project(
    payload: object,
    *,
    artifact_sha256: str,
    now: datetime,
    maximum_age_seconds: int = MAX_SNAPSHOT_AGE_SECONDS,
) -> dict[str, Any]:
    if not isinstance(payload, Mapping):
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_INVALID", 409)
    if payload.get("acceptanceVersion") != ACCEPTANCE_SCHEMA_VERSION:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_VERSION_UNSUPPORTED", 409)
    if payload.get("source") != _REQUIRED_SOURCE:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_SOURCE_REJECTED", 409)
    if payload.get("safeStatus") != _ACCEPTED_READ_ONLY:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_NOT_READ_ONLY", 409)
    if payload.get("orderAuthority") is not False:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)

    target = _require_mapping(payload, "target")
    if target.get("provider") != _REQUIRED_PROVIDER:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_PROVIDER_MISMATCH", 409)
    if target.get("accountType") != "PROP":
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_ACCOUNT_CONTEXT_MISMATCH", 409)
    if target.get("identityVerified") is not True:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_TARGET_UNVERIFIED", 409)
    if target.get("propProgram") != _REQUIRED_PROVIDER:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_PROVIDER_MISMATCH", 409)

    safety = _require_mapping(payload, "safety")
    if safety.get("productionImpact") != "NONE":
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_PRODUCTION_IMPACT_REJECTED", 409)
    if safety.get("rawPayloadStored") is not False:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_RAW_PAYLOAD_REJECTED", 409)
    mutation_calls = 0
    for name in (
        "mutationCallCount", "orderCallCount", "previewCallCount",
        "cancelCallCount", "closeCallCount", "leverageChangeCount",
        "protectionCallCount",
    ):
        value = safety.get(name, 0)
        if type(value) is not int or value < 0:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_INVALID", 409)
        mutation_calls += value
    if mutation_calls != 0:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)

    execution = _require_mapping(payload, "executionRevalidation")
    if (
        execution.get("orderAuthority") is not False
        or execution.get("actionable") is not False
        or execution.get("requiresExecutionTimeRevalidation") is not True
    ):
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)
    if execution.get("provider") != _REQUIRED_PROVIDER:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_PROVIDER_MISMATCH", 409)
    if execution.get("selectedSymbol") is not None:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)

    selection = _require_mapping(payload, "providerSelection")
    if selection.get("provider") != _REQUIRED_PROVIDER:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_PROVIDER_MISMATCH", 409)
    if selection.get("orderAuthority") is not False:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)
    if selection.get("selectedSymbol") is not None:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)

    account = _require_mapping(payload, "account")
    completeness = _require_mapping(account, "completeness")
    equity = _text(account.get("equity"))
    current_loss = _text(account.get("currentLoss"))
    if equity is None or current_loss is None:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_METRICS_UNAVAILABLE", 409)

    universe = payload.get("universe") if isinstance(payload.get("universe"), Mapping) else {}
    market_data = payload.get("marketData") if isinstance(payload.get("marketData"), Mapping) else {}
    micro_edge = payload.get("microEdge") if isinstance(payload.get("microEdge"), Mapping) else {}
    prop = payload.get("prop") if isinstance(payload.get("prop"), Mapping) else {}

    if micro_edge.get("orderSent") is not False:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED", 409)

    observed_at = _timestamp(payload.get("generatedAtUtc"))
    if observed_at is None:
        raise HyroSavedSnapshotError("HYRO_SNAPSHOT_TIMESTAMP_INVALID", 409)
    age_seconds = max(0, int((now - observed_at).total_seconds()))
    stale = age_seconds > maximum_age_seconds

    selection_reasons = _reason_codes(selection.get("reasonCodes"))
    execution_reasons = _reason_codes(execution.get("reasons"))
    reasons = list(dict.fromkeys(selection_reasons + execution_reasons))
    universe_reasons = _reason_codes(universe.get("reasonCodes"))

    conditional_state = _text(completeness.get("conditionalOpenOrders")) or "UNKNOWN"
    conditional_known = conditional_state == "COMPLETE"

    positions_complete = _text(completeness.get("positions")) == "COMPLETE"
    orders_complete = _text(completeness.get("openOrders")) == "COMPLETE"

    projection: dict[str, Any] = {
        "schemaVersion": SNAPSHOT_PROJECTION_SCHEMA_VERSION,
        "dataSource": "SAVED_SNAPSHOT",
        "notLiveObservation": True,
        "snapshotSha256": artifact_sha256,
        "observedAtUtc": observed_at.isoformat(),
        "provider": _REQUIRED_PROVIDER,
        "providerLabel": "HyroTrader",
        "accountContext": {
            "accountType": _text(target.get("accountType")) or "UNKNOWN",
            "accountScope": _text(target.get("accountScope")) or "UNKNOWN",
            "propProgram": _text(target.get("propProgram")) or "UNKNOWN",
            "propPhase": _text(target.get("propPhase")) or "UNKNOWN",
            "challengeStatus": _text(target.get("challengeStatus")) or "UNKNOWN",
            "stageType": _text(target.get("stageType")) or "UNKNOWN",
            "stagePresent": target.get("stagePresent") is True,
            "executionMode": _text(target.get("executionMode")) or "UNKNOWN",
            "executionVenue": _text(target.get("executionVenue")) or "UNKNOWN",
            "officialReadVenue": _text(target.get("officialReadVenue")) or "UNKNOWN",
            "identityVerified": target.get("identityVerified") is True,
        },
        "freshness": {
            "className": "HISTORICAL_SNAPSHOT",
            "notLiveObservation": True,
            "status": "STALE" if stale else "HISTORICAL_FRESH",
            "ageSeconds": age_seconds,
            "maximumAgeSeconds": maximum_age_seconds,
            "stale": stale,
        },
        "stageMetrics": {
            "available": True,
            "authority": "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
            "equity": {"value": equity, "currency": "USDT", "currencyAuthority": "HYROTRADER_PROP_PROGRAM"},
            "currentLoss": {"value": current_loss, "currency": "USDT", "currencyAuthority": "HYROTRADER_PROP_PROGRAM"},
            "violations": _integer(account.get("violationCount")),
            "positionsCount": _integer(account.get("positionCount")),
            "openOrdersCount": _integer(account.get("openOrderCount")),
        },
        "completeness": {
            "account": account.get("complete") is True,
            "positions": "COMPLETE" if positions_complete else "UNKNOWN",
            "positionsPages": _integer(completeness.get("positionsPages")),
            "openOrders": "COMPLETE" if orders_complete else "UNKNOWN",
            "openOrdersPages": _integer(completeness.get("openOrdersPages")),
            "conditionalOpenOrders": "COMPLETE" if conditional_known else "UNKNOWN",
            "conditionalOpenOrdersSource": conditional_state,
            "flatClaim": _text(completeness.get("flatClaim")) or "UNKNOWN",
            "universe": _text(universe.get("completeness")) or "UNKNOWN",
            "universeStatus": _text(universe.get("status")) or "UNKNOWN",
            "universeInstrumentCount": _integer(universe.get("instrumentCount")),
            "universeAccountVerified": universe.get("accountVerified") is True,
            "accountInstrumentAuthority": "UNAVAILABLE",
            "propRuleAuthority": "UNAVAILABLE",
            "marketDataAuthority": "UNAVAILABLE",
            "instrumentMetadataAuthority": "PARTIAL",
        },
        "unavailableFields": [
            "conditionalOpenOrders",
            "universeCompleteness",
            "accountInstrumentAuthority",
            "propRuleAuthority",
            "marketDataAuthority",
            "liquidityStatus",
            "selectedSymbol",
            "executionActionability",
        ],
        "marketSelection": {
            "status": _text(selection.get("status")) or "UNAVAILABLE",
            "selectionStatus": _text(selection.get("status")) or "UNAVAILABLE",
            "stage": _text(selection.get("stage")) or "UNKNOWN",
            "selectedSymbol": None,
            "universeCompleteness": _text(selection.get("completeness")) or "UNKNOWN",
            "universeStatus": _text(universe.get("status")) or "UNKNOWN",
            "universeInstrumentCount": _integer(universe.get("instrumentCount")),
            "universeCountIsVerifiedEmpty": False,
            "accountInstrumentAuthority": "UNAVAILABLE",
            "accountInstrumentReasons": universe_reasons,
            "propRuleAuthority": "UNAVAILABLE",
            "propRuleReason": _text(prop.get("reason")) or "PROP_RULE_AUTHORITY_UNAVAILABLE",
            "marketDataSource": _text(market_data.get("dataVenue")) or "UNKNOWN",
            "marketDataAvailable": market_data.get("available") is True,
            "marketDataAuthority": "UNAVAILABLE",
            "marketDataReason": _text(market_data.get("reason")) or "MARKET_DATA_SOURCE_UNAVAILABLE",
            "marketDataCompatibility": _text(market_data.get("compatibilityStatus")) or "UNKNOWN",
            "liquidityStatus": "NOT_EVALUATED",
            "mmEntryLocked": "MM_ENTRY_LOCKED" in reasons,
            "orderAuthority": False,
            "executionAuthority": "NONE",
            "requiresExecutionTimeRevalidation": True,
            "fallbackApplied": selection.get("fallbackApplied") is True,
            "microEdgeStatus": _text(micro_edge.get("status")) or "UNAVAILABLE",
            "microEdgeOrderSent": False,
            "reasons": reasons,
        },
        "safety": {
            "orderAuthority": False,
            "executionAuthority": "NONE",
            "mutationCallCount": 0,
            "orderCallCount": 0,
            "productionImpact": "NONE",
            "notLiveObservation": True,
        },
    }
    return projection


def _sha256(payload_bytes: bytes) -> str:
    return hashlib.sha256(payload_bytes).hexdigest()


class HyroSavedSnapshotService:
    def __init__(
        self,
        *,
        directory: Path | None = None,
        clock=lambda: datetime.now(timezone.utc),
    ) -> None:
        self._directory = directory or _snapshot_directory()
        self._clock = clock

    def _candidate_paths(self) -> list[Path]:
        try:
            candidates = [
                path for path in self._directory.glob(f"{SNAPSHOT_PREFIX}*{SNAPSHOT_SUFFIX}")
                if _SNAPSHOT_NAME.match(path.name) and path.is_file() and not path.is_symlink()
            ]
        except OSError:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_NOT_FOUND", 404) from None
        if not candidates:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_NOT_FOUND", 404)
        return sorted(
            candidates,
            key=lambda path: (path.stat().st_mtime_ns, path.name),
            reverse=True,
        )

    @staticmethod
    def _read_bytes(path: Path) -> bytes:
        descriptor = None
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = None
                raw = handle.read(MAX_SNAPSHOT_BYTES + 1)
        except OSError:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_UNREADABLE", 503) from None
        finally:
            if descriptor is not None:
                os.close(descriptor)
        if len(raw) > MAX_SNAPSHOT_BYTES:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_TOO_LARGE", 409)
        return raw

    @staticmethod
    def _target_key(payload: object) -> str | None:
        if not isinstance(payload, Mapping):
            return None
        target = payload.get("target")
        if not isinstance(target, Mapping):
            return None
        key = target.get("trialFingerprint")
        if isinstance(key, str) and _TARGET_KEY.fullmatch(key.strip()):
            return key.strip()
        return None

    def latest(self, target_key: str | None = None, expected_sha256: str | None = None) -> dict[str, Any]:
        expected_target = target_key if target_key is not None else os.environ.get(SNAPSHOT_TARGET_ENV)
        if expected_target is not None:
            expected_target = expected_target.strip()
            if not _TARGET_KEY.fullmatch(expected_target):
                raise HyroSavedSnapshotError("HYRO_SNAPSHOT_TARGET_KEY_INVALID", 409)
        expected_hash = expected_sha256 if expected_sha256 is not None else os.environ.get(SNAPSHOT_SHA256_ENV)
        if expected_hash is not None:
            expected_hash = expected_hash.strip().lower()
            if not _SHA256.fullmatch(expected_hash):
                raise HyroSavedSnapshotError("HYRO_SNAPSHOT_SHA256_INVALID", 409)

        now = self._clock().astimezone(timezone.utc)
        candidates = self._candidate_paths()
        matched: tuple[dict[str, Any], str] | None = None
        for path in candidates:
            raw = self._read_bytes(path)
            try:
                payload = json.loads(
                    raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys,
                )
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise HyroSavedSnapshotError("HYRO_SNAPSHOT_INVALID", 409) from None
            if expected_target is not None and self._target_key(payload) != expected_target:
                continue
            matched = (payload, _sha256(raw))
            break
        if matched is None:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_TARGET_MISMATCH", 409)

        payload, artifact_sha256 = matched
        if expected_hash is not None and artifact_sha256 != expected_hash:
            raise HyroSavedSnapshotError("HYRO_SNAPSHOT_INTEGRITY_MISMATCH", 409)
        return _project(
            payload,
            artifact_sha256=artifact_sha256,
            now=now,
        )
