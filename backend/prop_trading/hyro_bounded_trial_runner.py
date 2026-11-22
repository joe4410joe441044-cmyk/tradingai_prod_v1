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
import os
from pathlib import Path
import re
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


class BoundedTrialCoordinator:
    def __init__(
        self, *, transport: ToolTransport, driver_factory: Callable[[Preflight], BotOrderDriver],
        trial_public_id: str, confirmed_expiry: datetime | None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self.transport = transport
        self.driver_factory = driver_factory
        self.trial_public_id = trial_public_id
        self.confirmed_expiry = confirmed_expiry
        self.clock = clock
        self.mutations = {"place": 0, "cancel": 0, "close": 0}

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

    def _monitor_and_contain(self, driver: BotOrderDriver, *, client_order_id: str | None, baseline_loss: Decimal) -> dict[str, Any]:
        stop_confirmed = True
        try:
            driver.stop_new_entries()
        except Exception:
            stop_confirmed = False
        loss_threshold_reached = None
        try:
            challenge = self._call("get_challenge", {"challengePublicId": self.trial_public_id})
            stage = challenge.get("currentStage")
            stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
            metrics = self._call("get_stage_metrics", {"stagePublicId": stage_id, "period": "all"})
            equity = metrics.get("equityMetrics")
            current_loss = _decimal(equity.get("currentLoss")) if isinstance(equity, Mapping) else None
            loss_threshold_reached = current_loss is not None and current_loss - baseline_loss >= LOSS_CONTAINMENT_THRESHOLD
        except Exception:
            loss_threshold_reached = None
        opens = self._all_open_orders()
        positions = self._positions(symbol=SYMBOL)
        matching = [row for row in opens if client_order_id and row.get("orderLinkId") == client_order_id]
        if len(matching) > 1:
            raise BoundedTrialError("HYRO_ORDER_IDENTITY_DUPLICATE")
        if len(matching) == 1:
            self.mutations["cancel"] += 1
            try:
                self._call("cancel_order", {
                    "challengePublicId": self.trial_public_id,
                    "symbol": SYMBOL,
                    "orderLinkId": client_order_id,
                })
            except Exception:
                pass  # Ambiguous mutation is never retried; reads below decide containment.
        exposed = [row for row in positions if (_decimal(row.get("size")) or 0) > 0]
        if len(exposed) > 1 or any(row.get("positionIdx") != 0 for row in exposed):
            raise BoundedTrialError("HYRO_EXIT_POSITION_SHAPE_UNSAFE")
        if len(exposed) == 1:
            self.mutations["close"] += 1
            try:
                self._call("close_position", {
                    "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
                })
            except Exception:
                pass
        final_opens = self._all_open_orders()
        final_positions = self._positions()
        contained = stop_confirmed and not final_opens and self._flat(final_positions)
        return {
            "contained": contained,
            "stopConfirmed": stop_confirmed,
            "openOrdersClear": not final_opens,
            "positionsFlat": self._flat(final_positions),
            "fillState": "UNKNOWN",
            "lossThresholdReached": loss_threshold_reached,
        }

    def run(self) -> dict[str, Any]:
        with OwnerRunLock():
            preflight = self.preflight()
            driver = self.driver_factory(preflight)
            outcome: Mapping[str, Any] = {}
            try:
                outcome = driver.submit_one_buy_market(
                    quantity=preflight.instrument.quantity,
                    reference_price=preflight.instrument.reference_price,
                )
                if outcome.get("orderAttempted") is True:
                    self.mutations["place"] = 1
                client_id = outcome.get("clientOrderId")
                client_id = client_id if isinstance(client_id, str) else None
                containment = self._monitor_and_contain(driver, client_order_id=client_id, baseline_loss=preflight.baseline_loss)
            finally:
                try:
                    driver.stop_new_entries()
                except Exception:
                    pass
            return {
                "preflight": "PASS",
                "orderAcceptance": bool(outcome.get("orderAccepted")),
                "orderIdentity": "CONFIRMED" if outcome.get("orderAccepted") else "UNKNOWN",
                "fillState": "UNKNOWN",
                "containment": containment,
                "mutationCounts": dict(self.mutations),
                "lossThresholdUsdt": str(LOSS_CONTAINMENT_THRESHOLD),
                "monitorDeadlineSeconds": MAX_MONITOR_SECONDS,
            }
