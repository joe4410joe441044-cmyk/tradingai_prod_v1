"""Bounded, session-based Hyro Free Trial acceptance coordinator.

This is a thin session layer over the already-accepted one-cycle
``BoundedTrialCoordinator``.  It does not add a strategy loop and it does not
replace the normal BOT manager, shared execution contract, money-management
risk-budget contract or Hyro adapter.  It only:

* identifies one explicitly started trial session and its bounded cycles,
* keeps the cycle counters, loss budget and time budget durable across
  restarts without silently issuing a fresh trading allowance,
* evaluates the existing MM risk-budget contract and official Trial facts
  before each send,
* reuses the one-cycle coordinator for send / position reconciliation /
  bounded reduce-only close / FLAT confirmation,
* records the observable net PnL and equity after each cycle without
  zero-filling unknown values.

No credential or raw provider identifier is ever written here.  Only the
salted target binding key and value-free evidence are persisted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import uuid
from typing import Any, Callable, Mapping, Protocol, Sequence

from backend.execution.hyro_read_payload import rows as _payload_rows
from backend.prop_trading.hyro_state_paths import hyro_state_root
from backend.money_management.loss_execution_guard_models import (
    LossExecutionEntryDecision,
    LossExecutionOperation,
)
from backend.money_management.loss_execution_integration import (
    LossExecutionAdmissionReason,
    LossExecutionAdmissionResult,
)
from backend.money_management.models import MoneyManagementConfig
from backend.money_management.position_risk import calculate_risk_budget
from backend.prop_trading.hyro_bounded_trial_runner import (
    AttemptJournal,
    BoundedTrialCoordinator,
    BoundedTrialError,
    CloseAttemptJournal,
    InstrumentGate,
    Preflight,
    ReadSnapshot,
    assess_validity,
    cycle_client_order_id,
    target_binding_key,
    unresolved_prior_execution,
    validate_execution_id,
)


REPO_ROOT = Path(__file__).resolve().parents[2]
SESSION_ROOT = hyro_state_root() / "hyro_sessions"
CURRENT_SESSION_PATH = SESSION_ROOT / "current_session.json"
SESSION_LOCK_PATH = SESSION_ROOT / ".session.lock"

SESSION_ID_PATTERN = re.compile(r"^hyro-session-[a-z0-9][a-z0-9-]{7,63}$")
CYCLE_ID_PATTERN = re.compile(r"^hyro-cycle-[a-z0-9][a-z0-9-]{7,63}$")

SESSION_VERSION = 1
SESSION_STATUS_ACTIVE = "ACTIVE"
SESSION_STATUS_STOPPED = "STOPPED"
SESSION_STATUS_COMPLETE = "COMPLETE"
SESSION_STATUSES = frozenset(
    {SESSION_STATUS_ACTIVE, SESSION_STATUS_STOPPED, SESSION_STATUS_COMPLETE}
)

CYCLE_STATUS_PENDING = "PENDING"
CYCLE_STATUS_RUNNING = "RUNNING"
CYCLE_STATUS_COMPLETED = "COMPLETED"
CYCLE_STATUS_BLOCKED = "BLOCKED"
CYCLE_STATUS_UNKNOWN = "UNKNOWN"
CYCLE_STATUS_ABANDONED = "ABANDONED_NO_SEND"
CYCLE_STATUSES = frozenset(
    {
        CYCLE_STATUS_PENDING,
        CYCLE_STATUS_RUNNING,
        CYCLE_STATUS_COMPLETED,
        CYCLE_STATUS_BLOCKED,
        CYCLE_STATUS_UNKNOWN,
        CYCLE_STATUS_ABANDONED,
    }
)

MODE_NEW = "new"
MODE_RESUME = "resume"
MODE_RECONCILE = "reconcile"
MODES = frozenset({MODE_NEW, MODE_RESUME, MODE_RECONCILE})

MM_ALLOW = "ALLOW"
MM_BLOCK = "BLOCK"
MM_UNKNOWN = "UNKNOWN"

# The conservative risk estimate used for the session budget.  It is a model
# assumption, never a guaranteed stop: a MARKET order plus a bounded close can
# lose more than the estimate.  Provider values always take precedence where
# they exist.
DEFAULT_ASSUMED_ADVERSE_PERCENT = Decimal("1.0")
SLIPPAGE_RESERVE_PERCENT = Decimal("0.05")
MAX_MM_OBSERVATION_AGE_SECONDS = 90
HISTORY_PAGE_SIZE = 100
MAX_HISTORY_PAGES = 20
MATCH_WINDOW_BEFORE = timedelta(minutes=5)
MATCH_WINDOW_AFTER = timedelta(minutes=1)


class SessionError(RuntimeError):
    """Fail-closed session error carrying a value-free safe code."""

    def __init__(self, safe_code: str, *, detail: Mapping[str, Any] | None = None) -> None:
        self.safe_code = safe_code
        self.detail = dict(detail) if isinstance(detail, Mapping) else None
        super().__init__(safe_code)


class ToolTransport(Protocol):
    def call_tool_object(self, name: str, arguments: Mapping[str, Any]): ...


@dataclass(frozen=True)
class SessionPolicy:
    symbol: str = "BTCUSDT"
    side: str = "BUY"
    order_type: str = "MARKET"
    quantity: Decimal = Decimal("0.001")
    leverage: Decimal = Decimal("1")
    notional_cap: Decimal = Decimal("100")
    max_cycles: int = 3
    max_concurrent_positions: int = 1
    max_new_orders_per_cycle: int = 1
    max_cancels_per_cycle: int = 1
    max_closes_per_cycle: int = 1
    max_monitor_seconds: int = 30
    max_session_seconds: int = 600
    loss_budget_usdt: Decimal = Decimal("1")
    risk_per_trade_pct: Decimal = Decimal("0.50")
    single_symbol_exposure_pct: Decimal = Decimal("10")
    assumed_adverse_percent: Decimal = DEFAULT_ASSUMED_ADVERSE_PERCENT

    def __post_init__(self) -> None:
        if self.side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if self.order_type != "MARKET":
            raise ValueError("only MARKET is supported")
        for name in (
            "quantity", "leverage", "notional_cap", "loss_budget_usdt",
            "risk_per_trade_pct", "single_symbol_exposure_pct",
            "assumed_adverse_percent",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, Decimal):
                raise TypeError(f"{name} must be Decimal")
            if not value.is_finite() or value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.max_cycles < 1 or self.max_cycles > 3:
            raise ValueError("max_cycles must be within the approved 1..3 bound")
        for name in (
            "max_concurrent_positions", "max_new_orders_per_cycle",
            "max_cancels_per_cycle", "max_closes_per_cycle",
            "max_monitor_seconds", "max_session_seconds",
        ):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.symbol != "BTCUSDT":
            raise ValueError("only BTCUSDT is approved")
        if self.leverage != Decimal("1"):
            raise ValueError("only 1x is approved")

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "orderType": self.order_type,
            "quantity": str(self.quantity),
            "leverage": str(self.leverage),
            "notionalCap": str(self.notional_cap),
            "maxCycles": self.max_cycles,
            "maxConcurrentPositions": self.max_concurrent_positions,
            "maxNewOrdersPerCycle": self.max_new_orders_per_cycle,
            "maxCancelsPerCycle": self.max_cancels_per_cycle,
            "maxClosesPerCycle": self.max_closes_per_cycle,
            "maxMonitorSeconds": self.max_monitor_seconds,
            "maxSessionSeconds": self.max_session_seconds,
            "lossBudgetUsdt": str(self.loss_budget_usdt),
            "riskPerTradePct": str(self.risk_per_trade_pct),
            "singleSymbolExposurePct": str(self.single_symbol_exposure_pct),
            "assumedAdversePercent": str(self.assumed_adverse_percent),
        }


DEFAULT_SESSION_POLICY = SessionPolicy()


def _json_default(value: object) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Path):
        return str(value)
    raise TypeError(f"Object of type {type(value).__name__} is not JSON serializable")


def _utc(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return _utc(value).isoformat().replace("+00:00", "Z")


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return _utc(parsed) if parsed.tzinfo is not None else None


def _decimal(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _first_decimal(payload: Mapping[str, Any], names: Sequence[str]) -> Decimal | None:
    for name in names:
        value = _decimal(payload.get(name))
        if value is not None:
            return value
    return None


def _fsync_directory(directory: Path) -> None:
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)


def atomic_write_json(path: Path, payload: Mapping[str, Any]) -> Path:
    """Serialize fully, then publish atomically so a failure keeps the original."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    body = (
        json.dumps(payload, sort_keys=True, default=_json_default) + "\n"
    ).encode("utf-8")
    temporary = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
        _fsync_directory(path.parent)
        return path
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise SessionError("HYRO_SESSION_STATE_CORRUPT")
        result[key] = value
    return result


