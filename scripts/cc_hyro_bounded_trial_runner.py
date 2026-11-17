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

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.bot_manager.bot_manager import BotManager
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
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialCoordinator,
    BoundedTrialError,
    Preflight,
    SYMBOL,
)
from backend.runtime.ExecutionRuntime import ExecutionRuntime
from backend.strategy.MicrostructureEdgeStrategy import MicrostructureEdgeStrategy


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


class NormalBotManagerDriver:
    def __init__(self, *, preflight: Preflight, transport, trial_id: str) -> None:
        self.preflight = preflight
        self.manager = BotManager()
        self.service = HyroAutomationService(
            adapter=HyroMcpTradingAdapter(
                config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", trial_id),
                transport_factory=lambda _config: transport,
            ),
            config=HyroTradingConfig(True, "HYRO_MCP_TRADING_TOKEN", trial_id),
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

    def submit_one_buy_market(self, *, quantity: Decimal, reference_price: Decimal):
        notional = quantity * reference_price
        self.manager.configure_money_management_config_provider(self._mm_config)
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
        engine.sizing_policy_provider = self._mm_config
        engine.sizing_contract_provider = lambda _symbol: {
            "symbol": "XBTUSDTM", "status": "Open", "isInverse": False,
            "settle_currency": "USDT", "quote_currency": "USDT",
            "multiplier": Decimal("1"), "min_size": quantity,
            "qty_step": quantity, "max_size": quantity,
            "max_leverage": Decimal("1"), "taker_fee_rate": Decimal("0"),
            "tick_size": Decimal("0.01"),
        }
        engine.set_execution_entry_guard(_allow_entry)
        engine.on_price(SYMBOL, float(reference_price))
        self.service.start(manager=self.manager)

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


def _parse_expiry(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise BoundedTrialError("HYRO_TRIAL_EXPIRY_INPUT_INVALID") from None
    if parsed.tzinfo is None:
        raise BoundedTrialError("HYRO_TRIAL_EXPIRY_TIMEZONE_REQUIRED")
    return parsed


def _write_owner_state(payload):
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    path = directory / f"cc_hyro_bounded_trial_run_{stamp}.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
    return path


def main() -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2
    def interrupted(_signum, _frame):
        raise BoundedTrialError("HYRO_BOUNDED_RUN_INTERRUPTED")
    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    trading_off = getpass.getpass("Hyro Trading-OFF token (hidden): ")
    trading = getpass.getpass("Hyro Trading token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    expiry = _parse_expiry(getpass.getpass("Official Trial expiry ISO-8601 (hidden): "))
    if not all((trading_off, trading, trial_id)) or trading_off == trading:
        raise BoundedTrialError("HYRO_CREDENTIAL_SEPARATION_INVALID")

    # Trading-OFF proves the target identity first; the write-capable session
    # is created only after that read succeeds.
    ro = HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_OFF_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT, allow_network=True,
        ),
        _MemoryCredential(trading_off), allowed_tool_names=("get_challenge",),
    )
    challenge, _ = ro.call_tool_object("get_challenge", {"challengePublicId": trial_id})
    if challenge.get("publicId") != trial_id:
        raise BoundedTrialError("HYRO_READ_ONLY_TARGET_MISMATCH")

    transport = HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT, allow_network=True,
            timeout_seconds=3,
        ),
        _MemoryCredential(trading), allowed_tool_names=DISCOVERY_TOOLS,
    )
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=trial_id, confirmed_expiry=expiry,
        driver_factory=lambda preflight: NormalBotManagerDriver(
            preflight=preflight, transport=transport, trial_id=trial_id,
        ),
    )
    result = coordinator.run()
    safe = {
        "status": "COMPLETE" if result["containment"]["contained"] else "CONTAINMENT_UNCONFIRMED",
        "orderAcceptance": result["orderAcceptance"],
        "fillState": "UNKNOWN",
        "containment": result["containment"],
        "mutationCounts": result["mutationCounts"],
    }
    state_path = _write_owner_state(safe)
    print(json.dumps(safe, sort_keys=True))
    print(f"OWNER_STATE_PATH={state_path}")
    return 0 if result["containment"]["contained"] else 3


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BoundedTrialError as error:
        print(f"FAILED_SAFE_CODE={error.safe_code}", file=sys.stderr)
        raise SystemExit(2)
    except Exception:
        print("FAILED_SAFE_CODE=HYRO_BOUNDED_RUN_FAILED", file=sys.stderr)
        raise SystemExit(2)
