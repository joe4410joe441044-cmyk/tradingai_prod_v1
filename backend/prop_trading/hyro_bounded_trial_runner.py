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
import os
from pathlib import Path
import re
from typing import Any, Callable, Mapping, Protocol


SYMBOL = "BTCUSDT"
NOTIONAL_CAP = Decimal("100")
LOSS_CONTAINMENT_THRESHOLD = Decimal("25")
MAX_MONITOR_SECONDS = 30
LOCK_PATH = Path("/tmp/tradingai_cc_hyro_bounded_trial.lock")


class BoundedTrialError(RuntimeError):
    def __init__(self, safe_code: str) -> None:
        self.safe_code = safe_code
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
    initial_margin: Decimal
    all_in_cost: Decimal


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
    for key in ("data", "rows", "items", "result"):
        value = payload.get(key)
        if isinstance(value, list) and all(isinstance(row, Mapping) for row in value):
            return list(value)
    return None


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
    result: dict[str, Any] = {"symbol": _text_value(instrument.get("symbol"))}
    values = (
        ("qtyStep", _one_of(instrument, ("qtyStep",))),
        ("minOrderQty", _one_of(instrument, ("minOrderQty",))),
        ("maxOrderQty", _one_of(instrument, ("maxOrderQty",))),
        ("minNotional", _one_of(instrument, ("minNotional", "minOrderValue", "minOrderNotional"))),
    )
    for name, value in values:
        if value is not None:
            result[name] = str(value)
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
    def _validate_inventory(discovery: object) -> None:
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


    def _call(self, name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any]:
        payload, _result_format = self.transport.call_tool_object(name, arguments)
        if not isinstance(payload, Mapping):
            raise BoundedTrialError("HYRO_RESULT_OBJECT_REQUIRED")
        return payload

    def _all_open_orders(self) -> list[Mapping[str, Any]]:
        rows: list[Mapping[str, Any]] = []
        cursor = None
        seen = set()
        for _ in range(20):
            args: dict[str, Any] = {"challengePublicId": self.trial_public_id, "limit": 50}
            if cursor:
                args["cursor"] = cursor
            payload = self._call("list_open_orders", args)
            page = _rows(payload)
            if page is None:
                raise BoundedTrialError("HYRO_OPEN_ORDERS_CONTRACT_UNCONFIRMED")
            rows.extend(page)
            next_cursor = payload.get("nextPageCursor")
            if next_cursor in (None, ""):
                return rows
            if not isinstance(next_cursor, str) or next_cursor in seen:
                raise BoundedTrialError("HYRO_OPEN_ORDERS_PAGING_UNCONFIRMED")
            seen.add(next_cursor)
            cursor = next_cursor
        raise BoundedTrialError("HYRO_OPEN_ORDERS_PAGING_INCOMPLETE")

    def _positions(self, *, symbol: str | None = None) -> list[Mapping[str, Any]]:
        args: dict[str, Any] = {"challengePublicId": self.trial_public_id}
        if symbol:
            args["symbol"] = symbol
        rows = _rows(self._call("list_positions", args))
        if rows is None:
            raise BoundedTrialError("HYRO_POSITIONS_CONTRACT_UNCONFIRMED")
        return rows

    @staticmethod
    def _flat(rows: list[Mapping[str, Any]]) -> bool:
        return all((_decimal(row.get("size")) == 0) for row in rows)

    def _collect(self, *, strict: bool, include_preview: bool = True) -> ReadSnapshot:
        reasons: list[str] = []
        blockers: dict[str, str] = {}
        classifications: dict[str, dict[str, Any]] = {}
        data: dict[str, Any] = {
            "challenge": None,
            "stage": None,
            "metrics": None,
            "positions": None,
            "openOrders": None,
            "instrument": None,
            "preview": None,
        }
        stage_id: str | None = None
        loss: Decimal | None = None
        gate: InstrumentGate | None = None
        official_expiry: datetime | None = None
        identity_verified = False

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

        try:
            discovery = self.transport.initialize_and_list_tools()
            self._validate_inventory(discovery)
        except Exception as exc:
            capture("inventory", exc, "HYRO_READ_INVENTORY_FAILED")

        challenge: Mapping[str, Any] | None = None
        try:
            challenge = self._call("get_challenge", {"challengePublicId": self.trial_public_id})
            if challenge.get("publicId") != self.trial_public_id:
                raise BoundedTrialError("HYRO_CHALLENGE_ID_MISMATCH")
            if str(challenge.get("status") or "").lower() != "active":
                raise BoundedTrialError("HYRO_CHALLENGE_NOT_ACTIVE")
            identity_verified = True
            data["challenge"] = _safe_challenge(challenge)
            official_expiry = _official_expiry(challenge)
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
                if str((stage or {}).get("type") or "").upper() not in {"", "EVALUATION"}:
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
            all_positions = self._positions()
            data["positions"] = _safe_positions(all_positions)
            symbol_positions = self._positions(symbol=SYMBOL)
            if not self._flat(all_positions) or len(symbol_positions) != 1:
                raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_NOT_FLAT")
            row = symbol_positions[0]
            if _decimal(row.get("size")) != 0 or row.get("positionIdx") != 0:
                raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_MODE_UNSAFE")
            if _decimal(row.get("leverage")) != 1:
                raise BoundedTrialError("HYRO_PREFLIGHT_LEVERAGE_NOT_ONE")
        except Exception as exc:
            capture("positions", exc, "HYRO_READ_POSITIONS_FAILED")

        try:
            opens = self._all_open_orders()
            data["openOrders"] = _safe_open_orders(opens)
            if opens:
                raise BoundedTrialError("HYRO_PREFLIGHT_OPEN_ORDERS_PRESENT")
        except Exception as exc:
            capture("openOrders", exc, "HYRO_READ_OPEN_ORDERS_FAILED")

        step: Decimal | None = None
        minimum: Decimal | None = None
        maximum: Decimal | None = None
        min_notional: Decimal | None = None
        try:
            instruments = _rows(self._call("get_instruments", {
                "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
            }))
            matches = [r for r in (instruments or []) if r.get("symbol") == SYMBOL]
            if len(matches) != 1:
                raise BoundedTrialError("HYRO_INSTRUMENT_IDENTITY_UNCONFIRMED")
            instrument = matches[0]
            data["instrument"] = _safe_instrument(instrument)
            step = _decimal(instrument.get("qtyStep"))
            minimum = _decimal(instrument.get("minOrderQty"))
            maximum = _decimal(instrument.get("maxOrderQty"))
            min_notional = _one_of(instrument, ("minNotional", "minOrderValue", "minOrderNotional"))
            if None in (step, minimum, maximum) or min(step, minimum, maximum) <= 0:
                raise BoundedTrialError("HYRO_INSTRUMENT_LIMITS_UNCONFIRMED")
            if minimum % step != 0 or minimum > maximum:
                raise BoundedTrialError("HYRO_INSTRUMENT_MINIMUM_INVALID")
        except Exception as exc:
            capture("instrument", exc, "HYRO_READ_INSTRUMENTS_FAILED")
            step = minimum = maximum = min_notional = None

        if include_preview and minimum is not None:
            try:
                preview = self._call("preview_order", {
                    "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
                    "side": "Buy", "orderType": "Market", "qty": str(minimum),
                    "reduceOnly": False,
                })
                data["preview"] = _safe_preview(preview)
                price = _one_of(preview, ("estimatedFillPrice", "fillPrice", "price", "markPrice"))
                notional = _one_of(preview, ("notional", "orderNotional", "value"))
                margin = _one_of(preview, ("initialMargin", "margin"))
                all_in = _one_of(preview, ("allInCost", "feesAndSlippage", "estimatedCost"))
                if None in (price, notional, margin, all_in):
                    raise BoundedTrialError("HYRO_PREVIEW_CONTRACT_UNCONFIRMED")
                if min_notional is None:
                    raise BoundedTrialError("HYRO_INSTRUMENT_MIN_NOTIONAL_UNCONFIRMED")
                if notional < min_notional:
                    raise BoundedTrialError("HYRO_MINIMUM_NOTIONAL_NOT_MET")
                if notional > NOTIONAL_CAP or margin > NOTIONAL_CAP or all_in > 1:
                    raise BoundedTrialError("HYRO_ACCEPTANCE_CAP_EXCEEDED")
                gate = InstrumentGate(minimum, price, notional, margin, all_in)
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
        )

    def collect_read_only(self, *, include_preview: bool = True) -> ReadSnapshot:
        return self._collect(strict=False, include_preview=include_preview)

    def preflight(self) -> Preflight:
        if self.confirmed_expiry is None:
            raise BoundedTrialError("HYRO_TRIAL_EXPIRY_CONFIRMATION_REQUIRED")
        now = self.clock().astimezone(timezone.utc)
        expiry = self.confirmed_expiry.astimezone(timezone.utc)
        if expiry <= now:
            raise BoundedTrialError("HYRO_TRIAL_EXPIRED")
        if (expiry - now).total_seconds() > 31 * 24 * 60 * 60:
            raise BoundedTrialError("HYRO_TRIAL_EXPIRY_CONFIRMATION_UNSAFE")
        snapshot = self._collect(strict=True)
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