def load_session_state(path: Path) -> dict[str, Any] | None:
    path = Path(path)
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
        payload = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
    except SessionError:
        raise
    except Exception:
        raise SessionError("HYRO_SESSION_STATE_CORRUPT") from None
    if not isinstance(payload, Mapping):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    validate_session_state(payload)
    return dict(payload)


def validate_session_state(state: Mapping[str, Any]) -> None:
    if not isinstance(state, Mapping):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    if state.get("version") != SESSION_VERSION:
        raise SessionError("HYRO_SESSION_STATE_VERSION_UNSUPPORTED")
    session_id = state.get("sessionId")
    if not isinstance(session_id, str) or not SESSION_ID_PATTERN.fullmatch(session_id):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    if state.get("status") not in SESSION_STATUSES:
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    binding = state.get("targetBindingKey")
    if not isinstance(binding, str) or not re.fullmatch(r"[a-f0-9]{16,64}", binding):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    for name in ("revision", "sequence"):
        value = state.get(name)
        if type(value) is not int or value < 1:
            raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    policy = state.get("policy")
    if not isinstance(policy, Mapping):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    cycles = state.get("cycles")
    if not isinstance(cycles, list):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    for cycle in cycles:
        if not isinstance(cycle, Mapping):
            raise SessionError("HYRO_SESSION_STATE_CORRUPT")
        cycle_id = cycle.get("cycleId")
        if not isinstance(cycle_id, str) or not CYCLE_ID_PATTERN.fullmatch(cycle_id):
            raise SessionError("HYRO_SESSION_STATE_CORRUPT")
        if cycle.get("status") not in CYCLE_STATUSES:
            raise SessionError("HYRO_SESSION_STATE_CORRUPT")
        validate_execution_id(cycle.get("executionId"))
    counters = state.get("counters")
    if not isinstance(counters, Mapping):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    for name in (
        "cyclesAttempted", "cyclesCompleted", "newOrders", "cancels", "closes",
    ):
        value = counters.get(name)
        if type(value) is not int or value < 0:
            raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    loss = state.get("loss")
    if not isinstance(loss, Mapping):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    if not isinstance(loss.get("budgetUsdt"), str):
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")
    if type(loss.get("unknown")) is not bool:
        raise SessionError("HYRO_SESSION_STATE_CORRUPT")


class SessionStore:
    def __init__(self, root: Path = SESSION_ROOT) -> None:
        self.root = Path(root)
        self.current_path = self.root / "current_session.json"
        self.lock_path = self.root / ".session.lock"

    def load(self) -> dict[str, Any] | None:
        return load_session_state(self.current_path)

    def save(self, state: Mapping[str, Any]) -> Path:
        validate_session_state(state)
        return atomic_write_json(self.current_path, state)

    def archive(self, state: Mapping[str, Any]) -> Path | None:
        session_id = state.get("sessionId")
        if not isinstance(session_id, str):
            return None
        path = self.root / f"{session_id}.json"
        if path.exists():
            return path
        return atomic_write_json(path, state)


class SessionLock:
    """Process/account-unit exclusion for one explicit session launch."""

    def __init__(self, path: Path = SESSION_LOCK_PATH) -> None:
        self.path = Path(path)
        self._handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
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
            raise SessionError("HYRO_SESSION_ALREADY_ACTIVE") from None
        return self

    def __exit__(self, *_exc) -> None:
        if self._handle is not None:
            fcntl.flock(self._handle.fileno(), fcntl.LOCK_UN)
            self._handle.close()
            self._handle = None


def new_session_id(now: datetime) -> str:
    stamp = _utc(now).strftime("%Y%m%dt%H%M%Sz").lower()
    session_id = f"hyro-session-{stamp}-{uuid.uuid4().hex[:8]}"
    if not SESSION_ID_PATTERN.fullmatch(session_id):
        raise SessionError("HYRO_SESSION_ID_INVALID")
    return session_id


def cycle_id_for(session_id: str, index: int) -> str:
    cycle_id = f"hyro-cycle-{session_id[-8:]}-{index:02d}"
    if not CYCLE_ID_PATTERN.fullmatch(cycle_id):
        raise SessionError("HYRO_CYCLE_ID_INVALID")
    return cycle_id


def execution_id_for(session_id: str, cycle_id: str) -> str:
    digest = hashlib.sha256(
        f"{session_id}|{cycle_id}".encode("utf-8")
    ).hexdigest()[:24]
    execution_id = f"hyro-exec-{digest}"
    return validate_execution_id(execution_id)


