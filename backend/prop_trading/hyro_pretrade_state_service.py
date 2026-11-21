"""Read-only projection of the owner-generated Hyro pretrade state file.

The owner-interactive read/preview runner writes a value-free JSON projection
to ``tmp/chatgpt_reviews``.  The browser never talks to Hyro directly; it can
only read the latest validated projection through the authenticated API.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any, Mapping

STATE_DIR_ENV = "HYRO_PRETRADE_STATE_DIR"
STATE_PREFIX = "cc_hyro_pretrade_"
STATE_SUFFIX = ".json"
MAX_STATE_AGE_SECONDS = 300
MAX_STATE_BYTES = 64 * 1024

_STATE_NAME = re.compile(r"^cc_hyro_pretrade_\d{8}_\d{6}Z\.json$")
_FORBIDDEN_KEY = re.compile(
    r"token|secret|credential|authorization|publicid|trialid|accountid",
    re.IGNORECASE,
)
_ACCEPTED_STATES = {"READY", "READY_SAMPLE", "PARTIAL", "BLOCKED"}
_READ_STATUSES = {"SUCCESS", "PARTIAL", "FAILED"}
_EXPIRY_STATUSES = {"CONFIRMED", "UNCONFIRMED", "EXPIRED", "OPERATOR_INPUT"}
_EXPIRY_SOURCES = {"OFFICIAL", "OPERATOR_INPUT", "UNKNOWN"}
_CONTAINMENT_FIELDS = (
    "lossMonitoringThreshold", "monitoringDeadline", "cancel", "close", "fill",
)
_DIAGNOSTIC_ITEMS = frozenset(
    {"challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview"}
)
_DIAGNOSTIC_STAGES = _DIAGNOSTIC_ITEMS | {"inventory", "NONE"}
_CLASSIFICATION_CATEGORIES = frozenset(
    {
        "AUTH_SCOPE", "INVALID_ARGUMENT", "ACCOUNT_OR_STAGE",
        "PROVIDER_UNAVAILABLE", "RATE_LIMIT", "UNKNOWN",
    }
)
_CLASSIFICATION_CONFIDENCES = frozenset({"HIGH", "MEDIUM", "LOW", "NONE"})
_SAFE_FAILURE_CODE = re.compile(r"^HYRO_[A-Z0-9_]{1,64}$")
_SAFE_EVIDENCE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _safe_read_diagnostics(value: object) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    result: dict[str, Any] = {}
    stage = value.get("failureStage")
    if isinstance(stage, str) and stage in _DIAGNOSTIC_STAGES:
        result["failureStage"] = stage
    inventory = value.get("inventoryVerified")
    if isinstance(inventory, bool):
        result["inventoryVerified"] = inventory
    items = value.get("itemsObtained")
    if isinstance(items, list):
        result["itemsObtained"] = [
            item for item in items if isinstance(item, str) and item in _DIAGNOSTIC_ITEMS
        ]
    codes = value.get("failureCodes")
    if isinstance(codes, Mapping):
        result["failureCodes"] = {
            name: code for name, code in codes.items()
            if isinstance(name, str)
            and name in _DIAGNOSTIC_ITEMS
            and isinstance(code, str)
            and _SAFE_FAILURE_CODE.fullmatch(code)
        }
    classifications = value.get("errorClassifications")
    if isinstance(classifications, Mapping):
        clean: dict[str, Any] = {}
        for name, classification in classifications.items():
            if not isinstance(name, str) or name not in _DIAGNOSTIC_ITEMS:
                continue
            if not isinstance(classification, Mapping):
                continue
            category = classification.get("category")
            confidence = classification.get("confidence")
            evidence = classification.get("evidence")
            if category not in _CLASSIFICATION_CATEGORIES:
                continue
            if confidence not in _CLASSIFICATION_CONFIDENCES:
                continue
            if not isinstance(evidence, list) or not all(
                isinstance(item, str) and _SAFE_EVIDENCE.fullmatch(item)
                for item in evidence
            ):
                continue
            entry: dict[str, Any] = {
                "category": category,
                "confidence": confidence,
                "evidence": list(evidence),
            }
            for key in ("jsonrpcCode", "httpStatus"):
                number = classification.get(key)
                if type(number) is int:
                    entry[key] = number
            clean[name] = entry
        if clean:
            result["errorClassifications"] = clean
    return result or None


class HyroPretradeStateError(RuntimeError):
    def __init__(self, safe_code: str, status_code: int = 503) -> None:
        self.safe_code = safe_code
        self.status_code = status_code
        super().__init__(safe_code)


def _state_directory() -> Path:
    override = os.environ.get(STATE_DIR_ENV)
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "tmp" / "chatgpt_reviews"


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


def _project(payload: object, *, now: datetime) -> dict[str, Any]:
    if not isinstance(payload, Mapping) or _contains_forbidden_key(payload):
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)
    state = payload.get("state")
    if state not in _ACCEPTED_STATES:
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_NOT_READY", 409)
    if payload.get("mutationCalls", 0) != 0 or payload.get("orderCalls", 0) != 0:
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)

    source = _text(payload.get("source"))
    observed_at = _timestamp(payload.get("observedAt"))
    target = payload.get("target")
    order = payload.get("order")
    containment = payload.get("containment")
    blockers = payload.get("blockers")
    if (
        source is None
        or observed_at is None
        or not isinstance(target, Mapping)
        or not isinstance(order, Mapping)
        or not isinstance(containment, Mapping)
        or not isinstance(blockers, list)
        or not all(isinstance(item, str) for item in blockers)
    ):
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)

    account = _text(target.get("account"))
    stage = _text(target.get("stage"))
    expiry = _timestamp(target.get("expiry"))
    if account is None:
        account = "UNKNOWN"
    if stage is None:
        stage = "UNKNOWN"
    if not isinstance(target.get("accountVerified"), bool):
        raise HyroPretradeStateError("HYRO_PRETRADE_TARGET_UNVERIFIED", 409)

    default_read_status = (
        "SUCCESS" if state in {"READY", "READY_SAMPLE"}
        else "PARTIAL" if state == "PARTIAL"
        else "FAILED"
    )
    read_status = _text(payload.get("readStatus")) or default_read_status
    if read_status not in _READ_STATUSES:
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)

    expiry_status = _text(target.get("expiryStatus"))
    if expiry_status is None:
        expiry_status = (
            "EXPIRED" if expiry is not None and expiry <= now
            else "CONFIRMED" if expiry is not None
            else "UNCONFIRMED"
        )
    if expiry_status not in _EXPIRY_STATUSES:
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)

    expiry_source = _text(target.get("expirySource"))
    if expiry_source is None:
        expiry_source = "UNKNOWN" if expiry is None else "OPERATOR_INPUT"
    if expiry_source not in _EXPIRY_SOURCES:
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)

    if (
        order.get("symbol") != "BTCUSDT"
        or order.get("side") != "BUY"
        or order.get("type") != "MARKET"
        or str(order.get("leverage")) != "1x"
        or order.get("maximumSubmissions") != 1
    ):
        raise HyroPretradeStateError("HYRO_PRETRADE_ORDER_OUT_OF_SCOPE", 409)
    if any(
        order.get(name) is not None and _text(order.get(name)) is None
        for name in ("quantity", "estimatedNotional")
    ):
        raise HyroPretradeStateError("HYRO_PRETRADE_ORDER_OUT_OF_SCOPE", 409)

    if any(_text(containment.get(name)) is None for name in _CONTAINMENT_FIELDS):
        raise HyroPretradeStateError("HYRO_PRETRADE_CONTAINMENT_INCOMPLETE", 409)

    if str(payload.get("orderAuthority") or "BLOCKED") != "BLOCKED":
        raise HyroPretradeStateError("HYRO_PRETRADE_ORDER_OUT_OF_SCOPE", 409)
    individual = payload.get("individualBlockers", {})
    if (
        not isinstance(individual, Mapping)
        or not all(
            isinstance(key, str) and isinstance(value, str)
            for key, value in individual.items()
        )
    ):
        raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)
    read = payload.get("read")
    read_projection = dict(read) if isinstance(read, Mapping) else {}

    age_seconds = max(0, int((now - observed_at).total_seconds()))
    return {
        "state": state,
        "readStatus": read_status,
        "source": source,
        "observedAt": observed_at.isoformat(),
        "ageSeconds": age_seconds,
        "stale": age_seconds > MAX_STATE_AGE_SECONDS,
        "target": {
            "account": account,
            "accountVerified": target.get("accountVerified"),
            "stage": stage,
            "expiry": expiry.isoformat() if expiry is not None else None,
            "expiryStatus": expiry_status,
            "expirySource": expiry_source,
        },
        "read": read_projection,
        "readDiagnostics": _safe_read_diagnostics(payload.get("readDiagnostics")),
        "order": {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "leverage": "1x",
            "quantity": _text(order.get("quantity")),
            "quantityBasis": _text(order.get("quantityBasis")) or "UNKNOWN",
            "estimatedNotional": _text(order.get("estimatedNotional")),
            "notionalCap": _text(order.get("notionalCap")) or "100 USDT (MARKET price movement not guaranteed)",
            "maximumSubmissions": 1,
            "referencePrice": _text(order.get("referencePrice")) or "UNKNOWN",
            "priceSource": _text(order.get("priceSource")) or "UNKNOWN",
            "priceObservedAt": _text(order.get("priceObservedAt")) or (observed_at.isoformat() if observed_at else "UNKNOWN"),
            "initialMargin": _text(order.get("initialMargin")) or "UNKNOWN",
            "allInCost": _text(order.get("allInCost")) or "UNKNOWN",
            "instrumentConstraints": _text(order.get("instrumentConstraints")) or "PREFLIGHT_CONFIRMED_UNKNOWN_FIELDS",
        },
        "containment": {
            **{name: _text(containment.get(name)) for name in _CONTAINMENT_FIELDS},
            "stop": _text(containment.get("stop")) or "place直後に新規entryを遮断。取消・決済の代用ではない",
        },
        "orderAuthority": "BLOCKED",
        "blockers": list(blockers),
        "individualBlockers": dict(individual),
        "toolCalls": _text(payload.get("toolCalls")) or "READ_OR_PREVIEW_ONLY",
        "mutationCalls": 0,
        "orderCalls": 0,
    }


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409)
        result[key] = value
    return result


class HyroPretradeStateService:
    def __init__(
        self,
        *,
        directory: Path | None = None,
        clock=lambda: datetime.now(timezone.utc),
    ) -> None:
        self._directory = directory or _state_directory()
        self._clock = clock

    def _latest_path(self) -> Path:
        try:
            candidates = [
                path for path in self._directory.glob(f"{STATE_PREFIX}*{STATE_SUFFIX}")
                if _STATE_NAME.match(path.name) and path.is_file() and not path.is_symlink()
            ]
        except OSError:
            raise HyroPretradeStateError("HYRO_PRETRADE_STATE_NOT_FOUND", 404) from None
        if not candidates:
            raise HyroPretradeStateError("HYRO_PRETRADE_STATE_NOT_FOUND", 404)
        return max(candidates, key=lambda path: (path.stat().st_mtime_ns, path.name))

    def latest(self) -> dict[str, Any]:
        path = self._latest_path()
        descriptor = None
        try:
            descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = None
                raw = handle.read(MAX_STATE_BYTES + 1)
        except OSError:
            raise HyroPretradeStateError("HYRO_PRETRADE_STATE_UNREADABLE", 503) from None
        finally:
            if descriptor is not None:
                os.close(descriptor)
        if len(raw) > MAX_STATE_BYTES:
            raise HyroPretradeStateError("HYRO_PRETRADE_STATE_TOO_LARGE", 409)
        try:
            payload = json.loads(raw.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys)
        except (UnicodeDecodeError, json.JSONDecodeError):
            raise HyroPretradeStateError("HYRO_PRETRADE_STATE_INVALID", 409) from None
        return _project(payload, now=self._clock().astimezone(timezone.utc))
