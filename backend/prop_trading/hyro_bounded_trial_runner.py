"""One-shot, fail-closed Hyro Free Trial acceptance coordinator.

The coordinator owns preflight and containment.  The sole entry submission is
delegated to a normal BOT-manager driver; cleanup uses the official risk-
reducing MCP tools and never retries an ambiguous mutation.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import fcntl
import os
from pathlib import Path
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
        trial_public_id: str, confirmed_expiry: datetime,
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

    def preflight(self) -> Preflight:
        now = self.clock().astimezone(timezone.utc)
        expiry = self.confirmed_expiry.astimezone(timezone.utc)
        if expiry <= now:
            raise BoundedTrialError("HYRO_TRIAL_EXPIRED")
        if (expiry - now).total_seconds() > 31 * 24 * 60 * 60:
            raise BoundedTrialError("HYRO_TRIAL_EXPIRY_CONFIRMATION_UNSAFE")
        discovery = self.transport.initialize_and_list_tools()
        self._validate_inventory(discovery)
        challenge = self._call("get_challenge", {"challengePublicId": self.trial_public_id})
        if challenge.get("publicId") != self.trial_public_id:
            raise BoundedTrialError("HYRO_CHALLENGE_ID_MISMATCH")
        if str(challenge.get("status") or "").lower() != "active":
            raise BoundedTrialError("HYRO_CHALLENGE_NOT_ACTIVE")
        stage = challenge.get("currentStage")
        stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
        if not isinstance(stage_id, str) or not stage_id:
            raise BoundedTrialError("HYRO_STAGE_ID_UNCONFIRMED")
        if str((stage or {}).get("type") or "").upper() not in {"", "EVALUATION"}:
            raise BoundedTrialError("HYRO_STAGE_TYPE_MISMATCH")

        metrics = self._call("get_stage_metrics", {"stagePublicId": stage_id, "period": "all"})
        equity = metrics.get("equityMetrics")
        if not isinstance(equity, Mapping):
            raise BoundedTrialError("HYRO_RISK_METRICS_UNCONFIRMED")
        daily = _decimal(equity.get("currentDrawdown"))
        loss = _decimal(equity.get("currentLoss"))
        violations = metrics.get("violations")
        if daily is None or loss is None or not isinstance(violations, list):
            raise BoundedTrialError("HYRO_RISK_METRICS_UNCONFIRMED")
        if daily >= Decimal("725") or loss >= Decimal("1225") or violations:
            raise BoundedTrialError("HYRO_RISK_GATE_BLOCKED")

        all_positions = self._positions()
        symbol_positions = self._positions(symbol=SYMBOL)
        if not self._flat(all_positions) or len(symbol_positions) != 1:
            raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_NOT_FLAT")
        row = symbol_positions[0]
        if _decimal(row.get("size")) != 0 or row.get("positionIdx") != 0:
            raise BoundedTrialError("HYRO_PREFLIGHT_POSITION_MODE_UNSAFE")
        if _decimal(row.get("leverage")) != 1:
            raise BoundedTrialError("HYRO_PREFLIGHT_LEVERAGE_NOT_ONE")
        if self._all_open_orders():
            raise BoundedTrialError("HYRO_PREFLIGHT_OPEN_ORDERS_PRESENT")

        instruments = _rows(self._call("get_instruments", {
            "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
        }))
        matches = [r for r in (instruments or []) if r.get("symbol") == SYMBOL]
        if len(matches) != 1:
            raise BoundedTrialError("HYRO_INSTRUMENT_IDENTITY_UNCONFIRMED")
        instrument = matches[0]
        step = _decimal(instrument.get("qtyStep"))
        minimum = _decimal(instrument.get("minOrderQty"))
        maximum = _decimal(instrument.get("maxOrderQty"))
        min_notional = _one_of(instrument, ("minNotional", "minOrderValue", "minOrderNotional"))
        if None in (step, minimum, maximum) or min(step, minimum, maximum) <= 0:
            raise BoundedTrialError("HYRO_INSTRUMENT_LIMITS_UNCONFIRMED")
        if minimum % step != 0 or minimum > maximum:
            raise BoundedTrialError("HYRO_INSTRUMENT_MINIMUM_INVALID")

        preview = self._call("preview_order", {
            "challengePublicId": self.trial_public_id, "symbol": SYMBOL,
            "side": "Buy", "orderType": "Market", "qty": str(minimum),
            "reduceOnly": False,
        })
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
        return Preflight(stage_id, loss, InstrumentGate(minimum, price, notional, margin, all_in))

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