def send_journal_path(execution_id: str) -> Path:
    return (
        hyro_state_root()
        / f"cc_hyro_exec_{execution_id}_send_attempt.json"
    )


def close_journal_path(execution_id: str) -> Path:
    return (
        hyro_state_root()
        / f"cc_hyro_exec_{execution_id}_close_attempt.json"
    )


def new_session_state(
    *, policy: SessionPolicy, target_binding_key: str, now: datetime,
) -> dict[str, Any]:
    now = _utc(now)
    session_id = new_session_id(now)
    return {
        "version": SESSION_VERSION,
        "sessionId": session_id,
        "targetBindingKey": target_binding_key,
        "status": SESSION_STATUS_ACTIVE,
        "stopReason": None,
        "createdAt": _iso(now),
        "updatedAt": _iso(now),
        "deadlineAt": _iso(now + timedelta(seconds=policy.max_session_seconds)),
        "policy": policy.to_dict(),
        "cycles": [],
        "counters": {
            "cyclesAttempted": 0,
            "cyclesCompleted": 0,
            "newOrders": 0,
            "cancels": 0,
            "closes": 0,
        },
        "loss": {
            "budgetUsdt": str(policy.loss_budget_usdt),
            "realizedNetLossUsdt": "0",
            "remainingUsdt": str(policy.loss_budget_usdt),
            "unknown": False,
        },
        "pendingCycleId": None,
        "launchCount": 0,
        "revision": 1,
        "sequence": 1,
    }


@dataclass(frozen=True)
class SessionMmDecision:
    decision: str
    reason: str
    details: tuple[str, ...]
    admission: LossExecutionAdmissionResult | None
    observed: Mapping[str, Any]

    @property
    def allowed(self) -> bool:
        return self.decision == MM_ALLOW


def _admission(
    *, decision: str, reason: str, now: datetime, revision: int, sequence: int,
    detail_reason: str | None = None,
) -> LossExecutionAdmissionResult:
    if decision == MM_ALLOW:
        return LossExecutionAdmissionResult(
            operation=LossExecutionOperation.NEW_BUY,
            decision=LossExecutionEntryDecision.ALLOW,
            allowed=True,
            reason=LossExecutionAdmissionReason.ENTRY_ALLOWED,
            generated_at=now,
            revision=max(1, int(revision)),
            sequence=max(1, int(sequence)),
            accepted=True,
        )
    return LossExecutionAdmissionResult(
        operation=LossExecutionOperation.NEW_BUY,
        decision=(
            LossExecutionEntryDecision.BLOCK
            if decision == MM_BLOCK
            else LossExecutionEntryDecision.UNKNOWN
        ),
        allowed=False,
        reason=(
            LossExecutionAdmissionReason.MONEY_MANAGEMENT_BLOCKED
            if decision == MM_BLOCK
            else LossExecutionAdmissionReason.MONEY_MANAGEMENT_UNKNOWN
        ),
        generated_at=now,
        revision=None,
        sequence=None,
        detail_reason=detail_reason or reason,
    )


