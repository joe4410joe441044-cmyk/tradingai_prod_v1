"""One-shot, fail-closed Hyro Free Trial acceptance coordinator.

The coordinator owns preflight and containment.  The sole entry submission is
delegated to a normal BOT-manager driver; cleanup uses the official risk-
reducing MCP tools and never retries an ambiguous mutation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Callable, Mapping, Protocol

from backend.execution.hyro_read_payload import instrument_constraints as _instrument_constraints
from backend.execution.hyro_read_payload import next_cursor as _payload_next_cursor
from backend.execution.hyro_read_payload import rows as _payload_rows


SYMBOL = "BTCUSDT"
NOTIONAL_CAP = Decimal("100")
LOSS_CONTAINMENT_THRESHOLD = Decimal("25")
MAX_MONITOR_SECONDS = 30
LOCK_PATH = Path("/tmp/tradingai_cc_hyro_bounded_trial.lock")

# A non-reversible, stable per-target binding key.  The raw Trial public ID and
# token never leave the owner-run process; only this salted digest may be stored
# in a state projection or selected by an isolated UI.
TARGET_BINDING_SALT = "TRADINGAI_HYRO_TARGET_V1:"
TARGET_BINDING_KEY = re.compile(r"^[a-f0-9]{16,64}$")

# The account binding identifies the Trial account.  The execution id identifies
# exactly one approved cycle.  They are deliberately independent: the current
# FREE Trial may be reused for a new cycle only with a new, explicitly approved
# execution id while the old journals stay untouched.
EXECUTION_ID_PATTERN = re.compile(r"^hyro-exec-[a-z0-9][a-z0-9-]{7,63}$")


def validate_execution_id(execution_id: object) -> str:
    if not isinstance(execution_id, str) or not EXECUTION_ID_PATTERN.fullmatch(execution_id):
        raise BoundedTrialError("HYRO_EXECUTION_ID_INVALID")
    return execution_id


def target_binding_key(trial_public_id: str) -> str:
    if not isinstance(trial_public_id, str) or not trial_public_id:
        raise BoundedTrialError("HYRO_TARGET_BINDING_INPUT_INVALID")
    digest = hashlib.sha256(
        (TARGET_BINDING_SALT + trial_public_id).encode("utf-8")
    ).hexdigest()
    return digest[:32]


class BoundedTrialError(RuntimeError):
    def __init__(self, safe_code: str, *, detail: Mapping[str, Any] | None = None) -> None:
        self.safe_code = safe_code
        self.detail = dict(detail) if isinstance(detail, Mapping) else None
        super().__init__(safe_code)


class ToolTransport(Protocol):
    def initialize_and_list_tools(self): ...
    def call_tool_object(self, name: str, arguments: Mapping[str, Any]): ...


class BotOrderDriver(Protocol):
    def submit_one_buy_market(
        self, *, quantity: Decimal, reference_price: Decimal,
        client_order_id: str | None = None,
    ) -> Mapping[str, Any]: ...
    def stop_new_entries(self) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class InstrumentGate:
    quantity: Decimal
    reference_price: Decimal
    notional: Decimal
    # Provider-reported values stay ``None`` when the provider did not return
    # them; they are never zero-filled.  ``notional_basis`` distinguishes a
    # provider-approved notional from a local ``qty * referencePrice`` estimate.
    initial_margin: Decimal | None
    all_in_cost: Decimal | None
    notional_basis: str = "UNKNOWN"


@dataclass(frozen=True)
class Preflight:
    stage_public_id: str
    baseline_loss: Decimal
    instrument: InstrumentGate


@dataclass(frozen=True)
class ReadSnapshot:
    stage_id: str | None
    loss: Decimal | None
    instrument_gate: InstrumentGate | None
    official_expiry: datetime | None
    identity_verified: bool
    data: Mapping[str, Any]
    blockers: Mapping[str, str]
    reasons: tuple[str, ...]
    error_classifications: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    details: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    target_key: str | None = None


@dataclass(frozen=True)
class ValidityAssessment:
    """Official-response eligibility derived without any manual expiry input.

    ``status`` is PASS only when the target, current stage, live challenge
    status, risk metrics and instrument constraints are all confirmed.  An
    unknown official expiry is *not* a blocking reason by itself.  An official
    expiry that is present and in the past is an additional block.
    """

    status: str
    target_matches: bool
    challenge_active: bool
    stage_confirmed: bool
    risk_confirmed: bool
    instrument_confirmed: bool
    positions_complete: bool
    orders_complete: bool
    expiry_status: str
    expiry: datetime | None
    hard_reasons: tuple[str, ...]
    unknown_reasons: tuple[str, ...]

    @property
    def reasons(self) -> tuple[str, ...]:
        return self.hard_reasons + self.unknown_reasons


_EXPLICIT_INELIGIBLE_STATES = frozenset(
    {
        "halted", "stopped", "disqualified", "failed", "expired", "passed",
        "cancelled", "canceled", "suspended", "violated",
    }
)
_CONFIRMED_STAGE_TYPES = frozenset({"EVALUATION", "FUNDED"})


def _mapping(value: object) -> Mapping[str, Any] | None:
    return value if isinstance(value, Mapping) else None


def assess_validity(snapshot: ReadSnapshot, now: datetime) -> ValidityAssessment:
    """Fail-closed eligibility from confirmed official fields only."""

    data = snapshot.data
    challenge = _mapping(data.get("challenge")) or {}
    stage = _mapping(data.get("stage")) or {}
    metrics = _mapping(data.get("metrics"))
    instrument = _mapping(data.get("instrument"))
    completeness = _mapping(data.get("completeness")) or {}
    positions = _mapping(completeness.get("positions")) or {}
    orders = _mapping(completeness.get("openOrders")) or {}

    status = str(challenge.get("status") or "").strip().lower()
    challenge_active = status == "active"
    stage_type = str(stage.get("type") or "").strip().upper()
    stage_confirmed = stage_type in _CONFIRMED_STAGE_TYPES
    risk_confirmed = bool(
        isinstance(metrics, Mapping)
        and metrics.get("currentLoss") is not None
        and metrics.get("currentDrawdown") is not None
        and metrics.get("violationCount") is not None
    )
    instrument_confirmed = bool(
        isinstance(instrument, Mapping)
        and instrument.get("symbol") == SYMBOL
        and not instrument.get("missingFields")
        and instrument.get("qtyStep") is not None
        and instrument.get("minOrderQty") is not None
        and instrument.get("maxMarketOrderQty") is not None
        and instrument.get("minNotional") is not None
    )
    positions_complete = positions.get("retrieval") == "CONFIRMED"
    orders_complete = (
        orders.get("retrieval") == "CONFIRMED"
        and orders.get("conditional") == "CONFIRMED"
    )

    hard: list[str] = []
    unknown: list[str] = []
    if not snapshot.identity_verified:
        hard.append("HYRO_TARGET_ID_MISMATCH")
    if not challenge_active:
        if status in _EXPLICIT_INELIGIBLE_STATES:
            hard.append("HYRO_TRIAL_NOT_ELIGIBLE")
        else:
            unknown.append("HYRO_TRIAL_STATUS_UNCONFIRMED")
    if not stage_confirmed:
        if stage_type and stage_type not in _CONFIRMED_STAGE_TYPES:
            hard.append("HYRO_STAGE_TYPE_NOT_ELIGIBLE")
        else:
            unknown.append("HYRO_STAGE_UNCONFIRMED")
    if not risk_confirmed:
        unknown.append("HYRO_RISK_UNCONFIRMED")
    if not instrument_confirmed:
        unknown.append("HYRO_INSTRUMENT_UNCONFIRMED")
    if not positions_complete:
        unknown.append("HYRO_POSITIONS_UNCONFIRMED")
    if not orders_complete:
        unknown.append("HYRO_OPEN_ORDERS_UNCONFIRMED")

    expiry = snapshot.official_expiry
    if expiry is None:
        expiry_status = "UNCONFIRMED"
    elif expiry <= now:
        expiry_status = "EXPIRED"
        hard.append("HYRO_TRIAL_EXPIRED")
    else:
        expiry_status = "CONFIRMED"

    return ValidityAssessment(
        status="PASS" if not hard and not unknown else "BLOCKED",
        target_matches=snapshot.identity_verified,
        challenge_active=challenge_active,
        stage_confirmed=stage_confirmed,
        risk_confirmed=risk_confirmed,
        instrument_confirmed=instrument_confirmed,
        positions_complete=positions_complete,
        orders_complete=orders_complete,
        expiry_status=expiry_status,
        expiry=expiry,
        hard_reasons=tuple(dict.fromkeys(hard)),
        unknown_reasons=tuple(dict.fromkeys(unknown)),
    )


_SAFE_REASON_CODE = re.compile(r"^HYRO_[A-Z0-9_]{1,64}$")
_SAFE_CLASSIFICATION_CATEGORIES = frozenset(
    {
        "AUTH_SCOPE", "INVALID_ARGUMENT", "ACCOUNT_OR_STAGE",
        "PROVIDER_UNAVAILABLE", "RATE_LIMIT", "UNKNOWN",
    }
)
_SAFE_CLASSIFICATION_CONFIDENCES = frozenset({"HIGH", "MEDIUM", "LOW", "NONE"})
_SAFE_CLASSIFICATION_EVIDENCE = re.compile(r"^[A-Z][A-Z0-9_]{0,63}$")


def _reason_code(exc: Exception, fallback: str) -> str:
    code = getattr(exc, "safe_code", None)
    if isinstance(code, str) and _SAFE_REASON_CODE.fullmatch(code):
        return code
    return fallback


def _safe_error_classification(value: object) -> dict[str, Any] | None:
    as_safe_dict = getattr(value, "as_safe_dict", None)
    if not callable(as_safe_dict):
        return None
    try:
        safe = as_safe_dict()
    except Exception:
        return None
    if not isinstance(safe, Mapping):
        return None
    category = safe.get("category")
    confidence = safe.get("confidence")
    evidence = safe.get("evidence")
    if category not in _SAFE_CLASSIFICATION_CATEGORIES:
        return None
    if confidence not in _SAFE_CLASSIFICATION_CONFIDENCES:
        return None
    if not isinstance(evidence, list) or not all(
        isinstance(item, str) and _SAFE_CLASSIFICATION_EVIDENCE.fullmatch(item)
        for item in evidence
    ):
        return None
    result: dict[str, Any] = {
        "category": category,
        "confidence": confidence,
        "evidence": tuple(evidence),
    }
    jsonrpc_code = safe.get("jsonrpcCode")
    if type(jsonrpc_code) is int:
        result["jsonrpcCode"] = jsonrpc_code
    http_status = safe.get("httpStatus")
    if type(http_status) is int:
        result["httpStatus"] = http_status
    return result


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _rows(payload: Mapping[str, Any]) -> list[Mapping[str, Any]] | None:
    return _payload_rows(payload)


def _one_of(payload: Mapping[str, Any], names: tuple[str, ...]) -> Decimal | None:
    for name in names:
        value = _decimal(payload.get(name))
        if value is not None:
            return value
    return None


CONFIRMED_OFFICIAL_EXPIRY_FIELDS: tuple[str, ...] = ()


def _text_value(value: object) -> str | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (str, int, float, Decimal)):
        return str(value)
    return None


def _row_text(row: Mapping[str, Any], names: tuple[str, ...]) -> str | None:
    for name in names:
        text = _text_value(row.get(name))
        if text is not None:
            return text
    return None


def _official_expiry(payload: Mapping[str, Any]) -> datetime | None:
    for name in CONFIRMED_OFFICIAL_EXPIRY_FIELDS:
        value = payload.get(name)
        if not isinstance(value, str):
            continue
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            continue
        if parsed.tzinfo is not None:
            return parsed.astimezone(timezone.utc)
    return None


def _safe_challenge(payload: Mapping[str, Any]) -> dict[str, Any]:
    stage = payload.get("currentStage")
    return {
        "status": _text_value(payload.get("status")),
        "stageType": _text_value(stage.get("type")) if isinstance(stage, Mapping) else None,
    }


def _safe_stage(stage: Mapping[str, Any]) -> dict[str, Any]:
    return {"type": _text_value(stage.get("type"))}


def _safe_metrics(payload: Mapping[str, Any]) -> dict[str, Any]:
    equity = payload.get("equityMetrics")
    result: dict[str, Any] = {}
    if isinstance(equity, Mapping):
        for name in (
            "currentDrawdown", "currentLoss", "equity", "balance",
            "currentEquity", "accountBalance",
        ):
            value = _decimal(equity.get(name))
            if value is not None:
                result[name] = str(value)
    violations = payload.get("violations")
    if isinstance(violations, list):
        result["violationCount"] = len(violations)
    return result


def _safe_positions(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "symbol": _text_value(row.get("symbol")),
            "size": _text_value(row.get("size")),
            "positionIdx": _text_value(row.get("positionIdx")),
            "leverage": _text_value(row.get("leverage")),
        }
        for row in rows
    ]


def _safe_open_orders(rows: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{"symbol": _text_value(row.get("symbol"))} for row in rows]


def _safe_instrument(instrument: Mapping[str, Any]) -> dict[str, Any]:
    constraints = _instrument_constraints(instrument)
    result: dict[str, Any] = {
        "symbol": _text_value(instrument.get("symbol")),
        "contractType": _text_value(instrument.get("contractType")),
        "status": _text_value(instrument.get("status")),
        "quantityUnit": "BASE_ASSET",
        "notionalUnit": "QUOTE_ASSET",
        "priceUnit": "QUOTE_PER_BASE_ASSET",
    }
    values = (
        ("qtyStep", constraints.qty_step),
        ("minOrderQty", constraints.min_order_qty),
        ("maxOrderQty", constraints.max_order_qty),
        ("maxMarketOrderQty", constraints.max_market_order_qty),
        ("minNotional", constraints.min_notional),
        ("tickSize", constraints.tick_size),
    )
    for name, value in values:
        if value is not None:
            result[name] = str(value)
    missing = list(constraints.missing_fields)
    if missing:
        result["missingFields"] = missing
    return result


def _safe_preview(preview: Mapping[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    values = (
        ("referencePrice", _one_of(preview, ("estimatedFillPrice", "fillPrice", "price", "markPrice"))),
        ("estimatedNotional", _one_of(preview, ("notional", "orderNotional", "value"))),
        ("initialMargin", _one_of(preview, ("initialMargin", "margin"))),
        ("allInCost", _one_of(preview, ("allInCost", "feesAndSlippage", "estimatedCost"))),
    )
    for name, value in values:
        if value is not None:
            result[name] = str(value)
    return result


class OwnerRunLock:
    def __init__(self, path: Path = LOCK_PATH) -> None:
        self.path = path
        self._handle = None

    def __enter__(self):
        old_umask = os.umask(0o077)
        try:
            self._handle = self.path.open("a+", encoding="utf-8")
        finally:
            os.umask(old_umask)
        try:
            fcntl.flock(self._handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self._handle.close()
            self._handle = None
            raise BoundedTrialError("HYRO_BOUNDED_RUN_ALREADY_ACTIVE") from None
        return self

    def __exit__(self, *_exc):
        if self._handle is not None:
            fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
            self._handle.close()


ATTEMPT_JOURNAL_VERSION = 1

# Safe, non-secret failure stages.  They distinguish an abort before any send
# intent from a send that was started but whose provider response was never
# observed, so an operator never has to guess whether a rerun could duplicate an
# order.
FAILURE_STAGE_PRE_SEND = "PRE_SEND"
FAILURE_STAGE_SEND_ATTEMPTED_UNKNOWN = "SEND_ATTEMPTED_OUTCOME_UNKNOWN"
FAILURE_STAGE_POST_RESPONSE = "POST_RESPONSE"
FAILURE_STAGE_COMPLETE = "COMPLETE"

SEND_ATTEMPT_NOT_STARTED = "NOT_STARTED"
SEND_ATTEMPT_PREVIOUS_RECORDED = "PREVIOUS_ATTEMPT_RECORDED"
SEND_ATTEMPT_SEND_STARTED = "SEND_STARTED"
SEND_ATTEMPT_OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
SEND_ATTEMPT_RESULT_RECORDED = "RESULT_RECORDED"

# Explicit single-cycle lifecycle.  Each value is durable evidence; an
# acknowledgement is never promoted to a fill, and a read is never promoted to
# an order acceptance.
LIFECYCLE_PREFLIGHT = "PREFLIGHT"
LIFECYCLE_ENTRY_SEND_STARTED = "ENTRY_SEND_STARTED"
LIFECYCLE_ENTRY_ACKNOWLEDGED = "ENTRY_ACKNOWLEDGED"
LIFECYCLE_ENTRY_REJECTED = "ENTRY_REJECTED"
LIFECYCLE_ENTRY_OUTCOME_UNKNOWN = "ENTRY_OUTCOME_UNKNOWN"
LIFECYCLE_POSITION_OBSERVED = "POSITION_OBSERVED"
LIFECYCLE_CLOSE_SEND_STARTED = "CLOSE_SEND_STARTED"
LIFECYCLE_CLOSE_ACKNOWLEDGED = "CLOSE_ACKNOWLEDGED"
LIFECYCLE_CLOSE_OUTCOME_UNKNOWN = "CLOSE_OUTCOME_UNKNOWN"
LIFECYCLE_FLAT_CONFIRMED = "FLAT_CONFIRMED"
LIFECYCLE_RESIDUAL_EXPOSURE = "RESIDUAL_EXPOSURE"
LIFECYCLE_RECONCILIATION_UNKNOWN = "RECONCILIATION_UNKNOWN"

CLOSE_STATE_NOT_STARTED = "NOT_STARTED"
CLOSE_STATE_SEND_STARTED = "SEND_STARTED"
CLOSE_STATE_ACKNOWLEDGED = "ACKNOWLEDGED"
CLOSE_STATE_OUTCOME_UNKNOWN = "OUTCOME_UNKNOWN"
CLOSE_STATE_NOT_RESENT = "NOT_RESENT_PREVIOUS_ATTEMPT"

RECONCILIATION_UNKNOWN = "RECONCILIATION_UNKNOWN"
RECONCILIATION_FLAT = "FLAT_CONFIRMED"
RECONCILIATION_RESIDUAL = "RESIDUAL_EXPOSURE"

CLOSE_CONFIRMATION_ATTEMPTS = 3
CLOSE_CONFIRMATION_DELAY_SECONDS = 0.5

SEND_JOURNAL_PATTERNS = (
    "cc_hyro_first_order_attempt_*.json",
    "cc_hyro_exec_*_send_attempt.json",
)
CLOSE_JOURNAL_PATTERNS = (
    "cc_hyro_close_attempt_*.json",
    "cc_hyro_exec_*_close_attempt.json",
)
RESOLUTION_PATTERN = "cc_hyro_execution_resolution_*.json"


def _safe_read_mapping(path: Path) -> Mapping[str, Any] | None:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None
    return loaded if isinstance(loaded, Mapping) else None


def _file_sha256(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(65536), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except Exception:
        return None


def _journal_binding_matches(
    path: Path, payload: Mapping[str, Any], binding: str,
) -> bool:
    target = payload.get("targetKey")
    if isinstance(target, str) and target:
        return target == binding
    # Old journals did not exist before targetKey was added; the filename still
    # carries the binding.  Never treat an unreadable/foreign journal as ours.
    return binding in path.name


def _resolution_resolves_send(
    directory: Path, *, send_path: Path, send_sha: str | None, binding: str,
) -> bool:
    """A separate, non-mutating resolution record for a prior execution.

    It must reference the exact send-journal SHA and an existing close result
    whose SHA matches and whose status is FLAT_CONFIRMED with no exposure.  The
    old journals are only read, never rewritten.
    """

    if send_sha is None:
        return False
    for candidate in sorted(directory.glob(RESOLUTION_PATTERN)):
        record = _safe_read_mapping(candidate)
        if record is None:
            continue
        if record.get("sendJournalSha256") != send_sha:
            continue
        if record.get("targetBindingKey") not in (None, binding):
            continue
        close_name = record.get("closeResultFile")
        close_sha = record.get("closeResultSha256")
        if not isinstance(close_name, str) or not isinstance(close_sha, str):
            continue
        close_path = directory / close_name
        if _file_sha256(close_path) != close_sha:
            continue
        close_payload = _safe_read_mapping(close_path)
        if close_payload is None:
            continue
        result = close_payload.get("result")
        post = close_payload.get("postClose")
        status = result.get("status") if isinstance(result, Mapping) else None
        if (
            isinstance(status, str)
            and status.startswith("FLAT_CONFIRMED")
            and isinstance(post, Mapping)
            and post.get("exposed") is False
        ):
            return True
    return False


def _send_journal_resolved(
    path: Path, payload: Mapping[str, Any], directory: Path, binding: str,
) -> bool:
    if payload.get("phase") == "SEND_RESULT_RECORDED" and (
        payload.get("lifecycleStatus") == RECONCILIATION_FLAT
        or payload.get("contained") is True
    ):
        return True
    return _resolution_resolves_send(
        directory, send_path=path, send_sha=_file_sha256(path), binding=binding,
    )


def _close_journal_resolved(payload: Mapping[str, Any]) -> bool:
    return (
        payload.get("phase") == "CLOSE_RESULT_RECORDED"
        and payload.get("flat") is True
    )


def unresolved_prior_execution(
    directory: Path | None, *, binding: str,
    current_paths: tuple[Path | None, ...] = (),
) -> str | None:
    """Return a blocking prior journal name, or ``None`` when all are resolved.

    A new execution id is not a way to bypass an unresolved prior send/close.
    Resolution is proven by the prior journal's own terminal FLAT result or by a
    separate resolution record referencing the verified close result.  Only the
    exact current journal paths are exempt, so a different file claiming the
    same execution id still blocks.
    """

    if directory is None or not directory.is_dir():
        return None
    current = {
        path.resolve() for path in current_paths if path is not None
    }
    seen: set[Path] = set()
    for pattern in SEND_JOURNAL_PATTERNS:
        for path in sorted(directory.glob(pattern)):
            resolved_path = path.resolve()
            if resolved_path in seen:
                continue
            seen.add(resolved_path)
            if resolved_path in current:
                continue
            payload = _safe_read_mapping(path)
            if payload is None:
                # An unreadable journal is never treated as absent.  Old-style
                # names carry the binding; new-style names cannot be attributed,
                # so both fail closed.
                if binding in path.name or path.name.startswith("cc_hyro_exec_"):
                    return path.name
                continue
            if not _journal_binding_matches(path, payload, binding):
                continue
            if _send_journal_resolved(path, payload, directory, binding):
                continue
            return path.name
    for pattern in CLOSE_JOURNAL_PATTERNS:
        for path in sorted(directory.glob(pattern)):
            resolved_path = path.resolve()
            if resolved_path in seen:
                continue
            seen.add(resolved_path)
            if resolved_path in current:
                continue
            payload = _safe_read_mapping(path)
            if payload is None:
                if binding in path.name or path.name.startswith("cc_hyro_exec_"):
                    return path.name
                continue
            if not _journal_binding_matches(path, payload, binding):
                continue
            if _close_journal_resolved(payload):
                continue
            return path.name
    return None


def cycle_client_order_id(
    *, execution_id: str, target_key: str, quantity: Decimal,
) -> str:
    """Stable local correlation id for this execution unit and order.

    It carries no secret and is deterministic for the approved execution (id,
    account binding and quantity), so the same value is written to the pre-send
    journal and passed to the normal execution sink before any provider call.
    """

    material = (
        f"{execution_id}|{target_key}|{quantity}"
    ).encode("utf-8")
    return f"hyro-{hashlib.sha256(material).hexdigest()[:31]}"


class CloseAttemptJournal:
    """Durable proof that the sole reduce-only close was attempted.

    The same class is used by the single-cycle coordinator and by the verified
    close-only runner, so the ``CLOSE_STARTED`` semantics are not duplicated.
    """

    def __init__(self, path: Path | None) -> None:
        self.path = path

    def has_attempt(self) -> bool:
        return self.path is not None and self.path.exists()

    def read(self) -> dict[str, Any]:
        if self.path is None or not self.path.exists():
            return {}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return dict(loaded) if isinstance(loaded, Mapping) else {}

    def _write(self, payload: Mapping[str, Any], *, exclusive: bool) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
        old_umask = os.umask(0o077)
        try:
            descriptor = os.open(self.path, flags, 0o600)
        finally:
            os.umask(old_umask)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True)
            handle.write("\n")

    def record_started(
        self, *, target_key: str, quantity: Decimal, recorded_at: datetime,
        execution_id: str | None = None, stage_public_id: str | None = None,
    ) -> None:
        payload = {
            "version": 1,
            "targetKey": target_key,
            "executionId": execution_id,
            "stagePublicId": stage_public_id,
            "symbol": SYMBOL,
            "phase": "CLOSE_STARTED",
            "quantity": str(quantity),
            "recordedAt": recorded_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        try:
            self._write(payload, exclusive=True)
        except FileExistsError:
            raise BoundedTrialError("HYRO_CLOSE_ALREADY_ATTEMPTED") from None

    def record_result(self, **values: Any) -> None:
        try:
            existing: dict[str, Any] = {}
            if self.path is not None and self.path.exists():
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    existing = dict(loaded)
            existing.update(values)
            existing["version"] = 1
            existing["phase"] = "CLOSE_RESULT_RECORDED"
            self._write(existing, exclusive=False)
        except Exception:
            # The CLOSE_STARTED marker already blocks a resend; enrichment must
            # never mask the safe exit path.
            pass


class AttemptJournal:
    """Durable, owner-only proof that the single new-order send was attempted.

    The marker is written with ``O_EXCL`` immediately before the sole
    submission call.  Its existence is authoritative across process restarts,
    so a rerun refuses to send another new order even if the previous process
    was killed mid-send.  Only non-secret fields are stored: the salted target
    binding key, quantity, local reference price, phase and mutation counts.
    """

    def __init__(self, path: Path | None) -> None:
        self.path = path

    def has_attempt(self) -> bool:
        return self.path is not None and self.path.exists()

    def read(self) -> dict[str, Any]:
        if self.path is None or not self.path.exists():
            return {}
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return dict(loaded) if isinstance(loaded, Mapping) else {}

    def _write(self, payload: Mapping[str, Any], *, exclusive: bool) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        flags = os.O_WRONLY | os.O_CREAT | (os.O_EXCL if exclusive else os.O_TRUNC)
        old_umask = os.umask(0o077)
        try:
            descriptor = os.open(self.path, flags, 0o600)
        finally:
            os.umask(old_umask)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, sort_keys=True)
            handle.write("\n")

    def record_send_started(
        self, *, target_key: str, quantity: Decimal, reference_price: Decimal,
        recorded_at: datetime, client_order_id: str | None = None,
        execution_id: str | None = None, stage_public_id: str | None = None,
    ) -> None:
        if self.path is None:
            return
        payload = {
            "version": ATTEMPT_JOURNAL_VERSION,
            "targetKey": target_key,
            "executionId": execution_id,
            "stagePublicId": stage_public_id,
            "symbol": SYMBOL,
            "side": "Buy",
            "orderType": "Market",
            "leverage": "1",
            "phase": "SEND_STARTED",
            "quantity": str(quantity),
            "referencePrice": str(reference_price),
            "clientOrderId": client_order_id,
            "recordedAt": recorded_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        try:
            self._write(payload, exclusive=True)
        except FileExistsError:
            raise BoundedTrialError("HYRO_BOUNDED_RUN_ALREADY_ATTEMPTED") from None

    def record_result(self, *, outcome: Mapping[str, Any], result: Mapping[str, Any]) -> None:
        if self.path is None:
            return
        try:
            existing: dict[str, Any] = {}
            if self.path.exists():
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, Mapping):
                    existing = dict(loaded)
            outcome_client_id = outcome.get("clientOrderId")
            attempt_unknown = result.get("sendAttemptState") in (
                SEND_ATTEMPT_SEND_STARTED, SEND_ATTEMPT_OUTCOME_UNKNOWN,
                SEND_ATTEMPT_PREVIOUS_RECORDED,
            )
            # Once SEND_STARTED exists, the send boundary was crossed.  A resume
            # must not rewrite that fact to false, and an accepted identity is
            # monotonic evidence that is never downgraded by a later read.
            order_attempted = (
                True
                if attempt_unknown or existing.get("orderAttempted") is True
                else bool(outcome.get("orderAttempted"))
            )
            order_accepted = (
                bool(outcome.get("orderAccepted"))
                or existing.get("orderAccepted") is True
            )
            existing.update({
                "version": ATTEMPT_JOURNAL_VERSION,
                "phase": "SEND_RESULT_RECORDED",
                "executionId": result.get("executionId", existing.get("executionId")),
                "targetKey": result.get("targetBindingKey", existing.get("targetKey")),
                "orderAttempted": order_attempted,
                "orderAccepted": order_accepted,
                "sendAttemptState": result.get("sendAttemptState"),
                "clientOrderId": (
                    outcome_client_id
                    if isinstance(outcome_client_id, str) and outcome_client_id
                    else existing.get("clientOrderId")
                ),
                "mutationCounts": dict(result.get("mutationCounts", {})),
                "lifecycleStates": list(result.get("lifecycleStates", ())),
                "lifecycleStatus": result.get("lifecycleStatus"),
                "fillState": "UNKNOWN",
                "contained": bool(result.get("containment", {}).get("contained")),
            })
            self._write(existing, exclusive=False)
        except Exception:
            # The SEND_STARTED marker already blocks a resend; a failure to
            # enrich it must never mask containment or the safe exit path.
            pass


class BoundedTrialCoordinator:
    def __init__(
        self, *, transport: ToolTransport, driver_factory: Callable[[Preflight], BotOrderDriver],
        trial_public_id: str, confirmed_expiry: datetime | None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        attempt_journal: AttemptJournal | None = None,
        close_journal: CloseAttemptJournal | None = None,
        execution_id: str | None = None,
        approved_quantity: Decimal | None = None,
        sleeper: Callable[[float], None] = time.sleep,
        confirmation_attempts: int = CLOSE_CONFIRMATION_ATTEMPTS,
        confirmation_delay: float = CLOSE_CONFIRMATION_DELAY_SECONDS,
        monitor_deadline_seconds: int = MAX_MONITOR_SECONDS,
        pre_send_gate: Callable[[Preflight], None] | None = None,
    ) -> None:
        if execution_id is not None:
            validate_execution_id(execution_id)
        self.transport = transport
        self.driver_factory = driver_factory
        self.trial_public_id = trial_public_id
        self.confirmed_expiry = confirmed_expiry
        self.clock = clock
        self.attempt_journal = attempt_journal
        self.close_journal = close_journal
        self.execution_id = execution_id
        self.approved_quantity = approved_quantity
        self.sleeper = sleeper
        self.confirmation_attempts = max(1, confirmation_attempts)
        self.confirmation_delay = max(0.0, confirmation_delay)
        self.monitor_deadline_seconds = max(1, monitor_deadline_seconds)
        # Optional last-moment gate evaluated after the fresh official preflight
        # and before the durable send marker.  It lets a session layer add MM
        # admission without a second preview or any mutation.
        self.pre_send_gate = pre_send_gate
        self.mutations = {"place": 0, "cancel": 0, "close": 0}
        # Send-attempt counters are incremented at the mutation boundary itself
        # (before the provider call), so a timeout or exception still records
        # that an attempt was made.  ``mutations`` keeps the historical meaning
        # of confirmed mutation attempts that affect the account state.
        self.attempts = {"place": 0, "cancel": 0, "close": 0}
        self.failure_stage = FAILURE_STAGE_PRE_SEND
        self.send_attempt_state = SEND_ATTEMPT_NOT_STARTED
        self.safe_error_code: str | None = None
        self.close_state = CLOSE_STATE_NOT_STARTED
        self.reconciliation_state = RECONCILIATION_UNKNOWN
        # A post-send reconciliation failure must remain inspectable even when
        # the one-shot run technically reaches its COMPLETE return path.
        self.reconciliation_error_code: str | None = None
        self.reconciliation_failure_stage: str | None = None
        self.lifecycle_states: list[str] = []
        self.observed_quantity: Decimal | None = None
        self.client_order_id: str | None = None

    def _enter(self, state: str) -> None:
        if not self.lifecycle_states or self.lifecycle_states[-1] != state:
            self.lifecycle_states.append(state)

    def _journal_directory(self) -> Path | None:
        for journal in (self.attempt_journal, self.close_journal):
            if journal is not None and journal.path is not None:
                return journal.path.parent
        return None

    def _assert_no_unresolved_prior_execution(self) -> None:
        if self.execution_id is None:
            return
        blocker = unresolved_prior_execution(
            self._journal_directory(),
            binding=target_binding_key(self.trial_public_id),
            current_paths=(
                self.attempt_journal.path if self.attempt_journal else None,
                self.close_journal.path if self.close_journal else None,
            ),
        )
        if blocker is not None:
            raise BoundedTrialError(
                "HYRO_PRIOR_EXECUTION_UNRESOLVED",
                detail={"journal": blocker},
            )

    def diagnostics(self) -> dict[str, Any]:
        """Value-free failure/recovery evidence; never contains secrets."""

        return {
            "failureStage": self.failure_stage,
            "sendAttemptState": self.send_attempt_state,
            "safeErrorCode": self.safe_error_code,
            "executionId": self.execution_id,
            "targetBindingKey": target_binding_key(self.trial_public_id),
            "attemptCounters": dict(self.attempts),
            "mutationCounts": dict(self.mutations),
            "lifecycleStates": list(self.lifecycle_states),
            "lifecycleStatus": self.reconciliation_state,
            "reconciliationErrorCode": self.reconciliation_error_code,
            "reconciliationFailureStage": self.reconciliation_failure_stage,
            "closeState": self.close_state,
            "observedQuantity": (
                str(self.observed_quantity)
                if self.observed_quantity is not None
                else None
            ),
            "clientOrderId": self.client_order_id,
            "attemptJournalPath": (
                str(self.attempt_journal.path)
                if self.attempt_journal is not None and self.attempt_journal.path is not None
                else None
            ),
            "closeJournalPath": (
                str(self.close_journal.path)
                if self.close_journal is not None and self.close_journal.path is not None
                else None
            ),
            "fillState": "UNKNOWN",
            "rawResponseStored": False,
        }

    @staticmethod
    def _validate_inventory(discovery: object) -> bool:
        tools = {
            getattr(tool, "name", None): tool
            for tool in getattr(discovery, "tools", ())
        }
        contracts = {
            "get_challenge": (["challengePublicId"], False),
            "get_stage_metrics": (["stagePublicId"], False),
            "get_instruments": (["challengePublicId"], True),
            "preview_order": (
                ["challengePublicId", "symbol", "side", "orderType", "qty"], True,
            ),
            "place_order": (
                ["challengePublicId", "symbol", "side", "orderType", "qty"], True,
            ),
            "list_open_orders": (["challengePublicId"], True),
            "list_positions": (["challengePublicId"], True),
            "cancel_order": (["challengePublicId", "symbol"], True),
            "close_position": (["challengePublicId", "symbol"], True),
        }
        for name, (fields, needs_trade) in contracts.items():
            tool = tools.get(name)
            schema = getattr(tool, "input_schema", None)
            required = schema.get("required") if isinstance(schema, Mapping) else None
            description = getattr(tool, "description", None)
            text = description.lower() if isinstance(description, str) else ""
            mentions_trade = (
                "trade scope" in text or "requires the `trade` scope" in text
            )
            if (
                not isinstance(schema, Mapping)
                or schema.get("type") != "object"
                or not isinstance(required, list)
                or any(field not in required for field in fields)
                or mentions_trade is not needs_trade
            ):
                raise BoundedTrialError("HYRO_BOUNDED_TOOL_CONTRACT_MISMATCH")

        # The current official inventory describes list_open_orders as the
        # complete resting/untriggered collection and declares cursor paging.
        # A saved description is not enough: only project conditional-order
        # completeness when the current session advertises all three facts.
        open_orders_description = getattr(
            tools.get("list_open_orders"), "description", None,
        )
        open_orders_text = (
            open_orders_description.lower()
            if isinstance(open_orders_description, str) else ""
        )
        return all(
            marker in open_orders_text
            for marker in ("resting", "untriggered", "nextpagecursor")
        )


    def _call(self, name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        payload, _result_format = self.transport.call_tool_object(name, arguments)
        if not isinstance(payload, Mapping):
            raise BoundedTrialError("HYRO_RESULT_OBJECT_REQUIRED")
        return payload

    def _paged_rows(
        self,
        tool: str,
        *,
        symbol: str | None,
        contract_code: str,
        paging_code: str,
        incomplete_code: str,
    ) -> tuple[list[Mapping[str, Any]], int]:
        rows: list[Mapping[str, Any]] = []
        cursor = None
        seen: set[str] = set()
        pages = 0
        for _ in range(20):
            args: dict[str, Any] = {"challengePublicId": self.trial_public_id}
            if symbol:
                args["symbol"] = symbol
            if tool == "list_open_orders":
                args["limit"] = 50
            if cursor:
                args["cursor"] = cursor
            payload = self._call(tool, args)
            page = _rows(payload)
            if page is None:
                raise BoundedTrialError(contract_code)
            pages += 1
            rows.extend(page)
            if "nextPageCursor" in payload:
                next_cursor = _payload_next_cursor(payload)
                if next_cursor in (None, ""):
                    return rows, pages
                if not isinstance(next_cursor, str) or next_cursor in seen:
                    raise BoundedTrialError(paging_code)
                seen.add(next_cursor)
                cursor = next_cursor
                continue
            if "list" in payload:
                # The observed container advertises ``nextPageCursor``. Its
                # absence means terminal-page completeness is not proven.
                raise BoundedTrialError(paging_code)
            # Legacy containers without a cursor key are single-page by
            # contract and retain the previously accepted behaviour.
            return rows, pages
        raise BoundedTrialError(incomplete_code)

    def _all_open_orders_paged(self) -> tuple[list[Mapping[str, Any]], int]:
        return self._paged_rows(
            "list_open_orders",
            symbol=None,
            contract_code="HYRO_OPEN_ORDERS_CONTRACT_UNCONFIRMED",
            paging_code="HYRO_OPEN_ORDERS_PAGING_UNCONFIRMED",
            incomplete_code="HYRO_OPEN_ORDERS_PAGING_INCOMPLETE",
        )

    def _all_open_orders(self) -> list[Mapping[str, Any]]:
        return self._all_open_orders_paged()[0]

    def _all_positions_paged(
        self, *, symbol: str | None = None,
    ) -> tuple[list[Mapping[str, Any]], int]:
        return self._paged_rows(
            "list_positions",
            symbol=symbol,
            contract_code="HYRO_POSITIONS_CONTRACT_UNCONFIRMED",
            paging_code="HYRO_POSITIONS_PAGING_UNCONFIRMED",
            incomplete_code="HYRO_POSITIONS_PAGING_INCOMPLETE",
        )

    def _positions(self, *, symbol: str | None = None) -> list[Mapping[str, Any]]:
        return self._all_positions_paged(symbol=symbol)[0]

    @staticmethod
    def _flat(rows: list[Mapping[str, Any]]) -> bool:
        return all((_decimal(row.get("size")) == 0) for row in rows)

    def _collect(self, *, strict: bool, include_preview: bool = True) -> ReadSnapshot:
        reasons: list[str] = []
        blockers: dict[str, str] = {}
        classifications: dict[str, dict[str, Any]] = {}
        details: dict[str, dict[str, Any]] = {}
        data: dict[str, Any] = {
            "challenge": None,
            "stage": None,
            "metrics": None,
            "positions": None,
            "openOrders": None,
            "instrument": None,
            "preview": None,
            "completeness": {
                "positions": {"retrieval": "UNKNOWN"},
                "openOrders": {
                    "retrieval": "UNKNOWN", "normal": "UNKNOWN",
                    "conditional": "UNKNOWN",
                },
                "instrument": {"retrieval": "UNKNOWN"},
            },
        }
        stage_id: str | None = None
        loss: Decimal | None = None
        gate: InstrumentGate | None = None
        official_expiry: datetime | None = None
        identity_verified = False
        open_orders_scope_confirmed = False

        def capture(field: str, exc: Exception, fallback: str) -> None:
            if strict:
                raise exc
            code = _reason_code(exc, fallback)
            blockers.setdefault(field, code)
            reasons.append(code)
            classification = _safe_error_classification(
                getattr(exc, "classification", None)
            )
            if classification is not None:
                classifications.setdefault(field, classification)
            detail = getattr(exc, "detail", None)
            if isinstance(detail, Mapping) and detail:
                details.setdefault(field, dict(detail))

        try:
            discovery = self.transport.initialize_and_list_tools()
            open_orders_scope_confirmed = self._validate_inventory(discovery)
        except Exception as exc:
            capture("inventory", exc, "HYRO_READ_INVENTORY_FAILED")

        challenge: Mapping[str, Any] | None = None
        try:
            challenge = self._call("get_challenge", {"challengePublicId": self.trial_public_id})
            if challenge.get("publicId") != self.trial_public_id:
                raise BoundedTrialError("HYRO_CHALLENGE_ID_MISMATCH")
            # Exact target identity is established independently of the live
            # status so a halted/expired target is reported as ineligible
            # rather than as an unverified identity.
            identity_verified = True
            data["challenge"] = _safe_challenge(challenge)
            official_expiry = _official_expiry(challenge)
            if str(challenge.get("status") or "").lower() != "active":
                raise BoundedTrialError("HYRO_CHALLENGE_NOT_ACTIVE")
        except Exception as exc:
            capture("challenge", exc, "HYRO_READ_CHALLENGE_FAILED")
            if isinstance(challenge, Mapping):
                data["challenge"] = _safe_challenge(challenge)

        if identity_verified:
            try:
                stage = challenge.get("currentStage") if isinstance(challenge, Mapping) else None
                stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
                if not isinstance(stage_id, str) or not stage_id:
                    raise BoundedTrialError("HYRO_STAGE_ID_UNCONFIRMED")
                stage_type = str((stage or {}).get("type") or "").upper()
                if stage_type and stage_type not in _CONFIRMED_STAGE_TYPES:
                    raise BoundedTrialError("HYRO_STAGE_TYPE_MISMATCH")
                data["stage"] = _safe_stage(stage)
            except Exception as exc:
                capture("stage", exc, "HYRO_READ_STAGE_FAILED")
                stage_id = None
        elif isinstance(challenge, Mapping):
            stage = challenge.get("currentStage")
            if isinstance(stage, Mapping):
                data["stage"] = _safe_stage(stage)

        if stage_id is not None:
            try:
                metrics = self._call("get_stage_metrics", {"stagePublicId": stage_id, "period": "all"})
                equity = metrics.get("equityMetrics")
                if not isinstance(equity, Mapping):
                    raise BoundedTrialError("HYRO_RISK_METRICS_UNCONFIRMED")
                daily = _decimal(equity.get("currentDrawdown"))
                current_loss = _decimal(equity.get("currentLoss"))
                violations = metrics.get("violations")
                if daily is None or current_loss is None or not isinstance(violations, list):
                    raise BoundedTrialError("HYRO_RISK_METRICS_UNCONFIRMED")
                data["metrics"] = _safe_metrics(metrics)
                loss = current_loss
                if daily >= Decimal("725") or current_loss >= Decimal("1225") or violations:
                    raise BoundedTrialError("HYRO_RISK_GATE_BLOCKED")
            except Exception as exc:
                capture("metrics", exc, "HYRO_READ_METRICS_FAILED")

        try:
            all_positions, position_pages = self._all_positions_paged()
            data["positions"] = _safe_positions(all_positions)
            symbol_positions, symbol_pages = self._all_positions_paged(symbol=SYMBOL)
            flat = self._flat(all_positions) and self._flat(symbol_positions)
            data["completeness"]["positions"] = {
                "retrieval": "CONFIRMED",
                "pages": position_pages + symbol_pages,
                "emptyMeansFlat": bool(flat),
            }
            if strict:
                # The order path keeps its original, stricter confirmation.
                if not self._flat(all_positions) or len(symbol_positions) != 1:
                    raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_NOT_FLAT")
                row = symbol_positions[0]
                if _decimal(row.get("size")) != 0 or row.get("positionIdx") != 0:
                    raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_MODE_UNSAFE")
                if _decimal(row.get("leverage")) != 1:
                    raise BoundedTrialError("HYRO_PREFLIGHT_LEVERAGE_NOT_ONE")
            else:
                if not flat:
                    raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_NOT_FLAT")
                if all_positions:
                    if len(symbol_positions) != 1:
                        raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_MODE_UNSAFE")
                    row = symbol_positions[0]
                    if _decimal(row.get("size")) != 0 or row.get("positionIdx") != 0:
                        raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_MODE_UNSAFE")
                    if _decimal(row.get("leverage")) != 1:
                        raise BoundedTrialError("HYRO_PREFLIGHT_LEVERAGE_NOT_ONE")
        except Exception as exc:
            capture("positions", exc, "HYRO_READ_POSITIONS_FAILED")

        try:
            opens, open_pages = self._all_open_orders_paged()
            data["openOrders"] = _safe_open_orders(opens)
            data["completeness"]["openOrders"] = {
                "retrieval": "CONFIRMED",
                "pages": open_pages,
                "normal": "CONFIRMED",
                "conditional": (
                    "CONFIRMED" if open_orders_scope_confirmed else "UNKNOWN"
                ),
            }
            if strict and not open_orders_scope_confirmed:
                raise BoundedTrialError("HYRO_OPEN_ORDERS_SCOPE_UNCONFIRMED")
            if opens:
                raise BoundedTrialError("HYRO_PREFLIGHT_OPEN_ORDERS_PRESENT")
        except Exception as exc:
            capture("openOrders", exc, "HYRO_READ_OPEN_ORDERS_FAILED")

        step: Decimal | None = None
        minimum: Decimal | None = None
        maximum: Decimal | None = None
        min_notional: Decimal | None = None
        tick_size: Decimal | None = None
        try:
            instruments = _rows(self._call("get_instruments", {
                "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
            }))
            if instruments is None:
                raise BoundedTrialError("HYRO_INSTRUMENT_CONTRACT_UNCONFIRMED")
            matches = [r for r in instruments if r.get("symbol") == SYMBOL]
            if len(matches) != 1:
                raise BoundedTrialError(
                    "HYRO_INSTRUMENT_IDENTITY_UNCONFIRMED",
                    detail={"symbolMatch": "BTCUSDT_PRESENT" if matches else "NO_BTCUSDT"},
                )
            instrument = matches[0]
            constraints = _instrument_constraints(instrument)
            safe_instrument = _safe_instrument(instrument)
            data["instrument"] = safe_instrument
            data["completeness"]["instrument"] = {
                "retrieval": "CONFIRMED",
                "symbol": SYMBOL,
                "constraints": "UNKNOWN" if safe_instrument.get("missingFields") else "CONFIRMED",
            }
            step = constraints.qty_step
            minimum = constraints.min_order_qty
            maximum = constraints.max_market_order_qty
            min_notional = constraints.min_notional
            tick_size = constraints.tick_size
            missing = list(constraints.missing_fields)
            if missing or None in (step, minimum, maximum, min_notional, tick_size):
                raise BoundedTrialError(
                    "HYRO_INSTRUMENT_LIMITS_UNCONFIRMED",
                    detail={"missingFields": missing},
                )
            if (
                minimum % step != 0
                or minimum > maximum
                or minimum > constraints.max_order_qty
            ):
                raise BoundedTrialError("HYRO_INSTRUMENT_MINIMUM_INVALID")
        except Exception as exc:
            capture("instrument", exc, "HYRO_READ_INSTRUMENTS_FAILED")
            step = minimum = maximum = min_notional = tick_size = None

        if include_preview and minimum is not None:
            try:
                preview = self._call("preview_order", {
                    "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
                    "side": "Buy", "orderType": "Market", "qty": str(minimum),
                    "reduceOnly": False,
                })
                data["preview"] = _safe_preview(preview)
                price = _one_of(preview, ("estimatedFillPrice", "fillPrice", "price", "markPrice"))
                provider_notional = _one_of(preview, ("notional", "orderNotional", "value"))
                margin = _one_of(preview, ("initialMargin", "margin"))
                all_in = _one_of(preview, ("allInCost", "feesAndSlippage", "estimatedCost"))
                if price is None:
                    # Without a reference price no notional estimate exists.
                    raise BoundedTrialError("HYRO_PREVIEW_REFERENCE_PRICE_UNCONFIRMED")
                if min_notional is None:
                    raise BoundedTrialError("HYRO_INSTRUMENT_MIN_NOTIONAL_UNCONFIRMED")
                local_notional = minimum * price
                notional = provider_notional if provider_notional is not None else local_notional
                notional_basis = "PROVIDER" if provider_notional is not None else "LOCAL_ESTIMATE"
                # The 100 USDT cap is enforced against the provider value when
                # present and always against the local reference estimate so a
                # MARKET move cannot silently bypass the bounded scope.
                if notional < min_notional:
                    raise BoundedTrialError("HYRO_MINIMUM_NOTIONAL_NOT_MET")
                if local_notional > NOTIONAL_CAP or (provider_notional is not None and provider_notional > NOTIONAL_CAP):
                    raise BoundedTrialError("HYRO_ACCEPTANCE_CAP_EXCEEDED")
                if margin is not None and margin > NOTIONAL_CAP:
                    raise BoundedTrialError("HYRO_ACCEPTANCE_CAP_EXCEEDED")
                if all_in is not None and all_in > 1:
                    raise BoundedTrialError("HYRO_ACCEPTANCE_CAP_EXCEEDED")
                if provider_notional is not None:
                    expected_notional = minimum * price
                    tolerance = max(
                        abs(expected_notional) * Decimal("0.01"),
                        (tick_size or Decimal("0")) * minimum,
                    )
                    if abs(provider_notional - expected_notional) > tolerance:
                        raise BoundedTrialError("HYRO_PREVIEW_NOTIONAL_MISMATCH")
                gate = InstrumentGate(
                    minimum, price, notional, margin, all_in, notional_basis,
                )
                data["orderPlan"] = {
                    "quantity": str(minimum),
                    "quantityBasis": "MIN_ORDER_QTY_STEP_ALIGNED",
                    "quantityUnit": "BASE_ASSET",
                    "referencePrice": str(price),
                    "priceUnit": "QUOTE_PER_BASE_ASSET",
                    "priceSource": "PREVIEW_ESTIMATED_FILL",
                    "estimatedNotional": str(notional),
                    "notionalBasis": notional_basis,
                    "providerNotional": str(provider_notional) if provider_notional is not None else None,
                    "initialMargin": str(margin) if margin is not None else None,
                    "allInCost": str(all_in) if all_in is not None else None,
                    "notionalUnit": "QUOTE_ASSET",
                    "notionalCap": str(NOTIONAL_CAP),
                    "marketPriceMovementLimit": "CAP_NOT_GUARANTEED_MARKET_ORDER",
                }
            except Exception as exc:
                capture("preview", exc, "HYRO_READ_PREVIEW_FAILED")

        return ReadSnapshot(
            stage_id=stage_id,
            loss=loss,
            instrument_gate=gate,
            official_expiry=official_expiry,
            identity_verified=identity_verified,
            data=data,
            blockers=dict(blockers),
            reasons=tuple(reasons),
            error_classifications=dict(classifications),
            details=dict(details),
            target_key=target_binding_key(self.trial_public_id),
        )

    def collect_read_only(self, *, include_preview: bool = True) -> ReadSnapshot:
        return self._collect(strict=False, include_preview=include_preview)

    def preflight(self) -> Preflight:
        # A manual expiry is no longer required to authorize a preflight.  The
        # official challenge/stage/risk/instrument response is authoritative.
        # A manually supplied expiry, if any, can only add a rejection; it never
        # authorizes anything and an unknown official expiry is not fatal.
        now = self.clock().astimezone(timezone.utc)
        if self.confirmed_expiry is not None:
            manual = self.confirmed_expiry.astimezone(timezone.utc)
            if manual <= now:
                raise BoundedTrialError("HYRO_TRIAL_EXPIRED")
        snapshot = self._collect(strict=True)
        validity = assess_validity(snapshot, now)
        if validity.status != "PASS":
            code = (
                validity.hard_reasons[0]
                if validity.hard_reasons
                else validity.unknown_reasons[0]
                if validity.unknown_reasons
                else "HYRO_PREFLIGHT_INCOMPLETE"
            )
            raise BoundedTrialError(code)
        if (
            snapshot.stage_id is None
            or snapshot.loss is None
            or snapshot.instrument_gate is None
        ):
            raise BoundedTrialError("HYRO_PREFLIGHT_INCOMPLETE")
        return Preflight(snapshot.stage_id, snapshot.loss, snapshot.instrument_gate)

    def _confirm_target_stage(
        self, expected_stage_id: str | None,
    ) -> tuple[bool, str | None]:
        """Confirm the exact account binding and, when bound, the exact stage."""

        try:
            challenge = self._call("get_challenge", {"challengePublicId": self.trial_public_id})
        except Exception:
            return False, None
        if challenge.get("publicId") != self.trial_public_id:
            return False, None
        stage = challenge.get("currentStage")
        stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
        if not isinstance(stage_id, str) or not stage_id:
            return False, None
        if expected_stage_id is not None and stage_id != expected_stage_id:
            return False, stage_id
        return True, stage_id

    def _read_loss_threshold(
        self, baseline_loss: Decimal | None, *, stage_id: str | None = None,
    ) -> bool | None:
        """Best-effort risk observation; a failed read is never treated as safe."""

        try:
            if stage_id is None:
                challenge = self._call("get_challenge", {"challengePublicId": self.trial_public_id})
                if challenge.get("publicId") != self.trial_public_id:
                    return None
                stage = challenge.get("currentStage")
                stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
            if not isinstance(stage_id, str) or not stage_id:
                return None
            metrics = self._call("get_stage_metrics", {"stagePublicId": stage_id, "period": "all"})
            equity = metrics.get("equityMetrics")
            current_loss = _decimal(equity.get("currentLoss")) if isinstance(equity, Mapping) else None
            if current_loss is None or baseline_loss is None:
                return None
            return current_loss - baseline_loss >= LOSS_CONTAINMENT_THRESHOLD
        except Exception:
            return None

    def _read_open_orders(
        self,
    ) -> tuple[list[Mapping[str, Any]] | None, bool, str | None]:
        try:
            rows, _pages = self._all_open_orders_paged()
            return rows, True, None
        except Exception as error:
            return None, False, _reason_code(
                error, "HYRO_READ_OPEN_ORDERS_FAILED",
            )

    def _read_positions(
        self,
    ) -> tuple[list[Mapping[str, Any]] | None, bool, str | None]:
        try:
            rows, _pages = self._all_positions_paged()
            return rows, True, None
        except Exception as error:
            return None, False, _reason_code(
                error, "HYRO_READ_POSITIONS_FAILED",
            )

    def _mark_reconciliation(
        self,
        state: dict[str, Any],
        outcome: str,
        code: str | None = None,
    ) -> dict[str, Any]:
        """Persist a reconciliation outcome and its safe reason code."""

        state["reconciliationState"] = outcome
        if code is not None:
            state["reconciliationErrorCode"] = code
            self.reconciliation_error_code = code
        self.reconciliation_state = outcome
        if outcome != RECONCILIATION_FLAT:
            self.reconciliation_failure_stage = FAILURE_STAGE_POST_RESPONSE
        return state

    @staticmethod
    def _exposure_assessment(
        rows: list[Mapping[str, Any]],
    ) -> tuple[list[Mapping[str, Any]], bool]:
        exposed: list[Mapping[str, Any]] = []
        size_confirmed = True
        for row in rows:
            size = _decimal(row.get("size"))
            if size is None:
                size_confirmed = False
                continue
            if size != 0:
                exposed.append(row)
        return exposed, size_confirmed

    def _observe_position_on_expected_symbol(
        self, rows: list[Mapping[str, Any]],
    ) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]], bool]:
        exposed, size_confirmed = self._exposure_assessment(rows)
        on_symbol: list[Mapping[str, Any]] = []
        other_symbols: list[Mapping[str, Any]] = []
        for row in exposed:
            symbol = _row_text(row, ("symbol", "symbolName"))
            if symbol is not None and symbol.upper() == SYMBOL:
                on_symbol.append(row)
            else:
                other_symbols.append(row)
        return on_symbol, other_symbols, size_confirmed

    def _reconcile_and_contain(
        self,
        driver: BotOrderDriver,
        *,
        client_order_id: str | None,
        expected_quantity: Decimal | None,
        baseline_loss: Decimal | None,
        allow_close: bool = True,
        expected_stage_id: str | None = None,
    ) -> dict[str, Any]:
        """Read-only reconciliation followed by at most one bounded close.

        An unknown provider response is never re-sent.  A close is only issued
        for exactly one confirmed BTCUSDT long position in one-way mode whose
        observed quantity does not exceed this cycle's planned quantity.  Any
        incomplete read, extra exposure, or quantity ambiguity is reported as
        residual/unknown instead of guessed at.
        """

        self.reconciliation_error_code = None
        self.reconciliation_failure_stage = None
        stop_confirmed = True
        try:
            driver.stop_new_entries()
        except Exception:
            stop_confirmed = False

        stage_confirmed, stage_id = self._confirm_target_stage(expected_stage_id)
        loss_threshold_reached = (
            self._read_loss_threshold(baseline_loss, stage_id=stage_id)
            if stage_confirmed else None
        )
        opens, orders_complete, orders_error = self._read_open_orders()
        positions, positions_complete, positions_error = self._read_positions()

        state: dict[str, Any] = {
            "contained": False,
            "stopConfirmed": stop_confirmed,
            "openOrdersClear": False,
            "positionsFlat": False,
            "positionObserved": False,
            "observedQuantity": None,
            "fillState": "UNKNOWN",
            "lossThresholdReached": loss_threshold_reached,
            "reconciliationState": RECONCILIATION_UNKNOWN,
            "reconciliationErrorCode": None,
            "closeState": self.close_state,
            "stageConfirmed": stage_confirmed,
            "stagePublicId": stage_id,
            "ordersComplete": orders_complete,
            "positionsComplete": positions_complete,
            "ordersReadErrorCode": orders_error,
            "positionsReadErrorCode": positions_error,
            "openOrderCount": len(opens) if opens is not None else None,
            "positionRowCount": len(positions) if positions is not None else None,
        }
        if not stage_confirmed:
            # A different target/stage must never receive this cycle's close.
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                "HYRO_RECONCILIATION_STAGE_UNCONFIRMED",
            )

        # At most one same-order cancel.  Only an order whose persisted client
        # correlation id matches is eligible; no other order is touched.
        cancel_attempted = False
        if orders_complete and opens:
            matching = [
                row for row in opens
                if client_order_id
                and _row_text(row, ("orderLinkId", "order_link_id", "clientOrderId"))
                == client_order_id
            ]
            if len(matching) > 1:
                return self._mark_reconciliation(
                    state, RECONCILIATION_UNKNOWN,
                    "HYRO_OPEN_ORDER_IDENTITY_AMBIGUOUS",
                )
            if len(matching) == 1 and self.attempts["cancel"] == 0:
                cancel_attempted = True
                self.attempts["cancel"] += 1
                self.mutations["cancel"] += 1
                try:
                    self._call("cancel_order", {
                        "challengePublicId": self.trial_public_id,
                        "symbol": SYMBOL,
                        "orderLinkId": client_order_id,
                    })
                except Exception:
                    pass  # Ambiguous mutation is never retried; reads decide.

        if cancel_attempted:
            # Cancellation is never assumed; the refreshed read decides.
            opens, orders_complete, orders_error = self._read_open_orders()
            state["ordersComplete"] = orders_complete
            state["ordersReadErrorCode"] = orders_error
            state["openOrderCount"] = len(opens) if opens is not None else None

        if not positions_complete:
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                positions_error or "HYRO_RECONCILIATION_POSITIONS_INCOMPLETE",
            )

        on_symbol, other_symbols, size_confirmed = self._observe_position_on_expected_symbol(positions)
        if not size_confirmed:
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                "HYRO_POSITION_SIZE_UNCONFIRMED",
            )
        if other_symbols:
            # Unexpected exposure outside the approved symbol is never closed
            # by this cycle's bounded authority.
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                "HYRO_UNEXPECTED_EXPOSURE_OTHER_SYMBOL",
            )
        if len(on_symbol) > 1:
            return self._mark_reconciliation(
                state, RECONCILIATION_RESIDUAL,
                "HYRO_MULTIPLE_POSITIONS_OBSERVED",
            )

        if not on_symbol:
            state["positionsFlat"] = True
            state["openOrdersClear"] = bool(orders_complete and not opens)
            state["contained"] = (
                stop_confirmed
                and state["openOrdersClear"]
                and positions_complete
            )
            if state["contained"]:
                return self._mark_reconciliation(
                    state, RECONCILIATION_FLAT,
                )
            if orders_complete:
                return self._mark_reconciliation(
                    state, RECONCILIATION_RESIDUAL,
                    None if stop_confirmed else "HYRO_STOP_UNCONFIRMED",
                )
            # An incomplete order read is UNKNOWN, never an assumed residual.
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                orders_error or "HYRO_RECONCILIATION_ORDERS_INCOMPLETE",
            )

        row = on_symbol[0]
        self._enter(LIFECYCLE_POSITION_OBSERVED)
        state["positionObserved"] = True
        side = _row_text(row, ("side", "direction"))
        index = _decimal(row.get("positionIdx", row.get("position_idx")))
        quantity = _decimal(row.get("size"))
        state["observedQuantity"] = quantity
        self.observed_quantity = quantity
        if side is None or side.strip().lower() not in {"buy", "long"}:
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                "HYRO_POSITION_SIDE_UNCONFIRMED",
            )
        if index != 0:
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                "HYRO_POSITION_MODE_UNCONFIRMED",
            )
        if quantity is None or quantity <= 0:
            return self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                "HYRO_POSITION_QUANTITY_UNCONFIRMED",
            )
        if expected_quantity is not None and quantity > expected_quantity:
            return self._mark_reconciliation(
                state, RECONCILIATION_RESIDUAL,
                "HYRO_OBSERVED_QUANTITY_EXCEEDS_PLANNED",
            )

        if self.close_journal is not None and self.close_journal.has_attempt():
            recorded_close_execution = self.close_journal.read().get("executionId")
            if (
                self.execution_id is not None
                and recorded_close_execution != self.execution_id
            ):
                # A close journal from another execution unit must never be
                # treated as this execution's previous close.
                raise BoundedTrialError("HYRO_CLOSE_EXECUTION_ID_MISMATCH")

        if not allow_close or (
            self.close_journal is not None and self.close_journal.has_attempt()
        ):
            self.close_state = CLOSE_STATE_NOT_RESENT
            state["closeState"] = self.close_state
            return self._mark_reconciliation(
                state, RECONCILIATION_RESIDUAL,
                "HYRO_CLOSE_NOT_RESENT",
            )

        # The durable marker is written before the sole close call.
        if self.close_journal is not None:
            self.close_journal.record_started(
                target_key=target_binding_key(self.trial_public_id),
                quantity=quantity,
                recorded_at=self.clock().astimezone(timezone.utc),
                execution_id=self.execution_id,
                stage_public_id=stage_id,
            )
        self._enter(LIFECYCLE_CLOSE_SEND_STARTED)
        self.attempts["close"] += 1
        self.mutations["close"] += 1
        self.close_state = CLOSE_STATE_SEND_STARTED
        state["closeState"] = self.close_state
        close_error: str | None = None
        try:
            self._call("close_position", {
                "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
            })
            self.close_state = CLOSE_STATE_ACKNOWLEDGED
            self._enter(LIFECYCLE_CLOSE_ACKNOWLEDGED)
        except Exception as error:
            close_error = _reason_code(error, "HYRO_CLOSE_CALL_FAILED")
            self.close_state = CLOSE_STATE_OUTCOME_UNKNOWN
            self._enter(LIFECYCLE_CLOSE_OUTCOME_UNKNOWN)
        state["closeState"] = self.close_state

        # Bounded confirmation: an acknowledgement is not a fill or a flat.
        final_exposed: list[Mapping[str, Any]] = on_symbol
        final_opens: list[Mapping[str, Any]] | None = opens
        final_positions_complete = positions_complete
        final_orders_complete = orders_complete
        final_orders_error: str | None = None
        final_positions_error: str | None = None
        for attempt in range(self.confirmation_attempts):
            if attempt and self.confirmation_delay:
                self.sleeper(self.confirmation_delay)
            final_opens, final_orders_complete, final_orders_error = (
                self._read_open_orders()
            )
            final_positions, final_positions_complete, final_positions_error = (
                self._read_positions()
            )
            if final_positions_complete:
                final_exposed, _other, final_size_confirmed = (
                    self._observe_position_on_expected_symbol(final_positions)
                )
                final_positions_complete = final_size_confirmed
            else:
                final_exposed = on_symbol
            if (
                final_positions_complete
                and not final_exposed
                and final_orders_complete
                and not final_opens
            ):
                break

        state["ordersComplete"] = bool(final_orders_complete)
        state["positionsComplete"] = bool(final_positions_complete)
        state["ordersReadErrorCode"] = final_orders_error
        state["positionsReadErrorCode"] = final_positions_error
        state["openOrderCount"] = (
            len(final_opens) if final_opens is not None else None
        )
        state["positionsFlat"] = bool(final_positions_complete and not final_exposed)
        state["openOrdersClear"] = bool(final_orders_complete and not final_opens)
        state["contained"] = (
            stop_confirmed
            and state["positionsFlat"]
            and state["openOrdersClear"]
        )
        if state["contained"]:
            self._mark_reconciliation(state, RECONCILIATION_FLAT)
        elif not (final_positions_complete and final_orders_complete):
            self._mark_reconciliation(
                state, RECONCILIATION_UNKNOWN,
                final_positions_error or final_orders_error
                or "HYRO_RECONCILIATION_INCOMPLETE",
            )
        elif not stop_confirmed:
            self._mark_reconciliation(
                state, RECONCILIATION_RESIDUAL, "HYRO_STOP_UNCONFIRMED",
            )
        else:
            self._mark_reconciliation(
                state, RECONCILIATION_RESIDUAL, "HYRO_RESIDUAL_EXPOSURE",
            )
        state["closeErrorCode"] = close_error

        if self.close_journal is not None:
            self.close_journal.record_result(
                symbol=SYMBOL,
                quantity=str(quantity),
                closeState=self.close_state,
                safeErrorCode=close_error,
                flat=bool(state["positionsFlat"]),
                openOrderCount=(
                    len(final_opens) if final_opens is not None else None
                ),
                closeCallCount=1,
                noResend=True,
            )
        return state

    def run(self) -> dict[str, Any]:
        """Run the one-shot coordinator, always leaving safe diagnostics behind.

        Any failure is re-raised unchanged (fail-closed); the difference is that
        ``diagnostics()`` now distinguishes a pre-send abort from a send whose
        provider response was never observed.  Nothing here stores a token or a
        raw provider response.
        """

        try:
            return self._run_once()
        except BoundedTrialError as error:
            self.safe_error_code = error.safe_code
            raise
        except KeyboardInterrupt:
            self.safe_error_code = "HYRO_BOUNDED_RUN_INTERRUPTED"
            raise
        except Exception:
            self.safe_error_code = "HYRO_BOUNDED_RUN_FAILED"
            raise

    def _finalize_state(self, containment: Mapping[str, Any]) -> str:
        state = containment.get("reconciliationState")
        if state == RECONCILIATION_FLAT:
            self._enter(LIFECYCLE_FLAT_CONFIRMED)
        elif state == RECONCILIATION_RESIDUAL:
            self._enter(LIFECYCLE_RESIDUAL_EXPOSURE)
        else:
            self._enter(LIFECYCLE_RECONCILIATION_UNKNOWN)
            state = RECONCILIATION_UNKNOWN
        self.reconciliation_state = state
        if state != RECONCILIATION_FLAT and self.reconciliation_failure_stage is None:
            self.reconciliation_failure_stage = FAILURE_STAGE_POST_RESPONSE
        return state

    def _build_result(
        self,
        *,
        outcome: Mapping[str, Any],
        containment: Mapping[str, Any],
        resumed: bool,
        submit_error_code: str | None = None,
    ) -> dict[str, Any]:
        lifecycle_status = self._finalize_state(containment)
        if resumed:
            order_acceptance: bool | str = "UNKNOWN"
        elif outcome.get("orderAccepted") is True:
            order_acceptance = True
        elif outcome.get("orderAttempted") is True or self.send_attempt_state in (
            SEND_ATTEMPT_SEND_STARTED, SEND_ATTEMPT_OUTCOME_UNKNOWN,
        ):
            # An attempted send whose acceptance was never confirmed is not a
            # rejection.  Only an explicit pre-send rejection is False.
            order_acceptance = "UNKNOWN"
        else:
            order_acceptance = False
        if (
            not containment.get("contained")
            and submit_error_code is None
        ):
            submit_error_code = (
                self.reconciliation_error_code or "HYRO_RECONCILIATION_UNKNOWN"
            )
        return {
            "executionId": self.execution_id,
            "targetBindingKey": target_binding_key(self.trial_public_id),
            "approvedQuantity": (
                str(self.approved_quantity)
                if self.approved_quantity is not None else None
            ),
            "preflight": "PREVIOUS_ATTEMPT_RECORDED" if resumed else "PASS",
            "orderAcceptance": order_acceptance,
            "orderIdentity": (
                "UNKNOWN" if resumed or not outcome.get("orderAccepted")
                else "CONFIRMED"
            ),
            "fillState": "UNKNOWN",
            "lifecycleStatus": lifecycle_status,
            "lifecycleStates": list(self.lifecycle_states),
            "sendAttemptState": self.send_attempt_state,
            "submitErrorCode": submit_error_code,
            "reconciliationErrorCode": self.reconciliation_error_code,
            "reconciliationFailureStage": self.reconciliation_failure_stage,
            "containment": dict(containment),
            "mutationCounts": dict(self.mutations),
            "attemptCounters": dict(self.attempts),
            "lossThresholdUsdt": str(LOSS_CONTAINMENT_THRESHOLD),
            "monitorDeadlineSeconds": self.monitor_deadline_seconds,
        }

    def _record_result(self, outcome: Mapping[str, Any], result: Mapping[str, Any]) -> None:
        if self.attempt_journal is None:
            return
        if hasattr(self.attempt_journal, "record_result"):
            try:
                self.attempt_journal.record_result(outcome=outcome, result=result)
            except Exception:
                pass

    def _resume_previous_attempt(self) -> dict[str, Any]:
        """Resume a recorded send with reads only; never resend a new order."""

        self.send_attempt_state = SEND_ATTEMPT_PREVIOUS_RECORDED
        self.failure_stage = FAILURE_STAGE_SEND_ATTEMPTED_UNKNOWN
        self._enter(LIFECYCLE_ENTRY_OUTCOME_UNKNOWN)
        journal = self.attempt_journal.read() if self.attempt_journal else {}
        binding = target_binding_key(self.trial_public_id)
        recorded_execution = journal.get("executionId")
        if self.execution_id is not None and recorded_execution != self.execution_id:
            raise BoundedTrialError("HYRO_EXECUTION_ID_MISMATCH")
        recorded_target = journal.get("targetKey")
        if isinstance(recorded_target, str) and recorded_target != binding:
            raise BoundedTrialError("HYRO_EXECUTION_BINDING_MISMATCH")
        for field, expected in (
            ("symbol", SYMBOL), ("side", "Buy"),
            ("orderType", "Market"), ("leverage", "1"),
        ):
            recorded_value = journal.get(field)
            if recorded_value is not None and str(recorded_value) != expected:
                raise BoundedTrialError("HYRO_EXECUTION_ORDER_BINDING_MISMATCH")
        expected_quantity = _decimal(journal.get("quantity"))
        if (
            self.approved_quantity is not None
            and expected_quantity != self.approved_quantity
        ):
            raise BoundedTrialError("HYRO_APPROVED_QUANTITY_MISMATCH")
        recorded_client_id = journal.get("clientOrderId")
        self.client_order_id = (
            recorded_client_id if isinstance(recorded_client_id, str) else None
        )
        recorded_stage = journal.get("stagePublicId")
        containment = self._reconcile_and_contain(
            _NoopDriver(),
            client_order_id=self.client_order_id,
            expected_quantity=expected_quantity,
            baseline_loss=None,
            allow_close=True,
            expected_stage_id=(
                recorded_stage if isinstance(recorded_stage, str) else None
            ),
        )
        result = self._build_result(
            outcome={}, containment=containment, resumed=True,
        )
        self._record_result({}, result)
        self.failure_stage = FAILURE_STAGE_COMPLETE
        return result

    def _run_once(self) -> dict[str, Any]:
        with OwnerRunLock():
            self.failure_stage = FAILURE_STAGE_PRE_SEND
            self.send_attempt_state = SEND_ATTEMPT_NOT_STARTED
            if self.attempt_journal is not None:
                # The real trade path must carry an explicit execution id.
                if self.execution_id is None:
                    raise BoundedTrialError("HYRO_EXECUTION_ID_REQUIRED")
                validate_execution_id(self.execution_id)
            if self.attempt_journal is not None and self.attempt_journal.has_attempt():
                # A previous process may or may not have reached the venue.  It
                # is never safe to send a second new order from a fresh run, but
                # a read-only reconciliation may still confirm or contain it.
                return self._resume_previous_attempt()

            if self.close_journal is not None and self.close_journal.has_attempt():
                # A close marker without this execution's send marker is an
                # inconsistent state; never start a new entry from it.
                raise BoundedTrialError("HYRO_EXECUTION_STATE_INCONSISTENT")

            # A new execution id must not bypass an unresolved prior send/close.
            self._assert_no_unresolved_prior_execution()

            preflight = self.preflight()
            if (
                self.approved_quantity is not None
                and preflight.instrument.quantity != self.approved_quantity
            ):
                raise BoundedTrialError("HYRO_APPROVED_QUANTITY_MISMATCH")
            # The session MM gate runs against the freshly confirmed official
            # state and instrument, strictly before the send marker is written.
            if self.pre_send_gate is not None:
                self.pre_send_gate(preflight)
            self._enter(LIFECYCLE_PREFLIGHT)
            driver = self.driver_factory(preflight)
            self.client_order_id = cycle_client_order_id(
                execution_id=self.execution_id or "legacy-read-only",
                target_key=target_binding_key(self.trial_public_id),
                quantity=preflight.instrument.quantity,
            )
            outcome: Mapping[str, Any] = {}
            submit_error_code: str | None = None
            try:
                if self.attempt_journal is not None:
                    # Recorded immediately before the sole submission boundary,
                    # including the stable client correlation id.
                    self.attempt_journal.record_send_started(
                        target_key=target_binding_key(self.trial_public_id),
                        quantity=preflight.instrument.quantity,
                        reference_price=preflight.instrument.reference_price,
                        recorded_at=self.clock().astimezone(timezone.utc),
                        client_order_id=self.client_order_id,
                        execution_id=self.execution_id,
                        stage_public_id=preflight.stage_public_id,
                    )
                self.send_attempt_state = SEND_ATTEMPT_SEND_STARTED
                self._enter(LIFECYCLE_ENTRY_SEND_STARTED)
                # Until the driver returns an outcome, the provider response is
                # unobserved; treat that as outcome-unknown, never as "not sent".
                self.failure_stage = FAILURE_STAGE_SEND_ATTEMPTED_UNKNOWN
                self.attempts["place"] += 1
                try:
                    outcome = driver.submit_one_buy_market(
                        quantity=preflight.instrument.quantity,
                        reference_price=preflight.instrument.reference_price,
                        client_order_id=self.client_order_id,
                    )
                    self.send_attempt_state = SEND_ATTEMPT_RESULT_RECORDED
                    self.failure_stage = FAILURE_STAGE_POST_RESPONSE
                except KeyboardInterrupt:
                    self.safe_error_code = "HYRO_BOUNDED_RUN_INTERRUPTED"
                    self._enter(LIFECYCLE_ENTRY_OUTCOME_UNKNOWN)
                    self._record_result(outcome, {
                        "containment": {"contained": False},
                        "mutationCounts": dict(self.mutations),
                        "lifecycleStates": list(self.lifecycle_states),
                        "lifecycleStatus": RECONCILIATION_UNKNOWN,
                    })
                    raise
                except Exception as error:
                    # A local exception after the send boundary is NOT proof of
                    # non-delivery.  Record outcome-unknown and still attempt the
                    # bounded read reconciliation below.
                    submit_error_code = _reason_code(
                        error, "HYRO_ENTRY_LOCAL_EXCEPTION_AFTER_SEND",
                    )
                    self.safe_error_code = submit_error_code
                    self.send_attempt_state = SEND_ATTEMPT_OUTCOME_UNKNOWN
                    self._enter(LIFECYCLE_ENTRY_OUTCOME_UNKNOWN)

                # The send boundary was crossed, so the mutation may have
                # occurred even when the provider response is unknown.
                self.mutations["place"] = 1
                if self.send_attempt_state == SEND_ATTEMPT_RESULT_RECORDED:
                    if outcome.get("orderAccepted") is True:
                        self._enter(LIFECYCLE_ENTRY_ACKNOWLEDGED)
                    elif outcome.get("orderAttempted") is True:
                        self._enter(LIFECYCLE_ENTRY_OUTCOME_UNKNOWN)
                    else:
                        self._enter(LIFECYCLE_ENTRY_REJECTED)

                client_id = outcome.get("clientOrderId")
                if not (isinstance(client_id, str) and client_id):
                    client_id = self.client_order_id
                try:
                    containment = self._reconcile_and_contain(
                        driver,
                        client_order_id=client_id,
                        expected_quantity=preflight.instrument.quantity,
                        baseline_loss=preflight.baseline_loss,
                        allow_close=True,
                        expected_stage_id=preflight.stage_public_id,
                    )
                except (Exception, KeyboardInterrupt):
                    # The SEND_STARTED marker already blocks a resend.  Persist
                    # an explicit unknown outcome before surfacing the failure.
                    self._record_result(outcome, {
                        "containment": {"contained": False},
                        "mutationCounts": dict(self.mutations),
                        "sendAttemptState": self.send_attempt_state,
                        "lifecycleStates": list(self.lifecycle_states),
                        "lifecycleStatus": RECONCILIATION_UNKNOWN,
                    })
                    raise
            finally:
                try:
                    driver.stop_new_entries()
                except Exception:
                    pass
            result = self._build_result(
                outcome=outcome, containment=containment, resumed=False,
                submit_error_code=submit_error_code,
            )
            self._record_result(outcome, result)
            self.failure_stage = FAILURE_STAGE_COMPLETE
            return result


class _NoopDriver:
    """Read-only stand-in used when resuming a recorded send after restart."""

    def submit_one_buy_market(
        self, *, quantity: Decimal, reference_price: Decimal,
        client_order_id: str | None = None,
    ) -> Mapping[str, Any]:
        raise BoundedTrialError("HYRO_BOUNDED_RUN_ALREADY_ATTEMPTED")

    def stop_new_entries(self) -> Mapping[str, Any]:
        return {"stopped": True}
