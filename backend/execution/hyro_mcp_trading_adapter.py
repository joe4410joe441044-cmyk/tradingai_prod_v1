"""Bounded Hyro MCP trading adapter.

This module is deliberately separate from the Trading-OFF refresh service.
Constructing it has no side effects; network use is possible only after the
caller supplies an enabled config and explicitly starts the adapter.

Evidence limits that remain part of the contract:

* the official inventory exposes no output schema for any tool, so order,
  fill and position responses are parsed only from fields observed in the
  existing transport tests;
* ``orderLinkId`` is sent on the best-effort assumption of Bybit-style client
  order correlation; the MCP inventory does not confirm it, therefore it is
  never used as the sole proof that an order exists;
* no fill-specific tool is confirmed, so a position change or an order
  disappearing from ``list_open_orders`` must never be promoted to a fill.

STOP only revokes new-entry authority. It never cancels orders and never
closes positions, including when a challenge is HALTED (the reduce-only
exception is unconfirmed and is therefore not automated).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from enum import Enum
import os
from threading import RLock
from typing import Any, Callable, Mapping, Protocol

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpError,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_read_payload import instrument_constraints as _instrument_constraints
from backend.execution.hyro_read_payload import rows as _payload_rows


TRADING_TOKEN_ENV = "HYRO_MCP_TRADING_TOKEN"
TRADING_OFF_TOKEN_ENV = "HYRO_MCP_TRADING_OFF_TOKEN"
TRIAL_ID_ENV = "HYRO_MCP_TRIAL_PUBLIC_ID"
ENABLED_ENV = "HYRO_MCP_AUTOMATION_ENABLED"

# The adapter only consumes read-only risk facts immediately before a submit.
MAX_RISK_OBSERVATION_AGE_SECONDS = 5.0

DISCOVERY_TOOLS = (
    "get_challenge",
    "get_stage_metrics",
    "get_instruments",
    "preview_order",
    "place_order",
    "list_open_orders",
    "list_positions",
    "cancel_order",
    "cancel_all_orders",
    "close_position",
)


class HyroTradingError(RuntimeError):
    def __init__(self, safe_code: str) -> None:
        self.safe_code = safe_code
        super().__init__(safe_code)


class HyroRuntimeState(str, Enum):
    STOPPED = "STOPPED"
    STARTING = "STARTING"
    RUNNING = "RUNNING"
    STOPPING = "STOPPING"
    BLOCKED = "BLOCKED"


class HyroOrderState(str, Enum):
    REJECTED = "REJECTED"
    SUBMITTED = "SUBMITTED"
    RECONCILED_OPEN = "RECONCILED_OPEN"
    UNKNOWN = "UNKNOWN"


class HyroFillState(str, Enum):
    CONFIRMED = "CONFIRMED"
    UNKNOWN = "UNKNOWN"


class HyroPositionState(str, Enum):
    OBSERVED = "OBSERVED"
    UNKNOWN = "UNKNOWN"


class ToolTransport(Protocol):
    def initialize_and_list_tools(self): ...
    def call_tool_object(self, name: str, arguments: Mapping[str, Any]): ...


@dataclass(frozen=True, repr=False)
class HyroTradingConfig:
    enabled: bool
    token_reference: str | None = field(default=None, repr=False)
    trial_public_id: str | None = field(default=None, repr=False)

    @classmethod
    def from_environment(
        cls, reader: Callable[[str], str | None] = os.environ.get,
    ) -> "HyroTradingConfig":
        return cls(
            enabled=reader(ENABLED_ENV) == "true",
            token_reference=TRADING_TOKEN_ENV if reader(TRADING_TOKEN_ENV) else None,
            trial_public_id=reader(TRIAL_ID_ENV),
        )

    @property
    def ready(self) -> bool:
        return (
            self.enabled
            and self.token_reference == TRADING_TOKEN_ENV
            and isinstance(self.trial_public_id, str)
            and bool(self.trial_public_id.strip())
            and self.trial_public_id == self.trial_public_id.strip()
        )

    @property
    def read_write_separation(self) -> str:
        """The Trading-OFF read token is never accepted on this boundary."""

        return (
            "SEPARATE_TOKEN_REFERENCES"
            if self.token_reference != TRADING_OFF_TOKEN_ENV
            else "TRADING_OFF_TOKEN_REUSED"
        )


@dataclass(frozen=True, repr=False)
class EnvironmentHyroTradingCredentialResolver:
    reader: Callable[[str], str | None] = field(default=os.environ.get, repr=False)

    def resolve(self, reference: str) -> str:
        if reference != TRADING_TOKEN_ENV:
            raise RuntimeError("credential unavailable")
        value = self.reader(reference)
        if not isinstance(value, str) or not value:
            raise RuntimeError("credential unavailable")
        return value


@dataclass(frozen=True)
class HyroStrategyOrder:
    client_order_id: str
    symbol: str
    side: str
    order_type: str
    quantity: Decimal
    limit_price: Decimal | None = None
    reduce_only: bool = False

    def __post_init__(self) -> None:
        client_id = self.client_order_id.strip() if isinstance(self.client_order_id, str) else ""
        symbol = self.symbol.strip().upper() if isinstance(self.symbol, str) else ""
        side = self.side.strip().upper() if isinstance(self.side, str) else ""
        order_type = self.order_type.strip().upper() if isinstance(self.order_type, str) else ""
        if not client_id or len(client_id) > 36:
            raise ValueError("client_order_id must contain 1 to 36 characters")
        if not symbol or not symbol.endswith("USDT"):
            raise ValueError("symbol must be a USDT-settled pair")
        if side not in {"BUY", "SELL"}:
            raise ValueError("side must be BUY or SELL")
        if order_type not in {"MARKET", "LIMIT"}:
            raise ValueError("order_type must be MARKET or LIMIT")
        if isinstance(self.quantity, bool) or not isinstance(self.quantity, Decimal):
            raise TypeError("quantity must be Decimal")
        if not self.quantity.is_finite() or self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if order_type == "LIMIT":
            if not isinstance(self.limit_price, Decimal) or not self.limit_price.is_finite() or self.limit_price <= 0:
                raise ValueError("LIMIT order requires a positive limit_price")
        if type(self.reduce_only) is not bool:
            raise TypeError("reduce_only must be bool")
        object.__setattr__(self, "client_order_id", client_id)
        object.__setattr__(self, "symbol", symbol)
        object.__setattr__(self, "side", side)
        object.__setattr__(self, "order_type", order_type)


@dataclass(frozen=True)
class HyroOrderResult:
    client_order_id: str
    state: HyroOrderState
    safe_code: str
    observed_at: datetime
    order_accepted: bool = False
    order_identity_confirmed: bool = False
    venue_order_id: str | None = None
    fill_state: HyroFillState = HyroFillState.UNKNOWN
    position_state: HyroPositionState = HyroPositionState.UNKNOWN
    stop_epoch: int = 0

    @property
    def unresolved(self) -> bool:
        """An ambiguous/accepted order that has no confirmed terminal state."""

        return self.state in (HyroOrderState.SUBMITTED, HyroOrderState.RECONCILED_OPEN, HyroOrderState.UNKNOWN)


@dataclass(frozen=True)
class HyroRiskAssessment:
    """Two independent judgments: provider Trial rules and the Core 25K guard.

    The provider Trial rule sheet stays server-authoritative.  The Core 25K
    numbers are a TradingAI verification reference only and never replace the
    official challenge rules.
    """

    trial_official_state: str
    trial_official_code: str
    core25k_reference_state: str
    core25k_reference_code: str
    observed_at: datetime
    source_timestamp: str | None = None

    @property
    def allowed(self) -> bool:
        return (
            self.trial_official_state == "PASS"
            and self.core25k_reference_state == "PASS"
        )

    def blocking_code(self) -> str | None:
        if self.trial_official_state != "PASS":
            return self.trial_official_code
        if self.core25k_reference_state != "PASS":
            return self.core25k_reference_code
        return None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except InvalidOperation:
        return None
    return parsed if parsed.is_finite() else None


def _required(tool: object, fields: list[str], *, trade_scope: bool) -> bool:
    schema = getattr(tool, "input_schema", None)
    description = getattr(tool, "description", None)
    if not isinstance(schema, Mapping) or schema.get("type") != "object":
        return False
    required = schema.get("required")
    if not isinstance(required, list) or any(name not in required for name in fields):
        return False
    text = description.lower() if isinstance(description, str) else ""
    mentions_trade = "trade scope" in text or "requires the `trade` scope" in text
    return mentions_trade is trade_scope


def _rows(payload: Mapping[str, Any]) -> list[Mapping[str, Any]] | None:
    return _payload_rows(payload)


class HyroMcpTradingAdapter:
    """Fail-closed runtime and order/reconciliation boundary.

    STOP never cancels orders or closes positions implicitly. It only revokes
    new-entry authority. Risk-reducing operations must be separately explicit.
    """

    def __init__(
        self,
        *,
        config: HyroTradingConfig | None = None,
        credential_resolver: object | None = None,
        transport_factory: Callable[[HyroTradingConfig], ToolTransport] | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._config = config or HyroTradingConfig.from_environment()
        self._resolver = credential_resolver or EnvironmentHyroTradingCredentialResolver()
        self._transport_factory = transport_factory or self._official_transport
        self._clock = clock
        self._state_lock = RLock()
        self._submit_lock = RLock()
        self._state = HyroRuntimeState.STOPPED
        self._stop_epoch = 0
        self._transport: ToolTransport | None = None
        self._stage_public_id: str | None = None
        self._last_safe_code = "AUTOMATION_STOPPED"
        self._orders: dict[str, HyroOrderResult] = {}
        self._submitted_count = 0
        self._last_risk: HyroRiskAssessment | None = None

    def _official_transport(self, config: HyroTradingConfig) -> HyroMcpHttpTransport:
        return HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference=config.token_reference,
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
            ),
            self._resolver,
            allowed_tool_names=DISCOVERY_TOOLS,
        )

    @property
    def state(self) -> HyroRuntimeState:
        with self._state_lock:
            return self._state

    def status(self) -> dict[str, Any]:
        with self._state_lock:
            risk = self._last_risk
            observed_now = self._clock().astimezone(timezone.utc)
            risk_age = (
                max(0.0, (observed_now - risk.observed_at).total_seconds())
                if risk is not None else None
            )
            risk_stale = (
                risk_age is not None and risk_age > MAX_RISK_OBSERVATION_AGE_SECONDS
            )
            unresolved = [
                result for result in self._orders.values() if result.unresolved
            ]
            blockers: list[str] = []
            if not self._config.enabled:
                blockers.append("HYRO_AUTOMATION_DISABLED")
            elif not self._config.ready:
                blockers.append("HYRO_AUTOMATION_CONFIGURATION_INCOMPLETE")
            if self._state is not HyroRuntimeState.RUNNING:
                blockers.append("HYRO_AUTOMATION_NOT_RUNNING")
            if risk is None:
                blockers.append("HYRO_RISK_METRICS_UNCONFIRMED")
            elif not risk.allowed:
                blockers.append(risk.blocking_code() or "HYRO_RISK_BLOCKED")
            if risk_stale:
                blockers.append("HYRO_RISK_OBSERVATION_STALE")
            if unresolved:
                blockers.append("HYRO_UNRESOLVED_ORDER_RECONCILE_REQUIRED")
            entry_allowed = (
                self._config.ready
                and self._state is HyroRuntimeState.RUNNING
                and risk is not None
                and risk.allowed
                and not risk_stale
                and not unresolved
            )
            return {
                "runtimeState": self._state.value,
                "executionVenue": "HYRO_MCP",
                "executionMode": "EXTERNAL_SIMULATION",
                # Adapter authority (START/STOP) and actual entry eligibility
                # are deliberately separate: RUNNING can still be blocked by
                # unconfirmed risk or an unresolved order.
                "newOrderAllowed": self._state is HyroRuntimeState.RUNNING,
                "entryAllowed": entry_allowed,
                "targetIdentityVerified": self._stage_public_id is not None,
                "submittedOrderCount": self._submitted_count,
                "lastSafeCode": self._last_safe_code,
                "stopPolicy": "BLOCK_NEW_ONLY_EXISTING_ORDERS_AND_POSITIONS_UNCHANGED",
                "stopEpoch": self._stop_epoch,
                "unresolvedOrderCount": len(unresolved),
                "trialRulesState": risk.trial_official_state if risk else "UNCONFIRMED",
                "trialRulesCode": risk.trial_official_code if risk else "HYRO_RISK_METRICS_UNCONFIRMED",
                "core25kReferenceState": risk.core25k_reference_state if risk else "UNCONFIRMED",
                "core25kReferenceCode": risk.core25k_reference_code if risk else "HYRO_RISK_METRICS_UNCONFIRMED",
                "riskObservedAt": (
                    risk.observed_at.isoformat().replace("+00:00", "Z") if risk else None
                ),
                "riskObservationAgeSeconds": risk_age,
                "riskSourceTimestamp": risk.source_timestamp if risk else None,
                "riskSourceFreshness": "SOURCE_TIMESTAMP_UNCONFIRMED",
                "readWriteSeparation": self._config.read_write_separation,
                "fillReconciliationStatus": "UNCONFIRMED_OUTPUT_CONTRACT",
                "orderLinkIdSupport": "UNCONFIRMED_MCP_SCHEMA",
                "haltedReduceOnlyPolicy": "NO_AUTOMATIC_REDUCE_ONLY_UNCONFIRMED",
                "blockers": blockers,
            }

    def start(self) -> dict[str, Any]:
        with self._state_lock:
            if self._state is HyroRuntimeState.RUNNING:
                return self.status()
            if not self._config.enabled:
                raise HyroTradingError("HYRO_AUTOMATION_DISABLED")
            if not self._config.ready:
                raise HyroTradingError("HYRO_AUTOMATION_CONFIGURATION_INCOMPLETE")
            self._state = HyroRuntimeState.STARTING
            self._last_safe_code = "HYRO_AUTOMATION_STARTING"
        try:
            transport = self._transport_factory(self._config)
            discovery = transport.initialize_and_list_tools()
            tools = {tool.name: tool for tool in discovery.tools}
            contracts = {
                "get_challenge": (["challengePublicId"], False),
                "get_stage_metrics": (["stagePublicId"], False),
                "get_instruments": (["challengePublicId"], True),
                "preview_order": (["challengePublicId", "symbol", "side", "orderType", "qty"], True),
                "place_order": (["challengePublicId", "symbol", "side", "orderType", "qty"], True),
                "list_open_orders": (["challengePublicId"], True),
                "list_positions": (["challengePublicId"], True),
                "cancel_order": (["challengePublicId", "symbol"], True),
                "cancel_all_orders": (["challengePublicId"], True),
                "close_position": (["challengePublicId", "symbol"], True),
            }
            if any(not _required(tools.get(name), fields, trade_scope=scope) for name, (fields, scope) in contracts.items()):
                raise HyroTradingError("HYRO_TRADING_TOOL_CONTRACT_MISMATCH")
            challenge_id = self._config.trial_public_id
            challenge, _ = transport.call_tool_object(
                "get_challenge", {"challengePublicId": challenge_id},
            )
            if challenge.get("publicId") != challenge_id:
                raise HyroTradingError("HYRO_TRADING_CHALLENGE_ID_MISMATCH")
            status = str(challenge.get("status") or "").strip().lower()
            if status != "active":
                # HALTED/EXPIRED/FAILED/PASSED all revoke new-entry authority.
                raise HyroTradingError("HYRO_TRADING_CHALLENGE_NOT_ACTIVE")
            stage = challenge.get("currentStage")
            stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
            if not isinstance(stage_id, str) or not stage_id:
                raise HyroTradingError("HYRO_TRADING_STAGE_ID_UNCONFIRMED")
            metrics, _ = transport.call_tool_object(
                "get_stage_metrics", {"stagePublicId": stage_id, "period": "all"},
            )
            risk = self._assess_risk(metrics)
            self._store_risk(risk)
            if not risk.allowed:
                raise HyroTradingError(risk.blocking_code() or "HYRO_RISK_BLOCKED")
            with self._state_lock:
                self._transport = transport
                self._stage_public_id = stage_id
                self._state = HyroRuntimeState.RUNNING
                self._last_safe_code = "HYRO_AUTOMATION_RUNNING"
                return self.status()
        except HyroTradingError as error:
            with self._state_lock:
                self._state = HyroRuntimeState.BLOCKED
                self._last_safe_code = error.safe_code
            raise
        except Exception:
            with self._state_lock:
                self._state = HyroRuntimeState.BLOCKED
                self._last_safe_code = "HYRO_AUTOMATION_START_FAILED"
            raise HyroTradingError("HYRO_AUTOMATION_START_FAILED") from None

    def _store_risk(self, risk: HyroRiskAssessment) -> None:
        with self._state_lock:
            self._last_risk = risk

    def _assess_risk(self, metrics: Mapping[str, Any]) -> HyroRiskAssessment:
        observed_at = self._clock().astimezone(timezone.utc)
        equity = metrics.get("equityMetrics")
        if not isinstance(equity, Mapping):
            return HyroRiskAssessment(
                "UNCONFIRMED", "HYRO_RISK_METRICS_UNCONFIRMED",
                "UNCONFIRMED", "HYRO_RISK_METRICS_UNCONFIRMED",
                observed_at,
            )
        daily_used = _decimal(equity.get("currentDrawdown"))
        overall_used = _decimal(equity.get("currentLoss"))
        violations = metrics.get("violations")
        source_timestamp = metrics.get("observedAt") if isinstance(metrics.get("observedAt"), str) else None

        if not isinstance(violations, list):
            trial_state, trial_code = "UNCONFIRMED", "HYRO_TRIAL_VIOLATIONS_UNCONFIRMED"
        elif any(
            isinstance(row, Mapping) and str(row.get("severity") or "").lower() == "failed"
            for row in violations
        ):
            trial_state, trial_code = "BLOCKED", "HYRO_TRIAL_RULE_FAILED"
        else:
            trial_state, trial_code = "PASS", "HYRO_TRIAL_RULES_PASS"

        # Core 25K is an additional conservative reference guard, separate from
        # the provider's Trial rules which remain server-authoritative.
        if daily_used is None or overall_used is None or daily_used < 0 or overall_used < 0:
            core_state, core_code = "UNCONFIRMED", "HYRO_RISK_METRICS_UNCONFIRMED"
        elif daily_used >= Decimal("750"):
            core_state, core_code = "BLOCKED", "HYRO_CORE_DAILY_LOSS_GUARD"
        elif overall_used >= Decimal("1250"):
            core_state, core_code = "BLOCKED", "HYRO_CORE_MAXIMUM_LOSS_GUARD"
        else:
            core_state, core_code = "PASS", "HYRO_CORE_25K_REFERENCE_PASS"

        return HyroRiskAssessment(
            trial_state, trial_code, core_state, core_code, observed_at, source_timestamp,
        )

    def stop(self) -> dict[str, Any]:
        """Revoke new-entry authority without waiting for in-flight I/O."""

        with self._state_lock:
            self._state = HyroRuntimeState.STOPPING
            self._stop_epoch += 1
            self._state = HyroRuntimeState.STOPPED
            self._last_safe_code = "HYRO_AUTOMATION_STOPPED_NEW_ORDERS_BLOCKED"
            return self.status()

    def submit_strategy_order(self, order: HyroStrategyOrder) -> HyroOrderResult:
        with self._submit_lock:
            with self._state_lock:
                prior = self._orders.get(order.client_order_id)
                if prior is not None:
                    if prior.state is HyroOrderState.UNKNOWN:
                        return self._reconcile_unknown(order)
                    return prior
                if self._state is not HyroRuntimeState.RUNNING or self._transport is None:
                    return self._remember(
                        order, HyroOrderState.REJECTED,
                        "HYRO_NEW_ORDER_BLOCKED_STOPPED",
                    )
                # M1 / H2 residual: a new client_order_id is not a way to bypass
                # an unresolved prior execution.  Any order still SUBMITTED /
                # RECONCILED_OPEN / UNKNOWN blocks a fresh entry (matches the
                # ``entryAllowed`` flag in ``status()``) until it is reconciled.
                unresolved_others = [
                    result.client_order_id
                    for result in self._orders.values()
                    if result.unresolved
                ]
                if unresolved_others:
                    return self._remember(
                        order, HyroOrderState.REJECTED,
                        "HYRO_UNRESOLVED_ORDER_RECONCILE_REQUIRED",
                    )
                transport = self._transport
                generation = self._stop_epoch

            try:
                self._refresh_identity_and_risk(transport)
                self._validate_instrument(transport, order)
                arguments: dict[str, Any] = {
                    "challengePublicId": self._config.trial_public_id,
                    "symbol": order.symbol,
                    "side": "Buy" if order.side == "BUY" else "Sell",
                    "orderType": "Market" if order.order_type == "MARKET" else "Limit",
                    "qty": str(order.quantity),
                    "reduceOnly": order.reduce_only,
                    "orderLinkId": order.client_order_id,
                }
                if order.limit_price is not None:
                    arguments["price"] = str(order.limit_price)
                transport.call_tool_object("preview_order", arguments)
            except HyroTradingError as error:
                return self._remember(order, HyroOrderState.REJECTED, error.safe_code)
            except (HyroMcpHttpError, PermissionError, TimeoutError):
                return self._remember(
                    order, HyroOrderState.UNKNOWN,
                    "HYRO_ORDER_RESULT_UNKNOWN_RECONCILE_REQUIRED",
                )
            except Exception:
                return self._remember(
                    order, HyroOrderState.UNKNOWN,
                    "HYRO_ORDER_RESULT_UNKNOWN_RECONCILE_REQUIRED",
                )

            # STOP received while preview/risk reads were running: the order
            # intent must not cross the send boundary.
            with self._state_lock:
                if self._stop_epoch != generation or self._state is not HyroRuntimeState.RUNNING:
                    return self._remember(
                        order, HyroOrderState.REJECTED,
                        "HYRO_NEW_ORDER_BLOCKED_STOPPED",
                    )

            try:
                payload, _ = transport.call_tool_object("place_order", arguments)
            except (HyroMcpHttpError, PermissionError, TimeoutError):
                return self._remember(
                    order, HyroOrderState.UNKNOWN,
                    "HYRO_ORDER_RESULT_UNKNOWN_RECONCILE_REQUIRED",
                )
            except Exception:
                return self._remember(
                    order, HyroOrderState.UNKNOWN,
                    "HYRO_ORDER_RESULT_UNKNOWN_RECONCILE_REQUIRED",
                )

            with self._state_lock:
                self._submitted_count += 1
            matched, venue_order_id = self._payload_matches_client_order(
                payload, order.client_order_id,
            )
            if matched:
                submitted = self._remember(
                    order, HyroOrderState.SUBMITTED,
                    "HYRO_ORDER_SUBMITTED_IDENTITY_CONFIRMED",
                    identity=True, accepted=True, venue_order_id=venue_order_id,
                )
                return self._reconcile_submitted(transport, order, submitted)
            return self._remember(
                order, HyroOrderState.UNKNOWN,
                "HYRO_ORDER_IDENTITY_UNCONFIRMED",
                accepted=True,
            )

    def _refresh_identity_and_risk(self, transport: ToolTransport) -> None:
        challenge_id = self._config.trial_public_id
        challenge, _ = transport.call_tool_object(
            "get_challenge", {"challengePublicId": challenge_id},
        )
        stage = challenge.get("currentStage")
        stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
        if challenge.get("publicId") != challenge_id:
            raise HyroTradingError("HYRO_TRADING_CHALLENGE_ID_MISMATCH")
        if stage_id != self._stage_public_id:
            raise HyroTradingError("HYRO_TRADING_STAGE_ID_MISMATCH")
        if str(challenge.get("status") or "").strip().lower() != "active":
            raise HyroTradingError("HYRO_TRADING_CHALLENGE_NOT_ACTIVE")
        metrics, _ = transport.call_tool_object(
            "get_stage_metrics", {"stagePublicId": stage_id, "period": "all"},
        )
        risk = self._assess_risk(metrics)
        self._store_risk(risk)
        if not risk.allowed:
            raise HyroTradingError(risk.blocking_code() or "HYRO_RISK_BLOCKED")

    def _validate_instrument(self, transport: ToolTransport, order: HyroStrategyOrder) -> None:
        payload, _ = transport.call_tool_object(
            "get_instruments", {
                "challengePublicId": self._config.trial_public_id,
                "symbol": order.symbol,
            },
        )
        rows = _rows(payload)
        if rows is None:
            raise HyroTradingError("HYRO_INSTRUMENT_CONTRACT_UNCONFIRMED")
        matches = [row for row in rows if row.get("symbol") == order.symbol]
        if len(matches) != 1:
            raise HyroTradingError("HYRO_INSTRUMENT_IDENTITY_UNCONFIRMED")
        row = matches[0]
        constraints = _instrument_constraints(row)
        step = constraints.qty_step
        minimum = constraints.min_order_qty
        maximum = (
            constraints.max_market_order_qty
            if order.order_type == "MARKET" else constraints.max_order_qty
        )
        if constraints.missing_fields or step is None or minimum is None or maximum is None:
            raise HyroTradingError("HYRO_INSTRUMENT_LIMITS_UNCONFIRMED")
        if order.quantity < minimum or order.quantity > maximum or order.quantity % step != 0:
            raise HyroTradingError("HYRO_ORDER_QUANTITY_REJECTED")

    @staticmethod
    def _payload_matches_client_order(
        payload: Mapping[str, Any], client_id: str,
    ) -> tuple[bool, str | None]:
        candidates: list[Mapping[str, Any]] = [payload]
        for name in ("result", "data", "order"):
            nested = payload.get(name)
            if isinstance(nested, Mapping):
                candidates.append(nested)
        for row in candidates:
            if row.get("orderLinkId") != client_id:
                continue
            order_id = row.get("orderId")
            if isinstance(order_id, str) and order_id:
                return True, order_id
        return False, None

    def _reconcile_submitted(
        self,
        transport: ToolTransport,
        order: HyroStrategyOrder,
        submitted: HyroOrderResult,
    ) -> HyroOrderResult:
        """Read-only reconciliation. Never promotes disappearance to a fill."""

        try:
            open_payload, _ = transport.call_tool_object(
                "list_open_orders", {
                    "challengePublicId": self._config.trial_public_id,
                    "symbol": order.symbol,
                    "limit": 50,
                },
            )
            open_rows = _rows(open_payload)
            if open_rows is not None and any(
                row.get("orderLinkId") == order.client_order_id for row in open_rows
            ):
                return self._remember(
                    order, HyroOrderState.RECONCILED_OPEN,
                    "HYRO_ORDER_RECONCILED_OPEN",
                    identity=True, accepted=True,
                    venue_order_id=submitted.venue_order_id,
                )
            position_state = self._observe_position(transport, order)
        except Exception:
            return submitted
        # The order vanished from the open list, but no fill tool is confirmed.
        # Keep the order ambiguous; record a separately-observed position only.
        return self._remember(
            order, HyroOrderState.UNKNOWN,
            "HYRO_ORDER_NOT_FOUND_INCONCLUSIVE",
            accepted=submitted.order_accepted,
            identity=submitted.order_identity_confirmed,
            venue_order_id=submitted.venue_order_id,
            position_state=position_state,
        )

    def _observe_position(
        self, transport: ToolTransport, order: HyroStrategyOrder,
    ) -> HyroPositionState:
        try:
            position_payload, _ = transport.call_tool_object(
                "list_positions", {
                    "challengePublicId": self._config.trial_public_id,
                    "symbol": order.symbol,
                },
            )
        except Exception:
            return HyroPositionState.UNKNOWN
        position_rows = _rows(position_payload)
        if position_rows is None:
            return HyroPositionState.UNKNOWN
        if any((_decimal(row.get("size")) or Decimal("0")) != 0 for row in position_rows):
            return HyroPositionState.OBSERVED
        return HyroPositionState.UNKNOWN

    def _reconcile_unknown(self, order: HyroStrategyOrder) -> HyroOrderResult:
        # Never re-submit an ambiguous order. Reconciliation is read-only.
        with self._state_lock:
            submitted = self._orders[order.client_order_id]
            transport = self._transport
        if transport is None:
            return submitted
        return self._reconcile_submitted(transport, order, submitted)

    def _remember(
        self,
        order: HyroStrategyOrder,
        state: HyroOrderState,
        safe_code: str,
        *,
        identity: bool = False,
        accepted: bool = False,
        venue_order_id: str | None = None,
        position_state: HyroPositionState = HyroPositionState.UNKNOWN,
    ) -> HyroOrderResult:
        with self._state_lock:
            result = HyroOrderResult(
                client_order_id=order.client_order_id,
                state=state,
                safe_code=safe_code,
                observed_at=self._clock().astimezone(timezone.utc),
                order_accepted=accepted,
                order_identity_confirmed=identity,
                venue_order_id=venue_order_id,
                fill_state=HyroFillState.UNKNOWN,
                position_state=position_state,
                stop_epoch=self._stop_epoch,
            )
            self._orders[order.client_order_id] = result
            self._last_safe_code = safe_code
            return result