def evaluate_session_entry(
    *,
    snapshot: ReadSnapshot | None,
    instrument: InstrumentGate | None,
    policy: SessionPolicy,
    state: Mapping[str, Any],
    expected_binding_key: str,
    now: datetime,
    pre_eval_at: datetime | None = None,
    max_observation_age_seconds: int = MAX_MM_OBSERVATION_AGE_SECONDS,
) -> SessionMmDecision:
    """Evaluate the existing MM risk-budget contract plus official Trial facts.

    With ``instrument=None`` only the pre-send (no-preview) checks run.  The
    authoritative call is made from the coordinator's pre-send gate, where the
    freshly confirmed instrument gate is available.
    """

    now = _utc(now)
    observed: dict[str, Any] = {
        "instrumentChecked": instrument is not None,
        "equity": None,
        "currentLoss": None,
        "remainingLossBudget": state.get("loss", {}).get("remainingUsdt"),
        "notional": None,
        "riskAmount": None,
        "riskBudgetRemaining": None,
    }
    revision = int(state.get("revision") or 1)
    sequence = int(state.get("sequence") or 1)

    def result(decision: str, reason: str, details: Sequence[str] = ()) -> SessionMmDecision:
        if decision == MM_ALLOW:
            admission = _admission(
                decision=MM_ALLOW, reason=reason, now=now,
                revision=revision, sequence=sequence,
            )
        else:
            admission = _admission(
                decision=decision, reason=reason, now=now,
                revision=revision, sequence=sequence, detail_reason=reason,
            )
        return SessionMmDecision(
            decision=decision, reason=reason, details=tuple(details),
            admission=admission, observed=dict(observed),
        )

    if snapshot is None:
        return result(MM_UNKNOWN, "HYRO_SESSION_MM_SNAPSHOT_UNAVAILABLE")
    if not snapshot.identity_verified:
        return result(MM_BLOCK, "HYRO_SESSION_TARGET_MISMATCH")
    if snapshot.target_key != expected_binding_key:
        return result(MM_BLOCK, "HYRO_SESSION_TARGET_MISMATCH")
    if state.get("targetBindingKey") != expected_binding_key:
        return result(MM_BLOCK, "HYRO_SESSION_TARGET_MISMATCH")

    validity = assess_validity(snapshot, now)
    if validity.hard_reasons:
        return result(MM_BLOCK, validity.hard_reasons[0], validity.reasons)
    if validity.unknown_reasons:
        return result(MM_UNKNOWN, validity.unknown_reasons[0], validity.reasons)

    positions = snapshot.data.get("positions") or []
    for row in positions:
        size = _decimal(row.get("size"))
        if size is None:
            return result(MM_UNKNOWN, "HYRO_SESSION_POSITION_SIZE_UNKNOWN")
        if size != 0:
            return result(MM_BLOCK, "HYRO_SESSION_POSITION_PRESENT")
    opens = snapshot.data.get("openOrders") or []
    if opens:
        return result(MM_BLOCK, "HYRO_SESSION_OPEN_ORDERS_PRESENT")

    metrics = snapshot.data.get("metrics")
    if not isinstance(metrics, Mapping):
        return result(MM_UNKNOWN, "HYRO_SESSION_RISK_METRICS_UNKNOWN")
    current_loss = _decimal(metrics.get("currentLoss"))
    if current_loss is None or current_loss < 0:
        return result(MM_UNKNOWN, "HYRO_SESSION_CURRENT_LOSS_UNKNOWN")
    violations = metrics.get("violationCount")
    if type(violations) is not int:
        return result(MM_UNKNOWN, "HYRO_SESSION_VIOLATIONS_UNKNOWN")
    if violations != 0:
        return result(MM_BLOCK, "HYRO_SESSION_TRIAL_VIOLATION")
    equity = _first_decimal(
        metrics, ("equity", "currentEquity", "balance", "accountBalance"),
    )
    if equity is None or equity <= 0:
        return result(MM_UNKNOWN, "HYRO_SESSION_EQUITY_UNKNOWN")
    observed["equity"] = str(equity)
    observed["currentLoss"] = str(current_loss)

    loss = state.get("loss")
    if not isinstance(loss, Mapping):
        return result(MM_UNKNOWN, "HYRO_SESSION_LOSS_BUDGET_UNKNOWN")
    if loss.get("unknown") is True:
        return result(MM_UNKNOWN, "HYRO_SESSION_LOSS_BUDGET_UNKNOWN")
    remaining = _decimal(loss.get("remainingUsdt"))
    realized = _decimal(loss.get("realizedNetLossUsdt"))
    if remaining is None or realized is None:
        return result(MM_UNKNOWN, "HYRO_SESSION_LOSS_BUDGET_UNKNOWN")
    if remaining <= 0:
        return result(MM_BLOCK, "HYRO_SESSION_LOSS_BUDGET_EXHAUSTED")

    if instrument is None:
        return result(MM_ALLOW, "HYRO_SESSION_MM_PREFLIGHT_PASS")

    if pre_eval_at is not None:
        age = (now - _utc(pre_eval_at)).total_seconds()
        if age < 0 or age > max_observation_age_seconds:
            return result(MM_UNKNOWN, "HYRO_SESSION_MM_SNAPSHOT_STALE")
    if instrument.quantity != policy.quantity:
        return result(MM_BLOCK, "HYRO_SESSION_QUANTITY_MISMATCH")
    if instrument.reference_price <= 0 or instrument.notional <= 0:
        return result(MM_BLOCK, "HYRO_SESSION_NOTIONAL_UNKNOWN")
    if instrument.notional > policy.notional_cap:
        return result(MM_BLOCK, "HYRO_SESSION_NOTIONAL_CAP_EXCEEDED")
    if instrument.initial_margin is not None and instrument.initial_margin > policy.notional_cap:
        return result(MM_BLOCK, "HYRO_SESSION_MARGIN_CAP_EXCEEDED")
    observed["notional"] = str(instrument.notional)

    adverse_percent = policy.assumed_adverse_percent + SLIPPAGE_RESERVE_PERCENT
    risk_amount = instrument.notional * adverse_percent / Decimal("100")
    observed["riskAmount"] = str(risk_amount)
    risk_budget = calculate_risk_budget(
        capital=equity,
        risk_percent=policy.risk_per_trade_pct,
        current_risk_amount=Decimal("0"),
        reserved_risk_amount=realized,
    )
    if risk_budget.risk_budget_remaining is None:
        return result(MM_UNKNOWN, "HYRO_SESSION_RISK_BUDGET_UNKNOWN")
    observed["riskBudgetRemaining"] = str(risk_budget.risk_budget_remaining)
    if risk_amount > risk_budget.risk_budget_remaining:
        return result(MM_BLOCK, "HYRO_SESSION_RISK_BUDGET_EXCEEDED")
    if risk_amount > remaining:
        return result(MM_BLOCK, "HYRO_SESSION_SESSION_LOSS_BUDGET")
    exposure_cap = equity * policy.single_symbol_exposure_pct / Decimal("100")
    if instrument.notional > exposure_cap:
        return result(MM_BLOCK, "HYRO_SESSION_EXPOSURE_LIMIT")
    return result(MM_ALLOW, "HYRO_SESSION_MM_PASS")


@dataclass(frozen=True)
class HistoryLoss:
    complete: bool
    net_pnl: Decimal | None
    attribution: str
    candidate_count: int
    tool: str = "get_stage_trades"
    pages: int = 0


def _row_text(row: Mapping[str, Any], names: Sequence[str]) -> str | None:
    for name in names:
        value = row.get(name)
        if isinstance(value, (str, int, float, Decimal)) and not isinstance(value, bool):
            return str(value)
    return None


def read_history_loss(
    transport: ToolTransport,
    *,
    stage_id: str,
    since: datetime,
    until: datetime,
    policy: SessionPolicy,
    client_order_id: str | None = None,
    max_pages: int = MAX_HISTORY_PAGES,
    page_size: int = HISTORY_PAGE_SIZE,
) -> HistoryLoss:
    """Best-effort closed-trade read; never promotes attribute matches to identity."""

    rows: list[Mapping[str, Any]] = []
    pages = 0
    complete = False
    try:
        for page_number in range(1, max_pages + 1):
            payload, _format = transport.call_tool_object(
                "get_stage_trades",
                {
                    "stagePublicId": stage_id,
                    "period": "all",
                    "page": page_number,
                    "pageSize": page_size,
                },
            )
            if not isinstance(payload, Mapping):
                return HistoryLoss(False, None, "UNKNOWN", 0, pages=pages)
            page = _payload_rows(payload)
            if page is None:
                return HistoryLoss(False, None, "UNKNOWN", 0, pages=pages)
            pages += 1
            rows.extend(page)
            total = payload.get("totalPages")
            current = payload.get("page")
            if type(total) is int and type(current) is int:
                if current != page_number:
                    break
                if page_number >= total:
                    complete = total <= max_pages
                    break
            else:
                complete = True
                break
    except Exception:
        return HistoryLoss(False, None, "UNKNOWN", 0, pages=pages)

    candidates: list[tuple[Decimal, Mapping[str, Any]]] = []
    for row in rows:
        symbol = _row_text(row, ("symbol", "symbolName"))
        if symbol is None or symbol.upper() != policy.symbol:
            continue
        side = _row_text(row, ("side", "direction"))
        if side is None:
            continue
        normalized = side.strip().lower()
        expected = "buy" if policy.side == "BUY" else "sell"
        if normalized not in {expected, "long" if expected == "buy" else "short"}:
            continue
        quantity = _decimal(row.get("qty") if "qty" in row else row.get("quantity"))
        if quantity != policy.quantity:
            continue
        observed = _parse_time(
            row.get("observedTime") or row.get("time") or row.get("createdAt")
        )
        if observed is None or not (since <= observed <= until):
            continue
        net_pnl = _decimal(
            row.get("netPnl") if "netPnl" in row else row.get("pnl")
        )
        if net_pnl is None:
            continue
        candidates.append((net_pnl, row))

    if not candidates:
        return HistoryLoss(complete, None, "NO_MATCH_OBSERVED" if complete else "UNKNOWN", 0, pages=pages)
    identity_match = False
    if client_order_id:
        for _net, row in candidates:
            recorded = _row_text(
                row, ("orderLinkId", "order_link_id", "clientOrderId"),
            )
            if recorded == client_order_id:
                identity_match = True
                break
    # The most negative candidate is the conservative budget observation when
    # attribution cannot be proven.  It is explicitly not an identity claim.
    net_pnl = min(net for net, _row in candidates)
    attribution = (
        "CLIENT_ORDER_ID_MATCH" if identity_match else "ATTRIBUTE_CANDIDATE_ONLY"
    )
    return HistoryLoss(
        complete, net_pnl, attribution, len(candidates), pages=pages,
    )


