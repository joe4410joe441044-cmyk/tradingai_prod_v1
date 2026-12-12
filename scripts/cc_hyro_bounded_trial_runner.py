#!/usr/bin/env python3
"""Owner-interactive launcher for the bounded Hyro Trial coordinator.

No credential or identifier is accepted on argv.  The runner is intentionally
one-shot and refuses non-TTY stdin.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import getpass
import json
import os
from pathlib import Path
import signal
import sys
from unittest.mock import Mock, patch
import uuid

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.bot_manager.bot_manager import BotManager
from backend.execution.adapter_contracts import AdapterCapabilities
from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_mcp_trading_adapter import (
    DISCOVERY_TOOLS,
    HyroMcpTradingAdapter,
    HyroTradingConfig,
)
from backend.money_management.enums import MoneyManagementProfile, TradingMode
from backend.money_management.loss_execution_guard_models import (
    LossExecutionEntryDecision,
    LossExecutionOperation,
)
from backend.money_management.loss_execution_integration import (
    LossExecutionAdmissionReason,
    LossExecutionAdmissionResult,
)
from backend.money_management.models import MoneyManagementConfig
from backend.prop_trading.hyro_automation_service import HyroAutomationService
from backend.prop_trading.hyro_state_paths import hyro_state_root_is_configured
from backend.prop_trading.hyro_bounded_trial_runner import (
    AttemptJournal,
    BoundedTrialCoordinator,
    BoundedTrialError,
    CloseAttemptJournal,
    Preflight,
    SYMBOL,
    target_binding_key,
    validate_execution_id,
)
from backend.runtime.ExecutionRuntime import ExecutionRuntime
from backend.strategy.MicrostructureEdgeStrategy import MicrostructureEdgeStrategy


# The approved immutable binding for the current FREE Trial account.
EXPECTED_TARGET_BINDING_KEY = "697e0f4443472051103b2d11a739ed63"

# The approved execution unit for exactly one bounded cycle.  It is fixed here
# (never generated per launch or taken as a third TTY input) and is independent
# of the account binding, so the same Trial can continue without reusing the
# old target-keyed journals.
EXECUTION_ID = "hyro-exec-20261124t145312z-a69f813c"
APPROVED_QUANTITY = Decimal("0.001")
EXECUTION_SEND_JOURNAL = (
    REPO_ROOT / "tmp" / "chatgpt_reviews"
    / f"cc_hyro_exec_{EXECUTION_ID}_send_attempt.json"
)
EXECUTION_CLOSE_JOURNAL = (
    REPO_ROOT / "tmp" / "chatgpt_reviews"
    / f"cc_hyro_exec_{EXECUTION_ID}_close_attempt.json"
)

# Read-only identity allowlist.  It is intentionally narrower than the trading
# allowlist (``DISCOVERY_TOOLS``) even though both sessions use the same
# Trading ON credential reference.
READ_IDENTITY_TOOLS = ("get_challenge",)


def verify_target_binding(trial_id: str) -> str:
    binding = target_binding_key(trial_id)
    if binding != EXPECTED_TARGET_BINDING_KEY:
        raise BoundedTrialError("HYRO_TARGET_BINDING_MISMATCH")
    return binding


class _MemoryCredential:
    def __init__(self, value: str) -> None:
        self._value = value

    def resolve(self, _reference: str) -> str:
        return self._value


class _PriceManager:
    def __init__(self, price: Decimal) -> None:
        self.price = float(price)

    def get_current_price(self):
        return self.price


def _allow_entry(intent):
    operation = {
        "BUY": LossExecutionOperation.NEW_BUY,
        "SELL": LossExecutionOperation.NEW_SELL,
    }[intent.requested_side]
    return LossExecutionAdmissionResult(
        operation=operation,
        decision=LossExecutionEntryDecision.ALLOW,
        allowed=True,
        reason=LossExecutionAdmissionReason.ENTRY_ALLOWED,
        generated_at=datetime.now(timezone.utc),
        revision=1,
        sequence=1,
        accepted=True,
    )


def _strategy_state():
    context = {
        "symbol": SYMBOL,
        "runtimeId": "cc-hyro-bounded-trial",
        "runtimeInstanceId": "cc-hyro-bounded-trial",
        "exchangeSymbol": SYMBOL,
        "contextKey": f"HYRO:MCP:{SYMBOL}",
    }
    raw = {
        "imbalanceStrength": 1.0, "momentumPersistence": 1.0,
        "spreadQuality": 1.0, "liquidityQuality": 1.0,
        "spread": 0.0001, "spreadVolatility": 0.1,
        "buyPressure": 0.8, "sellPressure": 0.2,
        "absorptionDetected": False, "stagnantHeavyFlow": False,
        "fakePressureDetected": False,
        "liquidityInstabilityDebug": {"totalVolume": 100000},
        "runtimeSymbolContext": context,
    }
    result = MicrostructureEdgeStrategy().process_microstructure_strategy(raw)
    if result.get("valid") is not True:
        raise BoundedTrialError("HYRO_ACCEPTANCE_STRATEGY_NOT_READY")
    strategy = dict(result["strategy"])
    strategy["runtimeSymbolContext"] = context
    readiness = strategy.get("entryReadiness")
    if not isinstance(readiness, dict) or readiness.get("strategyDecision") != "BUY":
        raise BoundedTrialError("HYRO_ACCEPTANCE_STRATEGY_SIDE_MISMATCH")
    return strategy, context


def _governing_configuration_authority():
    """The same provider ``main.py`` wires (FIX-U1 / FIX-R2).

    With no applied-and-verified contract this returns a provider that answers
    ``None``, so the session refuses to arm instead of running against an
    unknown agreement.
    """

    from backend.prop_trading.configuration_store import PropConfigurationStore
    from backend.prop_trading.prop_runtime_application import (
        resolve_application_store,
    )
    from backend.prop_trading.prop_runtime_authority import (
        build_configuration_authority_provider,
    )

    return build_configuration_authority_provider(
        configuration_store=PropConfigurationStore(),
        application_store=resolve_application_store(),
    )


class NormalBotManagerDriver:
    def __init__(
        self, *, preflight: Preflight, transport, trial_id: str,
        entry_guard=None, mm_config_provider=None,
        capabilities: AdapterCapabilities | None = None,
        configuration_authority=None,
    ) -> None:
        self.preflight = preflight
        # Defaults preserve the historical one-cycle acceptance behaviour.  A
        # session caller may inject a precomputed MM admission and an isolated
        # sizing config instead of the always-allow stand-in.
        self._entry_guard = entry_guard or _allow_entry
        self._mm_config_provider = mm_config_provider or self._mm_config
        # The engine-route journal must live outside the release directory so a
        # release switch cannot erase an ambiguous attempt.  The owner must
        # declare the shared root; the runner never falls back silently.
        if not hyro_state_root_is_configured():
            raise BoundedTrialError("HYRO_STATE_DIR_NOT_CONFIGURED")
        # The route executes against an explicitly bound account.  A runner
        # with no binding would otherwise name a constant identifier, so it
        # refuses before the manager is built.
        from backend.prop_trading.execution_account_binding import resolve_store

        binding_store = resolve_store()
        if binding_store is None or not binding_store.read().bound:
            raise BoundedTrialError("HYRO_EXECUTION_ACCOUNT_UNBOUND")
        self.manager = BotManager()
        # Absent an independently confirmed capability set the driver stays
        # fail-closed: the shared-contract adapter rejects unprotected entries.
        self.service = HyroAutomationService(
            adapter=HyroMcpTradingAdapter(
                config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", trial_id),
                transport_factory=lambda _config: transport,
            ),
            config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", trial_id),
            capabilities=capabilities,
            # FIX-U1: arming requires a governing PROP configuration.  The
            # composition decides which provider to obey; with none the service
            # refuses to start rather than running without a contract.
            configuration_authority=configuration_authority,
        )
        self._stopped = False

    @staticmethod
    def _mm_config():
        return MoneyManagementConfig(
            MoneyManagementProfile.CAPITAL_PROTECTION_STANDARD,
            TradingMode.PAPER,
            Decimal("25000"), Decimal("0.50"), Decimal("100"),
            Decimal("5"), Decimal("20"), Decimal("10"),
            Decimal("5"), False,
        )

    def submit_one_buy_market(
        self, *, quantity: Decimal, reference_price: Decimal,
        client_order_id: str | None = None,
    ):
        notional = quantity * reference_price
        self.manager.configure_money_management_config_provider(
            self._mm_config_provider
        )
        ws = Mock(connected=False, MARKET_TYPE="spot")
        ws.start = Mock()
        ws.stop = Mock()
        config = {
            "symbol": SYMBOL, "exchange": "kucoin", "mode": "paper",
            "dry_run": True, "risk_percent": 0.5,
            "position_size": float(notional), "max_drawdown_pct": 5,
            "sl_percent": 1, "tp_percent": 2, "timeframe": "5m",
            "trailing_stop": True, "leverage": 1.0,
        }
        with patch(
            "backend.bot_manager.bot_manager.ExchangeFactory.create_market_ws",
            return_value=ws,
        ):
            started = self.manager.start(config)
        if started.get("status") != "started":
            raise BoundedTrialError("HYRO_BOT_MANAGER_START_FAILED")

        engine = self.manager.engine
        engine.price_manager = _PriceManager(reference_price)
        engine.sizing_policy_provider = self._mm_config_provider
        engine.sizing_contract_provider = lambda _symbol: {
            "symbol": "XBTUSDTM", "status": "Open", "isInverse": False,
            "settle_currency": "USDT", "quote_currency": "USDT",
            "multiplier": Decimal("1"), "min_size": quantity,
            "qty_step": quantity, "max_size": quantity,
            "max_leverage": Decimal("1"), "taker_fee_rate": Decimal("0"),
            "tick_size": Decimal("0.01"),
        }
        engine.set_execution_entry_guard(self._entry_guard)
        engine.on_price(SYMBOL, float(reference_price))
        self.service.start(manager=self.manager, client_order_id=client_order_id)

        strategy, context = _strategy_state()
        runtime = ExecutionRuntime()
        runtime.set_engine(engine)
        with self.manager.execution_authority_lock:
            reservation = self.manager._begin_execution_admission("BOT")
            try:
                result = runtime.process_execution_runtime(
                    strategy,
                    governance_decision={"allowed": True, "reason": None, "direction": "BUY"},
                    runtime_symbol_context=context,
                )
            finally:
                self.manager._end_execution_admission(reservation)
        if result.get("handoffExecuted") is not True:
            raise BoundedTrialError("HYRO_NORMAL_STRATEGY_HANDOFF_BLOCKED")
        return dict(engine.last_external_execution or {})

    def stop_new_entries(self):
        if self._stopped:
            return self.service.status()
        self._stopped = True
        status = self.service.stop()
        if self.manager.lifecycle_state == "RUNNING":
            with patch.object(self.manager, "_preserve_stopped_paper_engine_safety_snapshot", return_value={}), patch.object(self.manager, "_stopped_paper_snapshot_authority_state", return_value={"valid": True}), patch("backend.bot_manager.bot_manager.time.sleep", return_value=None):
                self.manager.stop()
        return status


def _json_default(value):
    """Serialize evidence values without ever emitting a partial state file."""

    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    if isinstance(value, Path):
        return str(value)
    raise TypeError(
        f"Object of type {type(value).__name__} is not JSON serializable"
    )


def _fsync_directory(directory: Path) -> None:
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_owner_state(payload):
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_bounded_trial_run_{EXECUTION_ID}_{stamp}"
    # Serialize fully before touching the filesystem.  A Decimal in the
    # containment payload used to raise mid-write and leave a truncated
    # owner-state file at the final path.
    body = (
        json.dumps(payload, sort_keys=True, default=_json_default) + "\n"
    ).encode("utf-8")
    temporary = directory / f".{base}.{uuid.uuid4().hex}.tmp"
    descriptor = os.open(
        temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600,
    )
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        suffix = 0
        while True:
            name = f"{base}{'' if suffix == 0 else f'_{suffix}'}.json"
            path = directory / name
            if not path.exists():
                try:
                    # Publish atomically without overwriting an existing report.
                    os.link(temporary, path)
                except FileExistsError:
                    suffix += 1
                    continue
                try:
                    _fsync_directory(directory)
                except OSError:
                    pass
                return path
            suffix += 1
    finally:
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass


SCOPE_CONFIRMATION_PHRASE = "APPROVE ONE BOUNDED ORDER"


def _print_scope_and_confirm() -> None:
    print("=== HYRO BOUNDED FIRST ORDER — EXECUTION SCOPE ===")
    print(f"Exec   : {EXECUTION_ID} (one approved cycle; new id required next time)")
    print("Target : current FREE Trial bound to key 697e0f4443472051103b2d11a739ed63 only")
    print("Order  : BTCUSDT / BUY / MARKET / 1x / 0.001 BTC  (max 1 submission)")
    print("Cap    : estimated notional must be <= 100 USDT; MARKET fill may exceed it")
    print("Cleanup: same-order cancel max 1; reduce-only close of that position max 1")
    print("Risk   : loss threshold 25 USDT is NOT a guaranteed stop; window ~30s")
    print("Forbid : 2nd order, other symbol, SELL entry, qty increase, leverage change,")
    print("         protection order, paid account, Production change")
    print("Unknown: ambiguous result is never resent; read-only reconcile, report residual risk")
    response = input(
        f"Type exactly '{SCOPE_CONFIRMATION_PHRASE}' to continue (anything else aborts): "
    )
    if response.strip() != SCOPE_CONFIRMATION_PHRASE:
        raise BoundedTrialError("HYRO_OWNER_SCOPE_NOT_CONFIRMED")


def _collect_owner_inputs() -> tuple[str, str]:
    """Collect exactly two hidden inputs: Trading ON token and Trial ID.

    The Trading-OFF token is no longer requested.  A read-only allowlist is used
    for identity proof instead, so no secret is ever typed into a legacy field.
    No expiry is requested; the official response remains the validity source.
    """

    trading = getpass.getpass("Hyro Trading ON token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not trading or not trial_id:
        raise BoundedTrialError("HYRO_BOUNDED_INPUT_REQUIRED")
    return trading, trial_id


def _failure_payload(
    *, stage: str, safe_code: str, binding: str | None,
    coordinator: BoundedTrialCoordinator | None,
) -> dict:
    diagnostics = coordinator.diagnostics() if coordinator is not None else {}
    # Prefer the coordinator's finer stage (PRE_SEND / SEND_ATTEMPTED_... /
    # POST_RESPONSE) over the coarse launcher stage when a run started.
    report_stage = diagnostics.get("failureStage") or stage
    send_attempt_state = diagnostics.get("sendAttemptState", "NOT_STARTED")
    attempt_counters = diagnostics.get("attemptCounters") or {
        "place": 0, "cancel": 0, "close": 0,
    }
    mutation_counts = diagnostics.get("mutationCounts") or {
        "place": 0, "cancel": 0, "close": 0,
    }
    send_may_have_happened = send_attempt_state not in (None, "NOT_STARTED")
    return {
        "status": "FAILED_SAFE",
        "failureStage": report_stage,
        "safeErrorCode": safe_code,
        "sendAttemptState": send_attempt_state,
        "attemptCounters": dict(attempt_counters),
        "mutationCounts": dict(mutation_counts),
        "orderAcceptance": "UNKNOWN" if send_may_have_happened else False,
        "orderIdentity": "UNKNOWN",
        "fillState": "UNKNOWN",
        "lifecycleStatus": diagnostics.get("lifecycleStatus"),
        "lifecycleStates": list(diagnostics.get("lifecycleStates", ())),
        "reconciliationErrorCode": diagnostics.get("reconciliationErrorCode"),
        "reconciliationFailureStage": diagnostics.get(
            "reconciliationFailureStage",
        ),
        "resendAllowed": False,
        "closeState": diagnostics.get("closeState"),
        "observedQuantity": diagnostics.get("observedQuantity"),
        "clientOrderId": diagnostics.get("clientOrderId"),
        "containment": None,
        "executionId": diagnostics.get("executionId") or EXECUTION_ID,
        "targetBindingKey": binding,
        "attemptJournalPath": diagnostics.get("attemptJournalPath"),
        "closeJournalPath": diagnostics.get("closeJournalPath"),
        "rawResponseStored": False,
    }


def _persist_and_report(payload) -> Path | None:
    try:
        path = _write_owner_state(payload)
    except Exception as error:
        # The mutation may already have happened.  Keep the safe diagnostics
        # visible, state that persistence is unconfirmed, and never imply that
        # a failed save permits a resend.
        safe = {
            "status": "STATE_UNCONFIRMED",
            "statePersisted": False,
            "resendAllowed": False,
            "failureStage": payload.get("failureStage"),
            "safeErrorCode": payload.get("safeErrorCode"),
            "sendAttemptState": payload.get("sendAttemptState"),
            "attemptCounters": payload.get("attemptCounters"),
            "mutationCounts": payload.get("mutationCounts"),
            "orderAcceptance": payload.get("orderAcceptance"),
            "closeState": payload.get("closeState"),
            "lifecycleStatus": payload.get("lifecycleStatus"),
            "reconciliationErrorCode": payload.get("reconciliationErrorCode"),
            "reconciliationFailureStage": payload.get(
                "reconciliationFailureStage",
            ),
            "executionId": payload.get("executionId"),
            "targetBindingKey": payload.get("targetBindingKey"),
            "attemptJournalPath": payload.get("attemptJournalPath"),
            "closeJournalPath": payload.get("closeJournalPath"),
            "rawResponseStored": False,
            "ownerStateWriteError": type(error).__name__,
        }
        print(
            json.dumps(safe, sort_keys=True, default=_json_default),
            file=sys.stderr,
        )
        print("OWNER_STATE_PATH=WRITE_FAILED", file=sys.stderr)
        return None
    print(json.dumps(payload, sort_keys=True, default=_json_default))
    print(f"OWNER_STATE_PATH={path}")
    return path


def main() -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2
    def interrupted(_signum, _frame):
        raise BoundedTrialError("HYRO_BOUNDED_RUN_INTERRUPTED")
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)

    stage = "SCOPE_CONFIRMATION"
    binding: str | None = None
    coordinator: BoundedTrialCoordinator | None = None
    try:
        _print_scope_and_confirm()
        stage = "INPUT"
        trading, trial_id = _collect_owner_inputs()
        stage = "TARGET_BINDING"
        binding = verify_target_binding(trial_id)
        stage = "EXECUTION_ID"
        validate_execution_id(EXECUTION_ID)

        # Read-only identity session: the SAME Trading ON credential but a
        # read-only allowlist (get_challenge only).  It proves the exact target
        # before any trade-capable session exists.
        stage = "READ_ONLY_IDENTITY"
        ro = HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference="HYRO_MCP_TRADING_TOKEN",
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT, allow_network=True,
            ),
            _MemoryCredential(trading), allowed_tool_names=READ_IDENTITY_TOOLS,
        )
        challenge, _ = ro.call_tool_object("get_challenge", {"challengePublicId": trial_id})
        if challenge.get("publicId") != trial_id:
            raise BoundedTrialError("HYRO_READ_ONLY_TARGET_MISMATCH")

        # Trade-capable session: same credential, but an explicit trade-capable
        # allowlist.  Authority is still bounded by the coordinator's own
        # max-1 place / max-1 cancel / max-1 reduce-only close ceilings.
        stage = "TRADING_SESSION"
        transport = HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference="HYRO_MCP_TRADING_TOKEN",
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT, allow_network=True,
                timeout_seconds=3,
            ),
            _MemoryCredential(trading), allowed_tool_names=DISCOVERY_TOOLS,
        )
        coordinator = BoundedTrialCoordinator(
            transport=transport, trial_public_id=trial_id, confirmed_expiry=None,
            driver_factory=lambda preflight: NormalBotManagerDriver(
                preflight=preflight, transport=transport, trial_id=trial_id,
                configuration_authority=_governing_configuration_authority(),
            ),
            execution_id=validate_execution_id(EXECUTION_ID),
            approved_quantity=APPROVED_QUANTITY,
            attempt_journal=AttemptJournal(EXECUTION_SEND_JOURNAL),
            close_journal=CloseAttemptJournal(EXECUTION_CLOSE_JOURNAL),
        )
        stage = "PREFLIGHT"
        result = coordinator.run()
        diagnostics = coordinator.diagnostics()
        safe = {
            "status": "COMPLETE" if result["containment"]["contained"] else "CONTAINMENT_UNCONFIRMED",
            "failureStage": "COMPLETE",
            "safeErrorCode": result.get("submitErrorCode"),
            "sendAttemptState": coordinator.send_attempt_state,
            "orderAcceptance": result["orderAcceptance"],
            "orderIdentity": result["orderIdentity"],
            "fillState": "UNKNOWN",
            "lifecycleStatus": result.get("lifecycleStatus"),
            "lifecycleStates": list(result.get("lifecycleStates", ())),
            "reconciliationErrorCode": result.get(
                "reconciliationErrorCode",
            ),
            "reconciliationFailureStage": result.get(
                "reconciliationFailureStage",
            ),
            "resendAllowed": False,
            "closeState": diagnostics.get("closeState"),
            "observedQuantity": diagnostics.get("observedQuantity"),
            "clientOrderId": diagnostics.get("clientOrderId"),
            "containment": result["containment"],
            "mutationCounts": result["mutationCounts"],
            "attemptCounters": dict(coordinator.attempts),
            "executionId": diagnostics.get("executionId") or EXECUTION_ID,
            "targetBindingKey": binding,
            "attemptJournalPath": diagnostics["attemptJournalPath"],
            "closeJournalPath": diagnostics.get("closeJournalPath"),
            "rawResponseStored": False,
        }
        _persist_and_report(safe)
        return 0 if result["containment"]["contained"] else 3
    except BoundedTrialError as error:
        payload = _failure_payload(
            stage=stage, safe_code=error.safe_code, binding=binding,
            coordinator=coordinator,
        )
        _persist_and_report(payload)
        print(f"FAILED_SAFE_CODE={error.safe_code}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        payload = _failure_payload(
            stage=stage, safe_code="HYRO_BOUNDED_RUN_INTERRUPTED", binding=binding,
            coordinator=coordinator,
        )
        _persist_and_report(payload)
        print("FAILED_SAFE_CODE=HYRO_BOUNDED_RUN_INTERRUPTED", file=sys.stderr)
        return 2
    except Exception:
        payload = _failure_payload(
            stage=stage, safe_code="HYRO_BOUNDED_RUN_FAILED", binding=binding,
            coordinator=coordinator,
        )
        _persist_and_report(payload)
        print("FAILED_SAFE_CODE=HYRO_BOUNDED_RUN_FAILED", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
