"""Session entrypoint wiring for the Hyro strategy autopilot candidate.

This module is the *connection* between the existing session safety layer and
the market-selection -> Microstructure Edge -> MM -> Hyro cycle:

* the symbol universe is read through :class:`HyroUniverseProvider` (official
  ``get_instruments`` contract, explicit restricted/full coverage),
* market data is supplied by an explicit producer boundary (synthetic, saved
  replay, or a registered live observation source) whose venue is a separate
  attribute from the execution venue,
* the cycle itself reuses ``hyro_market_strategy_cycle`` (real ranking, real
  strategy, real MM, real shared ``ExecutionIntent``, real Hyro adapter),
* durable state, one-process lock, unresolved-journal guard, loss budget and
  continuation rule reuse ``hyro_session_runner`` / ``hyro_bounded_trial_runner``.

No credential, network or mutation is exercised by importing this module.  The
only transport that can mutate is the caller-supplied one, and observation /
replay entrypoints wrap it in a transport that structurally rejects every
mutation tool.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Callable, Mapping, Sequence

from backend.execution.adapter_contracts import (
    AdapterCapabilities,
    BoundExecutionRequest,
    ExecutionIntent,
    ExecutionOperation,
    OrderSide,
    OrderType,
)
from backend.execution.hyro_mcp_trading_adapter import (
    TRADING_TOKEN_ENV,
    HyroMcpTradingAdapter,
    HyroTradingConfig,
)
from backend.execution.hyro_read_payload import next_cursor, rows as _payload_rows
from backend.prop_trading.hyro_bounded_trial_runner import (
    unresolved_prior_execution,
)
from backend.prop_trading.hyro_market_strategy_cycle import (
    CYCLE_BLOCKED,
    CYCLE_HELD,
    CYCLE_NO_EXECUTABLE_SYMBOL,
    CYCLE_NO_TRADE,
    CYCLE_NO_VALID_QUANTITY,
    CYCLE_UNKNOWN,
    DECISION_ENTER,
    AccountView,
    CycleExecutionPort,
    MarketDataProducer,
    MarketObservation,
    PositionView,
    StrategyCycleReport,
    SubmissionView,
    UniverseSnapshot,
    apply_cycle_result_to_budget,
    can_start_next_cycle,
    evaluate_position_exit,
    filter_observations_to_universe,
    plan_entry_decision,
    run_strategy_cycle,
    validate_market_provenance,
)
from backend.prop_trading.hyro_session_runner import (
    CYCLE_STATUS_BLOCKED,
    CYCLE_STATUS_COMPLETED,
    CYCLE_STATUS_RUNNING,
    CYCLE_STATUS_UNKNOWN,
    MODE_NEW,
    MODE_RECONCILE,
    MODE_RESUME,
    SESSION_STATUS_ACTIVE,
    SessionError,
    SessionLock,
    SessionStore,
    _utc,
    _decimal,
    _iso,
    _parse_time,
    cycle_id_for,
    execution_id_for,
    new_session_state,
)
from backend.prop_trading.hyro_strategy_order_bridge import HyroExecutionAdapter
from backend.prop_trading.hyro_execution_journal import HyroExecutionJournal


SESSION_MODE_OBSERVATION = "observation"
SESSION_MODE_REPLAY = "replay"
SESSION_MODE_SYNTHETIC = "synthetic"
SESSION_MODES = frozenset(
    {SESSION_MODE_OBSERVATION, SESSION_MODE_REPLAY, SESSION_MODE_SYNTHETIC}
)

MUTATION_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage",
    "preview_order",
})
READ_ONLY_TOOLS = frozenset({
    "get_challenge", "get_stage_metrics", "get_instruments",
    "list_open_orders", "list_positions", "get_stage_trades",
})

SAFETY_STOP_EXIT = "SAFETY_STOP_EXIT"
SAFETY_LOSS_BUDGET_EXIT = "SAFETY_LOSS_BUDGET_EXIT"
SAFETY_DEADLINE_EXIT = "SAFETY_DEADLINE_EXIT"
SAFETY_SESSION_BOUND_EXIT = "SAFETY_SESSION_BOUND_EXIT"


class MutationForbidden(RuntimeError):
    """Raised before any mutation call on an observation/replay boundary."""


class ObservationOnlyTransport:
    """Transport boundary that cannot express a mutation.

    The allowlist is a hard structural gate: a tool name that is not an
    explicit read tool is rejected before it reaches the wrapped transport.
    This is deliberately not a boolean flag the caller can bypass at the call
    site.
    """

    read_only = True

    def __init__(
        self, transport: Any, *,
        allowed_read_tools: Sequence[str] = tuple(READ_ONLY_TOOLS),
    ) -> None:
        self._transport = transport
        self._allowed = frozenset(allowed_read_tools)
        self.rejected = []

    def initialize_and_list_tools(self):
        return self._transport.initialize_and_list_tools()

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        if name in MUTATION_TOOLS or name not in self._allowed:
            self.rejected.append(name)
            raise MutationForbidden(f"MUTATION_FORBIDDEN:{name}")
        return self._transport.call_tool_object(name, arguments)


@dataclass(frozen=True)
class StrategySessionPolicy:
    """Durable strategy-session policy; keeps the approved upper bounds."""

    max_cycles: int = 3
    max_session_seconds: int = 600
    max_monitor_seconds: int = 30
    loss_budget_usdt: Decimal = Decimal("1")
    notional_cap: Decimal = Decimal("100")
    leverage: Decimal = Decimal("1")
    risk_per_trade_pct: Decimal = Decimal("0.50")
    assumed_adverse_percent: Decimal = Decimal("1.0")
    single_symbol_exposure_pct: Decimal = Decimal("10")
    symbol_allowlist: tuple[str, ...] = ("BTCUSDT",)
    session_mode: str = SESSION_MODE_OBSERVATION

    def __post_init__(self) -> None:
        if self.session_mode not in SESSION_MODES:
            raise ValueError("invalid session mode")
        if not 1 <= self.max_cycles <= 3:
            raise ValueError("max_cycles must be within 1..3")
        if self.max_session_seconds < 1 or self.max_monitor_seconds < 1:
            raise ValueError("time bounds must be positive")
        for name in (
            "loss_budget_usdt", "notional_cap", "leverage",
            "risk_per_trade_pct", "assumed_adverse_percent",
            "single_symbol_exposure_pct",
        ):
            value = getattr(self, name)
            if not isinstance(value, Decimal) or not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be a positive Decimal")
        if self.leverage != Decimal("1"):
            raise ValueError("only 1x is approved")

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": "STRATEGY_AUTOPILOT_CANDIDATE",
            "sessionMode": self.session_mode,
            "symbolAllowlist": list(self.symbol_allowlist),
            "maxCycles": self.max_cycles,
            "maxSessionSeconds": self.max_session_seconds,
            "maxMonitorSeconds": self.max_monitor_seconds,
            "lossBudgetUsdt": str(self.loss_budget_usdt),
            "notionalCap": str(self.notional_cap),
            "leverage": str(self.leverage),
            "riskPerTradePct": str(self.risk_per_trade_pct),
            "assumedAdversePercent": str(self.assumed_adverse_percent),
            "singleSymbolExposurePct": str(self.single_symbol_exposure_pct),
        }


def decide_safety_exit(
    *,
    now: datetime,
    deadline_at: datetime | None,
    loss_budget_remaining: Decimal | None,
    stop_requested: bool = False,
    session_bound_reached: bool = False,
) -> str | None:
    """Return a safety-exit reason; never a strategy EXIT."""

    now = _utc(now)
    if stop_requested:
        return SAFETY_STOP_EXIT
    if loss_budget_remaining is not None and loss_budget_remaining <= 0:
        return SAFETY_LOSS_BUDGET_EXIT
    if deadline_at is not None and now >= _utc(deadline_at):
        return SAFETY_DEADLINE_EXIT
    if session_bound_reached:
        return SAFETY_SESSION_BOUND_EXIT
    return None


def _read_paginated(
    transport: Any, name: str, arguments: Mapping[str, Any], *,
    max_pages: int = 10,
) -> tuple[list[Mapping[str, Any]] | None, int, str]:
    collected: list[Mapping[str, Any]] = []
    cursor: str | None = None
    seen: set[str] = set()
    pages = 0
    while pages < max_pages:
        args = dict(arguments)
        if cursor is not None:
            args["cursor"] = cursor
        payload, _format = transport.call_tool_object(name, args)
        if not isinstance(payload, Mapping) or "nextPageCursor" not in payload:
            return None, pages, "HYRO_READ_PAGING_UNCONFIRMED"
        page = _payload_rows(payload)
        if page is None:
            return None, pages, "HYRO_READ_CONTAINER_UNCONFIRMED"
        pages += 1
        collected.extend(page)
        following = next_cursor(payload)
        if following in (None, ""):
            return collected, pages, "CONFIRMED"
        following_text = str(following)
        if following_text in seen:
            return None, pages, "HYRO_READ_PAGING_UNCONFIRMED"
        seen.add(following_text)
        cursor = following_text
    return None, pages, "HYRO_READ_PAGE_LIMIT_EXCEEDED"


class HyroStrategySessionPorts(CycleExecutionPort):
    """Real read/adapter path with an explicit mutation boundary."""

    def __init__(
        self,
        *,
        transport: Any,
        trial_public_id: str,
        identity: Any,
        producer: MarketDataProducer,
        clock: Callable[[], datetime],
        allow_mutations: bool,
        capabilities: AdapterCapabilities | None = None,
        journal: HyroExecutionJournal | None = None,
    ) -> None:
        self.transport = transport
        self.trial_public_id = trial_public_id
        self.producer = producer
        self.clock = clock
        self.allow_mutations = bool(allow_mutations)
        self.mutations_attempted = 0
        # A mutating session must have the same durable pre-send record as the
        # engine route.  Without it a crash between send and result could
        # resend an ambiguous order, so mutation is refused instead.
        self._journal = journal
        self._started = False
        self._mcp = HyroMcpTradingAdapter(
            config=HyroTradingConfig(True, TRADING_TOKEN_ENV, trial_public_id),
            transport_factory=lambda _config: transport,
            clock=clock,
        )
        self._execution = HyroExecutionAdapter(
            self._mcp, identity, trial_public_id=trial_public_id, clock=clock,
            capabilities=capabilities, journal=journal,
        )

    def start(self) -> None:
        if not self._started:
            self._mcp.start()
            self._started = True

    def list_symbols(self) -> Sequence[str]:
        return tuple()

    def read_account(self) -> AccountView:
        now = self.clock()
        try:
            challenge, _ = self.transport.call_tool_object(
                "get_challenge", {"challengePublicId": self.trial_public_id},
            )
        except Exception:
            return AccountView(
                complete=False, observed_at=now, equity=None, current_loss=None,
                violation_count=None, target_active=False, positions=(),
                open_order_count=None, reasons=("ACCOUNT_CHALLENGE_READ_FAILED",),
            )
        stage = challenge.get("currentStage") if isinstance(challenge, Mapping) else None
        stage_id = stage.get("publicId") if isinstance(stage, Mapping) else None
        if not isinstance(stage_id, str) or not stage_id:
            return AccountView(
                complete=False, observed_at=now, equity=None, current_loss=None,
                violation_count=None, target_active=False, positions=(),
                open_order_count=None, reasons=("ACCOUNT_STAGE_UNKNOWN",),
            )
        try:
            metrics, _ = self.transport.call_tool_object(
                "get_stage_metrics",
                {"stagePublicId": stage_id, "period": "all"},
            )
            positions_rows, _pages, positions_reason = _read_paginated(
                self.transport, "list_positions",
                {"challengePublicId": self.trial_public_id},
            )
            open_rows, _opages, open_reason = _read_paginated(
                self.transport, "list_open_orders",
                {"challengePublicId": self.trial_public_id},
            )
        except Exception:
            return AccountView(
                complete=False, observed_at=now, equity=None, current_loss=None,
                violation_count=None, target_active=False, positions=(),
                open_order_count=None, reasons=("ACCOUNT_READ_FAILED",),
            )
        reasons: list[str] = []
        if positions_rows is None:
            reasons.append(positions_reason)
        if open_rows is None:
            reasons.append(open_reason)
        equity_metrics = (
            metrics.get("equityMetrics") if isinstance(metrics, Mapping) else None
        )
        equity = None
        current_loss = None
        violations = None
        if isinstance(equity_metrics, Mapping):
            equity = _first_decimal(
                equity_metrics, ("equity", "currentEquity", "balance", "accountBalance"),
            )
            current_loss = _decimal(equity_metrics.get("currentLoss"))
            raw_violations = metrics.get("violations")
            if isinstance(raw_violations, list):
                violations = len(raw_violations)
            elif type(equity_metrics.get("violationCount")) is int:
                violations = int(equity_metrics["violationCount"])
        else:
            reasons.append("ACCOUNT_METRICS_UNKNOWN")
        positions: list[PositionView] = []
        if positions_rows is not None:
            for row in positions_rows:
                size = _decimal(row.get("size"))
                if size is None:
                    reasons.append("ACCOUNT_POSITION_SIZE_UNKNOWN")
                    break
                if size == 0:
                    continue
                side = str(
                    row.get("positionSide") or row.get("side") or ""
                ).strip().upper()
                positions.append(PositionView(
                    symbol=str(row.get("symbol") or "").strip().upper(),
                    side=side,
                    size=size,
                    entry_price=_decimal(
                        row.get("entryPrice")
                        if row.get("entryPrice") is not None
                        else row.get("avgPrice")
                    ),
                    opened_at=_decimal(
                        row.get("openedAt")
                        if row.get("openedAt") is not None
                        else row.get("createdAt")
                    ),
                ))
        target_active = (
            isinstance(challenge, Mapping)
            and str(challenge.get("status") or "").strip().lower() == "active"
        )
        return AccountView(
            complete=not reasons,
            observed_at=now,
            equity=equity,
            current_loss=current_loss,
            violation_count=violations,
            target_active=target_active,
            positions=tuple(positions),
            open_order_count=(len(open_rows) if open_rows is not None else None),
            reasons=tuple(dict.fromkeys(reasons)),
        )

    def read_market(self, symbol: str) -> MarketObservation | None:
        return self.producer.produce([symbol], now=self.clock()).get(symbol.upper())

    def _forbid(self) -> None:
        self.mutations_attempted += 1
        raise MutationForbidden("MUTATION_FORBIDDEN_BY_SESSION_MODE")

    def submit_entry(
        self, *, symbol: str, side: str, quantity: Decimal,
        client_order_id: str, strategy_state: Mapping[str, Any],
        runtime_context: Mapping[str, Any],
    ) -> SubmissionView:
        if not self.allow_mutations:
            self._forbid()
        if self._journal is None:
            self.mutations_attempted += 1
            raise MutationForbidden("DURABLE_JOURNAL_REQUIRED")
        self.start()
        intent = ExecutionIntent(
            account_id=self._execution.binding.identity.account_id,
            client_order_id=client_order_id,
            operation=ExecutionOperation.ENTRY,
            instrument_id=symbol,
            side=OrderSide(side),
            order_type=OrderType.MARKET,
            quantity=Decimal(quantity),
            reduce_only=False,
            created_at=self.clock(),
        )
        try:
            result = self._execution.submit_order(
                BoundExecutionRequest(self._execution.binding, intent)
            )
        except Exception:
            return SubmissionView(
                status="UNKNOWN", order_link_id=client_order_id,
                order_attempted=True, order_accepted=False,
                reason="ORDER_SUBMIT_EXCEPTION", venuesymbol=symbol,
            )
        status = result.result.status.value
        attempted = status in ("SUCCEEDED", "UNKNOWN")
        return SubmissionView(
            status=status,
            order_link_id=client_order_id,
            order_attempted=attempted,
            order_accepted=status == "SUCCEEDED",
            reason=None if status != "UNKNOWN" else "ORDER_UNKNOWN",
            venuesymbol=symbol,
        )

    def close_position(self, symbol: str) -> SubmissionView:
        if not self.allow_mutations:
            self._forbid()
        try:
            payload, _ = self.transport.call_tool_object(
                "close_position",
                {"challengePublicId": self.trial_public_id, "symbol": symbol},
            )
        except Exception:
            return SubmissionView(
                status="UNKNOWN", order_link_id="close",
                order_attempted=True, order_accepted=False,
                reason="CLOSE_UNKNOWN", venuesymbol=symbol,
            )
        accepted = False
        if isinstance(payload, Mapping):
            for name in ("accepted", "closed", "success"):
                if payload.get(name) is True:
                    accepted = True
                    break
            if str(payload.get("status") or "").strip().lower() in (
                "closed", "filled", "accepted", "succeeded",
            ):
                accepted = True
        if not accepted:
            return SubmissionView(
                status="UNKNOWN", order_link_id="close",
                order_attempted=True, order_accepted=False,
                reason="CLOSE_ACCEPTANCE_UNCONFIRMED", venuesymbol=symbol,
            )
        return SubmissionView(
            status="SUCCEEDED", order_link_id="close",
            order_attempted=True, order_accepted=True,
            reason=None, venuesymbol=symbol,
        )


def _first_decimal(payload: Mapping[str, Any], names: Sequence[str]) -> Decimal | None:
    for name in names:
        value = _decimal(payload.get(name))
        if value is not None:
            return value
    return None


def _json_safe_gate(gate: Any) -> Any:
    """Keep the durable cycle record JSON-safe without changing evidence."""

    if not isinstance(gate, Mapping):
        return gate
    safe: dict[str, Any] = {}
    for key, value in gate.items():
        if isinstance(value, tuple):
            safe[key] = list(value)
        elif isinstance(value, Mapping):
            safe[key] = _json_safe_gate(value)
        else:
            safe[key] = value
    return safe


def _new_cycle_entry(session_id: str, index: int) -> dict[str, Any]:
    cycle_id = cycle_id_for(session_id, index)
    return {
        "cycleId": cycle_id,
        "index": index,
        "executionId": execution_id_for(session_id, cycle_id),
        "status": CYCLE_STATUS_RUNNING,
        "mode": None,
        "symbol": None,
        "side": None,
        "quantity": None,
        "selectionStatus": None,
        "signalAction": None,
        "decision": None,
        "safetyExit": None,
        "flat": None,
        "mutationCounts": {"place": 0, "cancel": 0, "close": 0},
        "startedAt": None,
        "completedAt": None,
    }


def _load_or_create(
    *, store: SessionStore, mode: str, policy: StrategySessionPolicy,
    target_binding_key: str, clock: Callable[[], datetime],
) -> dict[str, Any]:
    existing = store.load()
    if existing is None:
        if mode != MODE_NEW:
            raise SessionError("HYRO_SESSION_STATE_MISSING")
        _assert_no_unresolved(store=store, binding=target_binding_key)
        state = new_session_state(
            policy=policy, target_binding_key=target_binding_key, now=clock(),
        )
        state["counters"].update({"evaluations": 0, "completedTrades": 0})
        store.save(state)
        return state
    if mode == MODE_NEW:
        if existing.get("status") == SESSION_STATUS_ACTIVE:
            raise SessionError("HYRO_SESSION_ALREADY_ACTIVE")
        if existing.get("pendingCycleId") is not None:
            raise SessionError("HYRO_SESSION_PENDING_CYCLE")
        _assert_no_unresolved(store=store, binding=target_binding_key)
        store.archive(existing)
        state = new_session_state(
            policy=policy, target_binding_key=target_binding_key, now=clock(),
        )
        state["counters"].update({"evaluations": 0, "completedTrades": 0})
        store.save(state)
        return state
    if existing.get("targetBindingKey") != target_binding_key:
        raise SessionError("HYRO_SESSION_TARGET_BINDING_MISMATCH")
    if existing.get("policy") != policy.to_dict():
        raise SessionError("HYRO_SESSION_POLICY_MISMATCH")
    existing["launchCount"] = int(existing.get("launchCount", 0)) + 1
    store.save(existing)
    return existing


def _assert_no_unresolved(*, store: SessionStore, binding: str) -> None:
    blocker = unresolved_prior_execution(
        store.current_path.parent.parent, binding=binding,
    )
    if blocker is not None:
        raise SessionError(
            "HYRO_SESSION_PRIOR_EXECUTION_UNRESOLVED", detail={"journal": blocker},
        )


def _observation_producer_kinds(session_mode: str) -> tuple[str, ...]:
    if session_mode == SESSION_MODE_OBSERVATION:
        return ("SYNTHETIC", "SAVED_REPLAY", "LIVE_OBSERVATION")
    if session_mode == SESSION_MODE_REPLAY:
        return ("SAVED_REPLAY", "SYNTHETIC")
    return ("SYNTHETIC", "SAVED_REPLAY")


def _record_cycle(
    state: dict[str, Any], cycle: dict[str, Any], report: StrategyCycleReport,
    *, completed_at: datetime,
) -> None:
    cycle["status"] = (
        CYCLE_STATUS_UNKNOWN if report.status == CYCLE_UNKNOWN
        else CYCLE_STATUS_COMPLETED
    )
    cycle["symbol"] = report.symbol
    cycle["side"] = report.side
    cycle["quantity"] = str(report.quantity) if report.quantity is not None else None
    cycle["selectionStatus"] = report.selection.status if report.selection else None
    cycle["signalAction"] = report.signal.action if report.signal else None
    cycle["decision"] = report.status
    cycle["safetyExit"] = report.safety_exit
    cycle["flat"] = report.flat
    cycle["mutationCounts"] = dict(report.mutations)
    cycle["completedAt"] = _iso(_utc(completed_at))


def _account_loss_delta(
    before: AccountView | None, after: AccountView | None,
) -> tuple[Decimal | None, bool, str]:
    if (
        before is None or after is None
        or not before.complete or not after.complete
        or before.current_loss is None or after.current_loss is None
    ):
        return None, False, "UNKNOWN"
    return -(after.current_loss - before.current_loss), True, "CURRENT_LOSS_DELTA"


def _snapshot_observations(
    *,
    universe: UniverseSnapshot,
    producer: MarketDataProducer,
    now: datetime,
    allowed_kinds: Sequence[str],
    previous_sequences: Mapping[str, int] | None = None,
) -> tuple[tuple[MarketObservation, ...], dict[str, list[str]]]:
    symbols = universe.execution_symbols
    if not symbols:
        return (), {}
    produced = producer.produce(symbols, now=now)
    accepted: list[MarketObservation] = []
    rejections: dict[str, list[str]] = {}
    for symbol in symbols:
        observation = produced.get(symbol.upper())
        if observation is None:
            rejections[symbol] = ["MARKET_DATA_NOT_PRODUCED"]
            continue
        blockers = list(validate_market_provenance(
            observation, now=now, allowed_producer_kinds=allowed_kinds,
            previous_sequence=(previous_sequences or {}).get(symbol.upper()),
        ))
        if observation.symbol.upper() != symbol.upper():
            blockers.append("MARKET_SYMBOL_MISMATCH")
        if blockers:
            rejections[symbol] = blockers
            continue
        accepted.append(observation)
    filtered = filter_observations_to_universe(accepted, universe)
    return filtered, rejections


def _evaluate_only_cycle(
    *,
    ports: HyroStrategySessionPorts,
    observations: Sequence[MarketObservation],
    now: datetime,
    policy: StrategySessionPolicy,
    loss_budget_remaining: Decimal | None,
    risk_budget_remaining: Decimal | None,
    provider_selection: Any = None,
) -> StrategyCycleReport:
    """Decision-only cycle: no mutation API can be reached from here."""

    account = ports.read_account()
    report = StrategyCycleReport(status=CYCLE_BLOCKED, reason="ACCOUNT_UNKNOWN")
    if not account.complete:
        report.reason = account.reasons[0] if account.reasons else "ACCOUNT_READ_INCOMPLETE"
        return report
    positions = tuple(p for p in account.positions if p.size != 0)
    if positions:
        position = positions[0]
        observation = ports.read_market(position.symbol)
        exit_view = evaluate_position_exit(
            observation=observation, position=position, now=now,
        )
        return StrategyCycleReport(
            status=CYCLE_HELD, reason=exit_view.reason or "HOLD",
            symbol=position.symbol, side=position.side, exit=exit_view,
        )
    decision = plan_entry_decision(
        observations, account=account, now=now, policy=policy,
        loss_budget_remaining=loss_budget_remaining,
        risk_budget_remaining=risk_budget_remaining,
        provider_selection=provider_selection,
    )
    if decision.status == DECISION_ENTER:
        status = CYCLE_NO_TRADE  # no send in observation mode
        reason = "OBSERVATION_ONLY_ENTRY_READY"
    elif decision.status == "NO_TRADE":
        status = CYCLE_NO_TRADE
        reason = decision.reason
    elif decision.status == "NO_EXECUTABLE_SYMBOL":
        status = CYCLE_NO_EXECUTABLE_SYMBOL
        reason = decision.reason
    elif decision.status == "NO_VALID_QUANTITY":
        status = CYCLE_NO_VALID_QUANTITY
        reason = decision.reason
    else:
        status = CYCLE_BLOCKED
        reason = decision.reason
    return StrategyCycleReport(
        status=status, reason=reason, selection=decision.selection,
        signal=decision.signal, sizing=decision.sizing,
        symbol=decision.symbol, side=decision.side, quantity=decision.quantity,
    )


def run_strategy_session(
    *,
    store: SessionStore,
    mode: str,
    session_mode: str,
    universe_provider: Any,
    producer: MarketDataProducer,
    ports: HyroStrategySessionPorts | None,
    policy: StrategySessionPolicy,
    target_binding_key: str,
    expected_binding_key: str | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    stop_requested: bool = False,
    risk_budget_remaining: Decimal | None = None,
    max_universe_age_seconds: int = 120,
    max_observations: int | None = None,
    provider_selection_runtime: Any = None,
) -> dict[str, Any]:
    if mode not in (MODE_NEW, MODE_RESUME, MODE_RECONCILE):
        raise SessionError("HYRO_SESSION_MODE_INVALID")
    if session_mode not in SESSION_MODES:
        raise SessionError("HYRO_SESSION_STRATEGY_MODE_INVALID")
    if expected_binding_key is not None and target_binding_key != expected_binding_key:
        raise SessionError("HYRO_SESSION_TARGET_BINDING_MISMATCH")
    if ports is None:
        raise SessionError("HYRO_SESSION_PORTS_REQUIRED")
    if session_mode != SESSION_MODE_SYNTHETIC and ports.allow_mutations:
        raise SessionError("HYRO_SESSION_MUTATION_TRANSPORT_FORBIDDEN")

    with SessionLock(store.lock_path):
        state = _load_or_create(
            store=store, mode=mode, policy=policy,
            target_binding_key=target_binding_key, clock=clock,
        )
        report: dict[str, Any] = {
            "sessionId": state["sessionId"],
            "targetBindingKey": target_binding_key,
            "mode": mode,
            "sessionMode": session_mode,
            "startedAt": _iso(clock()),
            "evaluations": [],
            "cycles": list(state.get("cycles", [])),
            "counters": dict(state.get("counters", {})),
            "loss": dict(state.get("loss", {})),
            "status": state.get("status"),
            "stopReason": state.get("stopReason"),
        }

        pending = state.get("pendingCycleId")
        if pending is not None:
            if mode != MODE_RESUME:
                state["status"] = "STOPPED"
                state["stopReason"] = "HYRO_SESSION_RESTART_RECONCILED_NO_AUTO_RESUME"
                store.save(state)
                report["status"] = state["status"]
                report["stopReason"] = state["stopReason"]
                return report
            state["status"] = "STOPPED"
            state["stopReason"] = "HYRO_SESSION_PENDING_CYCLE"
            store.save(state)
            report["status"] = state["status"]
            report["stopReason"] = state["stopReason"]
            return report

        if state.get("status") != SESSION_STATUS_ACTIVE:
            report.update(_tail(state))
            return report

        now = clock()
        try:
            universe = universe_provider.fetch(now=now)
        except Exception:
            universe = UniverseSnapshot(
                status="UNKNOWN_UNIVERSE", scope="REGISTERED_ALLOWLIST",
                source="HYRO_MCP:get_instruments",
                account_scope="ACCOUNT_TRIAL_SCOPED", observed_at=now,
                complete=False, provider_complete=False, instruments=(),
                rejections={}, pages=0, notes=("UNIVERSE_READ_FAILED",),
            )
        report["universe"] = universe.to_dict()
        if not universe.is_fresh(now, max_age_seconds=max_universe_age_seconds):
            state["status"] = "STOPPED"
            state["stopReason"] = "HYRO_SESSION_UNIVERSE_STALE"
            store.save(state)
            report.update(_tail(state))
            return report
        if not universe.execution_symbols:
            state["status"] = "STOPPED"
            state["stopReason"] = "HYRO_SESSION_NO_EXECUTABLE_UNIVERSE"
            store.save(state)
            report.update(_tail(state))
            return report

        allowed_kinds = _observation_producer_kinds(session_mode)
        observations_limit = (
            max_observations if max_observations is not None else policy.max_cycles
        )
        last_sequence: dict[str, int] = {}
        last_symbol: str | None = None
        while True:
            now = clock()
            counters = state["counters"]
            evaluations = int(counters.get("evaluations", 0))
            deadline_at = _parse_time(state.get("deadlineAt"))
            remaining = (
                None if state["loss"].get("unknown")
                else _decimal(state["loss"].get("remainingUsdt"))
            )
            account = ports.read_account()
            position_open = bool(
                account.complete and any(p.size != 0 for p in account.positions)
            )
            session_bound = (
                int(counters.get("cyclesAttempted", 0)) >= policy.max_cycles
                or evaluations >= observations_limit
            )
            safety_reason = decide_safety_exit(
                now=now, deadline_at=deadline_at,
                loss_budget_remaining=remaining,
                stop_requested=stop_requested,
                session_bound_reached=session_bound and position_open,
            )
            if not position_open:
                if evaluations >= observations_limit:
                    state["status"] = "COMPLETE"
                    state["stopReason"] = None
                    store.save(state)
                    break
                allowed, reason = can_start_next_cycle(
                    loss=state["loss"],
                    pending_cycle=state.get("pendingCycleId") is not None,
                    cycles_attempted=int(counters.get("cyclesAttempted", 0)),
                    max_cycles=policy.max_cycles,
                    now=now, deadline_at=deadline_at,
                    max_monitor_seconds=policy.max_monitor_seconds,
                )
                if not allowed:
                    state["status"] = (
                        "COMPLETE" if reason == "HYRO_SESSION_MAX_CYCLES"
                        else "STOPPED"
                    )
                    state["stopReason"] = (
                        None if reason == "HYRO_SESSION_MAX_CYCLES" else reason
                    )
                    store.save(state)
                    break

            observations, producer_rejections = _snapshot_observations(
                universe=universe, producer=producer, now=now,
                allowed_kinds=allowed_kinds,
                previous_sequences=last_sequence,
            )
            for observation in observations:
                if observation.sequence is not None:
                    last_sequence[observation.symbol.upper()] = observation.sequence
            provider_selection = None
            provider_gate = None
            if provider_selection_runtime is not None and not position_open:
                provider_selection = provider_selection_runtime.evaluate(
                    account=account, universe=universe,
                    observations=observations, now=now,
                )
                provider_gate = provider_selection_runtime.revalidate(
                    provider_selection, account=account,
                    observations=observations, universe=universe, now=now,
                )
                if not provider_gate.get("actionable", False):
                    provider_selection = provider_selection_runtime.block(
                        provider_selection, provider_gate.get("reasons", ()),
                    )
            index = int(counters.get("cyclesAttempted", 0)) + 1
            cycle = _new_cycle_entry(state["sessionId"], index)
            cycle["mode"] = session_mode
            cycle["startedAt"] = _iso(now)
            cycle["providerSelectionStatus"] = (
                provider_selection.status.value
                if provider_selection is not None else None
            )
            cycle["providerSelectedSymbol"] = (
                provider_selection.selected_symbol
                if provider_selection is not None else None
            )
            cycle["providerSelectionGate"] = _json_safe_gate(provider_gate)
            if position_open:
                cycle["symbol"] = account.positions[0].symbol
            state["cycles"].append(cycle)
            counters["cyclesAttempted"] = index
            counters["evaluations"] = evaluations + 1
            state["pendingCycleId"] = cycle["cycleId"]
            store.save(state)

            before = account
            if session_mode != SESSION_MODE_SYNTHETIC or mode == MODE_RECONCILE:
                result = _evaluate_only_cycle(
                    ports=ports, observations=observations, now=now,
                    policy=policy, loss_budget_remaining=remaining,
                    risk_budget_remaining=risk_budget_remaining,
                    provider_selection=provider_selection,
                )
                if position_open and safety_reason is not None:
                    result.safety_exit = safety_reason
                    result.reason = safety_reason
            else:
                result = run_strategy_cycle(
                    ports=ports, observations=observations, now=now,
                    policy=policy,
                    previous_symbol=(
                        cycle.get("symbol") if position_open else last_symbol
                    ),
                    loss_budget_remaining=remaining,
                    risk_budget_remaining=risk_budget_remaining,
                    safety_exit_reason=safety_reason,
                    provider_selection=provider_selection,
                )
            after = ports.read_account()
            if result.symbol is not None:
                last_symbol = result.symbol
            _record_cycle(state, cycle, result, completed_at=clock())
            cycle["producerRejections"] = {
                key: list(value) for key, value in producer_rejections.items()
            }
            report["evaluations"].append({"cycleId": cycle["cycleId"], **result.to_dict()})
            report["providerSelection"] = (
                provider_selection.to_dict()
                if provider_selection is not None else None
            )
            report["providerSelectionGate"] = provider_gate

            if result.status == CYCLE_UNKNOWN:
                state["loss"]["unknown"] = True
                state["loss"]["remainingUsdt"] = None
                state["pendingCycleId"] = cycle["cycleId"]
                cycle["status"] = CYCLE_STATUS_UNKNOWN
                state["status"] = "STOPPED"
                state["stopReason"] = result.reason
                try:
                    store.save(state)
                except Exception:
                    report["statePersisted"] = False
                break

            state["pendingCycleId"] = None
            flat = bool(result.flat)
            if flat and result.mutations.get("close"):
                net_pnl, complete, attribution = _account_loss_delta(before, after)
                state["loss"] = apply_cycle_result_to_budget(
                    state["loss"], net_pnl=net_pnl, complete=complete,
                    cycle_id=cycle["cycleId"],
                    budget_usdt=policy.loss_budget_usdt,
                )
                cycle["realizedNetPnl"] = (
                    str(net_pnl) if net_pnl is not None else None
                )
                cycle["pnlAttribution"] = attribution
                if complete:
                    counters["completedTrades"] = int(
                        counters.get("completedTrades", 0)
                    ) + 1
            if result.mutations.get("place"):
                counters["newOrders"] = int(counters.get("newOrders", 0)) + 1
            if result.mutations.get("close"):
                counters["closes"] = int(counters.get("closes", 0)) + 1
            if result.status == CYCLE_BLOCKED:
                cycle["status"] = CYCLE_STATUS_BLOCKED
            try:
                store.save(state)
            except Exception:
                report["statePersisted"] = False
                state["status"] = "STOPPED"
                state["stopReason"] = "HYRO_SESSION_STATE_WRITE_FAILED"
                break
            if result.status == CYCLE_BLOCKED:
                state["status"] = "STOPPED"
                state["stopReason"] = result.reason
                store.save(state)
                break
        report.update(_tail(state))
        return report


def _tail(state: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "status": state.get("status"),
        "stopReason": state.get("stopReason"),
        "sessionId": state.get("sessionId"),
        "cycles": list(state.get("cycles", [])),
        "counters": dict(state.get("counters", {})),
        "loss": dict(state.get("loss", {})),
        "pendingCycleId": state.get("pendingCycleId"),
        "deadlineAt": state.get("deadlineAt"),
        "updatedAt": state.get("updatedAt"),
    }