class SessionCoordinator:
    """Run up to the approved number of cycles under one durable session."""

    def __init__(
        self,
        *,
        transport: ToolTransport,
        trial_public_id: str,
        expected_binding_key: str,
        driver_builder: Callable[[Preflight, LossExecutionAdmissionResult], Any],
        store: SessionStore | None = None,
        policy: SessionPolicy = DEFAULT_SESSION_POLICY,
        history_transport: ToolTransport | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        sleeper: Callable[[float], None] | None = None,
        confirmation_attempts: int = 3,
        confirmation_delay: float = 0.5,
    ) -> None:
        self.transport = transport
        self.trial_public_id = trial_public_id
        self.binding_key = target_binding_key(trial_public_id)
        self.expected_binding_key = expected_binding_key
        self.driver_builder = driver_builder
        self.store = store or SessionStore()
        self.policy = policy
        self.history_transport = history_transport or transport
        self.clock = clock
        self.sleeper = sleeper
        self.confirmation_attempts = confirmation_attempts
        self.confirmation_delay = confirmation_delay
        self._snapshot: ReadSnapshot | None = None
        self._pre_eval_at: datetime | None = None
        self._admission: LossExecutionAdmissionResult | None = None
        self._pending_stage_id: str | None = None
        self.state: dict[str, Any] | None = None

    # -- persistence -------------------------------------------------------
    def _save(self) -> None:
        if self.state is None:
            return
        self.state["updatedAt"] = _iso(self.clock())
        self.state["revision"] = int(self.state.get("revision", 1)) + 1
        self.state["sequence"] = int(self.state.get("sequence", 1)) + 1
        try:
            self.store.save(self.state)
        except Exception as error:
            # A failed durable write must stop the session before any send.
            reason = (
                error.safe_code
                if isinstance(error, SessionError)
                else "HYRO_SESSION_STATE_WRITE_FAILED"
            )
            raise SessionError(reason) from error

    def _load_or_create(self, mode: str) -> dict[str, Any]:
        existing = self.store.load()
        if existing is None:
            if mode != MODE_NEW:
                raise SessionError("HYRO_SESSION_STATE_MISSING")
            self._assert_no_unresolved_prior()
            state = new_session_state(
                policy=self.policy,
                target_binding_key=self.binding_key,
                now=self.clock(),
            )
            self.state = state
            self._save()
            return state
        if mode == MODE_NEW:
            if existing.get("status") == SESSION_STATUS_ACTIVE:
                raise SessionError("HYRO_SESSION_ALREADY_ACTIVE")
            if self._pending_cycle(existing) is not None:
                raise SessionError("HYRO_SESSION_PENDING_CYCLE")
            self._assert_no_unresolved_prior()
            self.store.archive(existing)
            state = new_session_state(
                policy=self.policy,
                target_binding_key=self.binding_key,
                now=self.clock(),
            )
            self.state = state
            self._save()
            return state
        if existing.get("targetBindingKey") != self.binding_key:
            raise SessionError("HYRO_SESSION_TARGET_BINDING_MISMATCH")
        # A restart must not expand the already-fixed session scope.
        if existing.get("policy") != self.policy.to_dict():
            raise SessionError("HYRO_SESSION_POLICY_MISMATCH")
        existing["launchCount"] = int(existing.get("launchCount", 0)) + 1
        self.state = existing
        self._save()
        return existing

    def _assert_no_unresolved_prior(self) -> None:
        blocker = unresolved_prior_execution(
            self.store.current_path.parent.parent,
            binding=self.binding_key,
        )
        if blocker is not None:
            raise SessionError(
                "HYRO_SESSION_PRIOR_EXECUTION_UNRESOLVED",
                detail={"journal": blocker},
            )

    # -- state helpers -----------------------------------------------------
    @staticmethod
    def _pending_cycle(state: Mapping[str, Any]) -> Mapping[str, Any] | None:
        pending_id = state.get("pendingCycleId")
        if not isinstance(pending_id, str):
            return None
        for cycle in state.get("cycles", []):
            if cycle.get("cycleId") == pending_id:
                return cycle
        return None

    @staticmethod
    def _cycle_terminal(cycle: Mapping[str, Any]) -> bool:
        return cycle.get("status") in (
            CYCLE_STATUS_COMPLETED, CYCLE_STATUS_BLOCKED, CYCLE_STATUS_ABANDONED,
        )

    def _deadline_reached(self, state: Mapping[str, Any], now: datetime) -> bool:
        deadline = _parse_time(state.get("deadlineAt"))
        if deadline is None:
            return True
        reserve = timedelta(seconds=self.policy.max_monitor_seconds + 15)
        return now + reserve >= deadline

    def _budget_remaining(self, state: Mapping[str, Any]) -> Decimal | None:
        loss = state.get("loss")
        if not isinstance(loss, Mapping) or loss.get("unknown") is True:
            return None
        return _decimal(loss.get("remainingUsdt"))

    def _can_continue(self, state: Mapping[str, Any], now: datetime) -> tuple[bool, str]:
        if state.get("status") != SESSION_STATUS_ACTIVE:
            return False, "HYRO_SESSION_NOT_ACTIVE"
        counters = state.get("counters") or {}
        if int(counters.get("cyclesCompleted", 0)) >= self.policy.max_cycles:
            return False, "HYRO_SESSION_MAX_CYCLES"
        # The continuation rules live in one shared function so the strategy
        # session layer cannot drift from the fixed-BUY session.
        from backend.prop_trading.hyro_market_strategy_cycle import (
            can_start_next_cycle,
        )

        return can_start_next_cycle(
            loss=state.get("loss") or {},
            pending_cycle=state.get("pendingCycleId") is not None,
            cycles_attempted=int(counters.get("cyclesAttempted", 0)),
            max_cycles=self.policy.max_cycles,
            now=now,
            deadline_at=_parse_time(state.get("deadlineAt")),
            max_monitor_seconds=self.policy.max_monitor_seconds,
        )

    # -- observation -------------------------------------------------------
    def _collect(self, *, include_preview: bool) -> ReadSnapshot:
        coordinator = self._cycle_coordinator()
        return coordinator.collect_read_only(include_preview=include_preview)

    def _cycle_coordinator(
        self, *, cycle: Mapping[str, Any] | None = None,
    ) -> BoundedTrialCoordinator:
        if cycle is not None:
            execution_id = cycle["executionId"]
            send_path = send_journal_path(execution_id)
            close_path = close_journal_path(execution_id)
            attempt_journal = AttemptJournal(send_path)
            close_journal = CloseAttemptJournal(close_path)
            gate = self._make_pre_send_gate(cycle)
        else:
            attempt_journal = None
            close_journal = None
            gate = None
            execution_id = None

        def driver_factory(preflight: Preflight):
            if self._admission is None:
                raise BoundedTrialError("HYRO_SESSION_MM_DECISION_MISSING")
            return self.driver_builder(preflight, self._admission)

        return BoundedTrialCoordinator(
            transport=self.transport,
            driver_factory=driver_factory,
            trial_public_id=self.trial_public_id,
            confirmed_expiry=None,
            clock=self.clock,
            attempt_journal=attempt_journal,
            close_journal=close_journal,
            execution_id=execution_id,
            approved_quantity=self.policy.quantity,
            sleeper=self.sleeper,
            confirmation_attempts=self.confirmation_attempts,
            confirmation_delay=self.confirmation_delay,
            monitor_deadline_seconds=self.policy.max_monitor_seconds,
            pre_send_gate=gate,
        )

    def _make_pre_send_gate(self, cycle: Mapping[str, Any]):
        def gate(preflight: Preflight) -> None:
            decision = evaluate_session_entry(
                snapshot=self._snapshot,
                instrument=preflight.instrument,
                policy=self.policy,
                state=self.state or {},
                expected_binding_key=self.expected_binding_key,
                now=self.clock(),
                pre_eval_at=self._pre_eval_at,
            )
            cycle["mmDecision"] = {
                "decision": decision.decision,
                "reason": decision.reason,
                "details": list(decision.details),
                "observed": dict(decision.observed),
                "decidedAt": _iso(self.clock()),
                "phase": "PRE_SEND",
            }
            if not decision.allowed:
                raise BoundedTrialError(decision.reason)
            self._admission = decision.admission
            self._pending_stage_id = preflight.stage_public_id
            cycle["orderLinkId"] = cycle_client_order_id(
                execution_id=cycle["executionId"],
                target_key=self.binding_key,
                quantity=self.policy.quantity,
            )
            cycle["referencePrice"] = str(preflight.instrument.reference_price)
            cycle["budgetSnapshot"] = {
                "lossBudgetUsdt": (self.state or {}).get("loss", {}).get("budgetUsdt"),
                "remainingUsdt": (self.state or {}).get("loss", {}).get("remainingUsdt"),
                "notional": str(preflight.instrument.notional),
                "riskEstimateUsdt": decision.observed.get("riskAmount"),
            }
            # Persist the cycle's stable order correlation id and budget before
            # the coordinator writes the send marker.
            self._save()

        return gate

    # -- cycle execution ---------------------------------------------------
    def _prepare_cycle(self, state: dict[str, Any]) -> dict[str, Any]:
        counters = state["counters"]
        index = int(counters["cyclesAttempted"]) + 1
        cycle_id = cycle_id_for(state["sessionId"], index)
        execution_id = execution_id_for(state["sessionId"], cycle_id)
        cycle = {
            "cycleId": cycle_id,
            "index": index,
            "executionId": execution_id,
            "status": CYCLE_STATUS_RUNNING,
            "sendState": "NOT_STARTED",
            "closeState": "NOT_STARTED",
            "orderLinkId": None,
            "quantity": str(self.policy.quantity),
            "referencePrice": None,
            "orderAcceptance": None,
            "positionObserved": None,
            "flat": None,
            "openOrderCount": None,
            "mutationCounts": {"place": 0, "cancel": 0, "close": 0},
            "mmDecision": None,
            "realizedNetPnl": None,
            "fees": None,
            "equityAfter": None,
            "currentLossAfter": None,
            "historyAttribution": "UNKNOWN",
            "historyComplete": False,
            "startedAt": _iso(self.clock()),
            "completedAt": None,
        }
        counters["cyclesAttempted"] = index
        state["pendingCycleId"] = cycle_id
        state["cycles"].append(cycle)
        # Durable cycle identity is written before any send can occur.
        self._save()
        return cycle

    def _run_new_cycle(self, state: dict[str, Any]) -> tuple[bool, str]:
        cycle = self._prepare_cycle(state)
        now = self.clock()
        try:
            snapshot = self._collect(include_preview=False)
        except Exception:
            self._finish_cycle(cycle, status=CYCLE_STATUS_UNKNOWN, reason="HYRO_SESSION_READ_FAILED")
            state["pendingCycleId"] = None
            self._save()
            return False, "HYRO_SESSION_READ_FAILED"
        self._snapshot = snapshot
        self._pre_eval_at = self.clock()
        provisional = evaluate_session_entry(
            snapshot=snapshot,
            instrument=None,
            policy=self.policy,
            state=state,
            expected_binding_key=self.expected_binding_key,
            now=self._pre_eval_at,
        )
        cycle["mmDecision"] = {
            "decision": provisional.decision,
            "reason": provisional.reason,
            "details": list(provisional.details),
            "observed": dict(provisional.observed),
            "decidedAt": _iso(self._pre_eval_at),
            "phase": "PRE_RUN",
        }
        if not provisional.allowed:
            self._finish_cycle(
                cycle, status=CYCLE_STATUS_BLOCKED, reason=provisional.reason,
            )
            state["pendingCycleId"] = None
            self._save()
            return False, provisional.reason

        self._admission = None
        coordinator = self._cycle_coordinator(cycle=cycle)
        try:
            result = coordinator.run()
        except (BoundedTrialError, Exception) as error:
            safe = (
                error.safe_code
                if isinstance(error, BoundedTrialError)
                else "HYRO_SESSION_CYCLE_FAILED"
            )
            send_exists = send_journal_path(cycle["executionId"]).exists()
            self._finish_cycle(
                cycle,
                status=CYCLE_STATUS_UNKNOWN if send_exists else CYCLE_STATUS_BLOCKED,
                reason=safe,
            )
            if send_exists:
                # The send may have reached the venue.  Keep it pending so a
                # later explicit reconcile can close it; never create another.
                state["pendingCycleId"] = cycle["cycleId"]
            else:
                state["pendingCycleId"] = None
            self._save()
            return False, safe

        return self._record_result(state, cycle, result)

    def _record_result(
        self, state: dict[str, Any], cycle: dict[str, Any], result: Mapping[str, Any],
    ) -> tuple[bool, str]:
        containment = dict(result.get("containment") or {})
        fill_state = str(result.get("fillCompleteness") or "")
        protection_state = str(result.get("protectiveState") or "")
        send_state = str(result.get("sendAttemptState") or "")
        if (
            fill_state in {"PARTIAL", "UNKNOWN"}
            or protection_state in {"UNKNOWN", "REJECTED", "TIMEOUT"}
            or send_state in {"TIMEOUT", "UNKNOWN", "UNKNOWN_SEND"}
        ):
            containment["positionsFlat"] = False
            containment["contained"] = False
            containment["openOrdersClear"] = False
        mutation = result.get("mutationCounts") or {}
        cycle["sendState"] = result.get("sendAttemptState")
        cycle["orderAcceptance"] = result.get("orderAcceptance")
        cycle["positionObserved"] = bool(containment.get("positionObserved"))
        cycle["flat"] = bool(containment.get("positionsFlat"))
        cycle["openOrderCount"] = containment.get("openOrderCount")
        cycle["closeState"] = (result.get("containment") or {}).get("closeState")
        previous = cycle.get("mutationCounts") or {
            "place": 0, "cancel": 0, "close": 0,
        }
        new_counts = {
            "place": int(mutation.get("place", 0)),
            "cancel": int(mutation.get("cancel", 0)),
            "close": int(mutation.get("close", 0)),
        }
        cycle["mutationCounts"] = new_counts
        cycle["lifecycleStatus"] = result.get("lifecycleStatus")
        cycle["reconciliationErrorCode"] = result.get("reconciliationErrorCode")
        cycle["contained"] = bool(containment.get("contained"))
        cycle["fees"] = None
        counters = state["counters"]
        # A resumed reconciliation re-records the same cycle.  Only the positive
        # delta is counted so a retried record never inflates the totals.
        counters["newOrders"] += max(
            0, new_counts["place"] - int(previous.get("place", 0)),
        )
        counters["cancels"] += max(
            0, new_counts["cancel"] - int(previous.get("cancel", 0)),
        )
        counters["closes"] += max(
            0, new_counts["close"] - int(previous.get("close", 0)),
        )

        flat = (
            bool(containment.get("contained"))
            and bool(containment.get("positionsFlat"))
            and bool(containment.get("openOrdersClear"))
        )
        if flat:
            # Realized loss is only accounted once FLAT is confirmed, so a
            # later reconciliation of the same cycle cannot double-count it.
            self._account_cycle(state, cycle)
        else:
            # An unconfirmed or residual cycle makes the loss budget unknown;
            # it is never zero-filled and never authorizes a new cycle.
            state["loss"]["unknown"] = True
            state["loss"]["remainingUsdt"] = None
            cycle["historyAttribution"] = "UNKNOWN"
            cycle["historyComplete"] = False
        loss_known = state["loss"].get("unknown") is False
        if not flat:
            cycle["status"] = CYCLE_STATUS_UNKNOWN
            state["pendingCycleId"] = cycle["cycleId"]
            self._save()
            return False, "HYRO_SESSION_CYCLE_NOT_FLAT"
        if not loss_known:
            cycle["status"] = CYCLE_STATUS_COMPLETED
            counters["cyclesCompleted"] += 1
            state["pendingCycleId"] = None
            self._save()
            return False, "HYRO_SESSION_LOSS_UNKNOWN"
        cycle["status"] = CYCLE_STATUS_COMPLETED
        counters["cyclesCompleted"] += 1
        state["pendingCycleId"] = None
        self._save()
        return True, "CONTINUE"

    def _account_cycle(self, state: dict[str, Any], cycle: dict[str, Any]) -> None:
        stage_id = self._pending_stage_id
        net_pnl = None
        complete = False
        attribution = "UNKNOWN"
        if isinstance(stage_id, str) and stage_id:
            since = self.clock() - MATCH_WINDOW_BEFORE
            until = self.clock() + MATCH_WINDOW_AFTER
            history = read_history_loss(
                self.history_transport,
                stage_id=stage_id,
                since=since,
                until=until,
                policy=self.policy,
                client_order_id=cycle.get("orderLinkId"),
            )
            complete = history.complete
            net_pnl = history.net_pnl
            attribution = history.attribution
            cycle["historyPages"] = history.pages
            cycle["historyCandidateCount"] = history.candidate_count
        cycle["historyComplete"] = bool(complete)
        cycle["historyAttribution"] = attribution
        cycle["realizedNetPnl"] = str(net_pnl) if net_pnl is not None else None

        try:
            if isinstance(stage_id, str) and stage_id:
                metrics_payload, _format = self.transport.call_tool_object(
                    "get_stage_metrics",
                    {"stagePublicId": stage_id, "period": "all"},
                )
            else:
                metrics_payload = None
            equity_metrics = (
                metrics_payload.get("equityMetrics")
                if isinstance(metrics_payload, Mapping) else None
            )
            if isinstance(equity_metrics, Mapping):
                equity = _first_decimal(
                    equity_metrics,
                    ("equity", "currentEquity", "balance", "accountBalance"),
                )
                current_loss = _decimal(equity_metrics.get("currentLoss"))
                cycle["equityAfter"] = str(equity) if equity is not None else None
                cycle["currentLossAfter"] = (
                    str(current_loss) if current_loss is not None else None
                )
        except Exception:
            cycle["equityAfter"] = None
            cycle["currentLossAfter"] = None

        loss = state["loss"]
        if not complete or net_pnl is None:
            loss["unknown"] = True
            loss["remainingUsdt"] = None
            loss["lastCycleId"] = cycle["cycleId"]
            return
        realized_before = _decimal(loss.get("realizedNetLossUsdt")) or Decimal("0")
        loss_delta = max(Decimal("0"), -net_pnl)
        realized_after = realized_before + loss_delta
        budget = _decimal(loss.get("budgetUsdt")) or self.policy.loss_budget_usdt
        remaining = max(Decimal("0"), budget - realized_after)
        loss["realizedNetLossUsdt"] = str(realized_after)
        loss["remainingUsdt"] = str(remaining)
        loss["unknown"] = False
        loss["lastCycleId"] = cycle["cycleId"]

    def _finish_cycle(
        self, cycle: dict[str, Any], *, status: str, reason: str,
    ) -> None:
        cycle["status"] = status
        cycle["stopReason"] = reason
        cycle["completedAt"] = _iso(self.clock())

    def _stop(self, state: dict[str, Any], reason: str) -> None:
        state["status"] = SESSION_STATUS_STOPPED
        state["stopReason"] = reason
        state["completedAt"] = _iso(self.clock())

    def _complete(self, state: dict[str, Any]) -> None:
        state["status"] = SESSION_STATUS_COMPLETE
        state["stopReason"] = None
        state["completedAt"] = _iso(self.clock())

    # -- reconciliation of a prior send -----------------------------------
    def _reconcile_pending(self, state: dict[str, Any]) -> tuple[bool, str]:
        cycle = self._pending_cycle(state)
        if cycle is None:
            state["pendingCycleId"] = None
            return True, "NO_PENDING"
        execution_id = cycle["executionId"]
        send_path = send_journal_path(execution_id)
        close_path = close_journal_path(execution_id)
        if close_path.exists() and not send_path.exists():
            self._finish_cycle(cycle, status=CYCLE_STATUS_UNKNOWN, reason="HYRO_SESSION_JOURNAL_INCONSISTENT")
            state["pendingCycleId"] = None
            self._save()
            return False, "HYRO_SESSION_JOURNAL_INCONSISTENT"
        if not send_path.exists():
            # No send marker means no order crossed the boundary.  Never run the
            # send path during reconciliation.
            self._finish_cycle(cycle, status=CYCLE_STATUS_ABANDONED, reason="HYRO_SESSION_NO_SEND_MARKER")
            state["pendingCycleId"] = None
            self._save()
            return False, "HYRO_SESSION_NO_SEND_MARKER"

        try:
            send_journal = json.loads(send_path.read_text(encoding="utf-8"))
        except Exception:
            send_journal = {}
        recorded_stage = (
            send_journal.get("stagePublicId")
            if isinstance(send_journal, Mapping) else None
        )
        self._pending_stage_id = (
            recorded_stage if isinstance(recorded_stage, str) else None
        )
        self._admission = None
        coordinator = self._cycle_coordinator(cycle=cycle)
        try:
            result = coordinator.run()
        except Exception as error:
            safe = (
                error.safe_code
                if isinstance(error, BoundedTrialError)
                else "HYRO_SESSION_RECONCILE_FAILED"
            )
            self._finish_cycle(cycle, status=CYCLE_STATUS_UNKNOWN, reason=safe)
            self._save()
            return False, safe
        # The recorded send means this cycle may have consumed a cycle slot even
        # if the process died before finishing.  A resumed result is read-only.
        cycle["reconciled"] = True
        result = dict(result)
        mutation = dict(result.get("mutationCounts") or {})
        if int(mutation.get("place", 0)) == 0:
            mutation["place"] = 1
        result["mutationCounts"] = mutation
        ok, reason = self._record_result(state, cycle, result)
        # The resume path may report UNKNOWN acceptance; that is expected.
        if not ok and reason == "HYRO_SESSION_CYCLE_NOT_FLAT":
            return False, reason
        return True, "RECONCILED"

    # -- public entry ------------------------------------------------------
    def run(self, *, mode: str = MODE_RECONCILE) -> dict[str, Any]:
        if mode not in MODES:
            raise SessionError("HYRO_SESSION_MODE_INVALID")
        if self.binding_key != self.expected_binding_key:
            raise SessionError("HYRO_SESSION_TARGET_BINDING_MISMATCH")
        with SessionLock(self.store.lock_path):
            state = self._load_or_create(mode)
            now = self.clock()
            report: dict[str, Any] = {
                "sessionId": state["sessionId"],
                "targetBindingKey": self.binding_key,
                "mode": mode,
                "startedAt": _iso(now),
                "cycles": [],
                "counters": dict(state.get("counters", {})),
                "loss": dict(state.get("loss", {})),
                "status": state.get("status"),
                "stopReason": state.get("stopReason"),
            }

            pending = self._pending_cycle(state)
            if pending is not None:
                reconciled, reason = self._reconcile_pending(state)
                report["reconcile"] = {"ok": reconciled, "reason": reason}
                if not reconciled:
                    self._stop(state, reason)
                    self._save()
                    report.update(self._report_tail(state))
                    return report
                if mode != MODE_RESUME:
                    self._stop(state, "HYRO_SESSION_RESTART_RECONCILED_NO_AUTO_RESUME")
                    self._save()
                    report.update(self._report_tail(state))
                    return report

            if state.get("status") == SESSION_STATUS_ACTIVE and mode in (MODE_RESUME,):
                # continue below
                pass
            elif state.get("status") == SESSION_STATUS_ACTIVE and mode == MODE_RECONCILE:
                self._stop(state, "HYRO_SESSION_RECONCILE_ONLY")
                self._save()
                report.update(self._report_tail(state))
                return report
            elif state.get("status") != SESSION_STATUS_ACTIVE:
                report.update(self._report_tail(state))
                return report

            while True:
                now = self.clock()
                can, reason = self._can_continue(state, now)
                if not can:
                    if reason == "HYRO_SESSION_MAX_CYCLES":
                        self._complete(state)
                    else:
                        self._stop(state, reason)
                    self._save()
                    break
                ok, reason = self._run_new_cycle(state)
                report["cycles"] = list(state.get("cycles", []))
                if not ok:
                    if reason == "HYRO_SESSION_LOSS_UNKNOWN":
                        self._stop(state, reason)
                    elif reason == "HYRO_SESSION_MAX_CYCLES":
                        self._complete(state)
                    else:
                        self._stop(state, reason)
                    self._save()
                    break

            report.update(self._report_tail(state))
            return report

    def _report_tail(self, state: Mapping[str, Any]) -> dict[str, Any]:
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
            "venueFillProven": False,
            "protectiveOrderProven": False,
            "exitProven": False,
        }


def build_isolated_mm_config(
    *, equity: Decimal | None = None,
) -> MoneyManagementConfig:
    """Isolated Core-reference sizing config; never touches production MM state.

    The official Trial risk is evaluated separately from live provider facts.
    This config only lets the existing engine size the fixed acceptance intent.
    """

    from backend.money_management.enums import MoneyManagementProfile, TradingMode

    equity = equity if equity is not None and equity > 0 else Decimal("25000")
    return MoneyManagementConfig(
        MoneyManagementProfile.CAPITAL_PROTECTION_STANDARD,
        TradingMode.PAPER,
        equity, Decimal("0.50"), Decimal("100"),
        Decimal("5"), Decimal("20"), Decimal("10"),
        Decimal("5"), False,
    )
