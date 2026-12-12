#!/usr/bin/env python3
"""Owner-interactive launcher for the bounded multi-cycle Hyro session.

This is the session-level counterpart of ``cc_hyro_bounded_trial_runner``.
The owner types the two hidden inputs *once* (Trading ON token and the current
Trial public ID) and approves the fixed multi-cycle scope *once*.  The durable
session then runs up to the approved number of cycles with no further execution
id, approval phrase or per-step confirmation.

The script never accepts a credential or identifier on argv, never prints a
secret or raw provider response, and refuses non-TTY stdin.  A restart always
starts from a read-only reconciliation and never silently issues a fresh
trading allowance.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import getpass
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import uuid

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_mcp_trading_adapter import DISCOVERY_TOOLS
from backend.money_management.loss_execution_guard_models import (
    LossExecutionEntryDecision,
    LossExecutionOperation,
)
from backend.money_management.loss_execution_integration import (
    LossExecutionAdmissionReason,
    LossExecutionAdmissionResult,
)
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialError,
    Preflight,
    target_binding_key,
)
from backend.prop_trading.hyro_session_runner import (
    DEFAULT_SESSION_POLICY,
    MODE_NEW,
    MODE_RECONCILE,
    MODE_RESUME,
    SessionCoordinator,
    SessionError,
    SessionPolicy,
    SessionStore,
    build_isolated_mm_config,
)
from scripts.cc_hyro_bounded_trial_runner import (
    NormalBotManagerDriver,
    _MemoryCredential,
    _governing_configuration_authority,
    verify_target_binding,
)


# The approved immutable binding for the current FREE Trial account.  A Trial
# change must be registered explicitly; it is never inferred from the input.
EXPECTED_TARGET_BINDING_KEY = "697e0f4443472051103b2d11a739ed63"

READ_IDENTITY_TOOLS = ("get_challenge",)
# The trade session needs the shared history read the session accounting uses.
SESSION_TOOLS = tuple(dict.fromkeys(DISCOVERY_TOOLS + ("get_stage_trades",)))

SCOPE_CONFIRMATION_PHRASE = "APPROVE BOUNDED MULTI-CYCLE SESSION"


def _json_default(value):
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


def _write_report(payload) -> Path:
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_session_run_{stamp}"
    body = (
        json.dumps(payload, sort_keys=True, default=_json_default) + "\n"
    ).encode("utf-8")
    temporary = directory / f".{base}.{uuid.uuid4().hex}.tmp"
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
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


def _collect_owner_inputs() -> tuple[str, str]:
    """Collect exactly two hidden inputs once for the whole session."""

    trading = getpass.getpass("Hyro Trading ON token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not trading or not trial_id:
        raise SessionError("HYRO_SESSION_INPUT_REQUIRED")
    return trading, trial_id


def _print_scope_and_confirm(policy: SessionPolicy) -> None:
    print("=== HYRO BOUNDED MULTI-CYCLE SESSION — EXECUTION SCOPE ===")
    print(f"Target : current FREE Trial bound to key {EXPECTED_TARGET_BINDING_KEY}")
    print(
        f"Order  : {policy.symbol} / {policy.side} / {policy.order_type} / "
        f"{policy.leverage}x / {policy.quantity} BTC"
    )
    print(f"Cycles : max {policy.max_cycles}; concurrent positions max "
          f"{policy.max_concurrent_positions}")
    print(
        f"Per cyc: new<= {policy.max_new_orders_per_cycle}, "
        f"cancel<= {policy.max_cancels_per_cycle}, "
        f"close<= {policy.max_closes_per_cycle}; monitor "
        f"~{policy.max_monitor_seconds}s"
    )
    print(
        f"Budget : notional<={policy.notional_cap} USDT/cycle; session loss "
        f"budget={policy.loss_budget_usdt} USDT; session time<="
        f"{policy.max_session_seconds}s"
    )
    print("Forbid : other symbol, SELL entry, qty/leverage increase, protection")
    print("         order, paid account, Production/BOT/systemd change")
    print("Unknown: ambiguous send is never resent; reconcile read-only first")
    response = input(
        f"Type exactly '{SCOPE_CONFIRMATION_PHRASE}' to continue (anything else aborts): "
    )
    if response.strip() != SCOPE_CONFIRMATION_PHRASE:
        raise SessionError("HYRO_SESSION_SCOPE_NOT_CONFIRMED")


def _session_entry_guard(admission: LossExecutionAdmissionResult):
    """Reflect the already-evaluated session MM admission in the engine path."""

    def guard(intent):
        side = str(getattr(intent, "requested_side", "") or "").upper()
        if side != "BUY" or admission.operation is not LossExecutionOperation.NEW_BUY:
            return LossExecutionAdmissionResult(
                operation=LossExecutionOperation.NEW_BUY,
                decision=LossExecutionEntryDecision.BLOCK,
                allowed=False,
                reason=LossExecutionAdmissionReason.EXECUTION_INTENT_INVALID,
                generated_at=datetime.now(timezone.utc),
                revision=None,
                sequence=None,
                detail_reason="HYRO_SESSION_ENTRY_INTENT_MISMATCH",
            )
        return admission

    return guard


def build_driver_builder(transport, trial_id: str):
    def builder(preflight: Preflight, admission: LossExecutionAdmissionResult):
        return NormalBotManagerDriver(
            preflight=preflight,
            transport=transport,
            trial_id=trial_id,
            entry_guard=_session_entry_guard(admission),
            mm_config_provider=lambda: build_isolated_mm_config(),
            # FIX-U1: the same provider main.py wires.  Without an applied and
            # verified contract the driver refuses to arm.
            configuration_authority=_governing_configuration_authority(),
        )

    return builder


def _session_state_digest(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _safe_report(report, *, store: SessionStore) -> None:
    state_path = store.current_path
    print(json.dumps(report, sort_keys=True, default=_json_default))
    print(f"SESSION_STATE_PATH={state_path}")
    digest = _session_state_digest(state_path)
    print(f"SESSION_STATE_SHA256={digest or 'UNAVAILABLE'}")


def _persist_and_report(payload, *, store: SessionStore) -> Path | None:
    try:
        path = _write_report(payload)
    except Exception as error:
        safe = dict(payload)
        safe["status"] = "STATE_UNCONFIRMED"
        safe["statePersisted"] = False
        safe["ownerStateWriteError"] = type(error).__name__
        print(json.dumps(safe, sort_keys=True, default=_json_default), file=sys.stderr)
        print("OWNER_STATE_PATH=WRITE_FAILED", file=sys.stderr)
        return None
    _safe_report(payload, store=store)
    print(f"OWNER_STATE_PATH={path}")
    return path


def _mode_from_argv(argv: list[str]) -> str:
    mode = MODE_RECONCILE
    for index, value in enumerate(argv):
        if value == "--mode":
            if index + 1 >= len(argv):
                raise SessionError("HYRO_SESSION_MODE_INVALID")
            mode = argv[index + 1]
        elif value.startswith("--mode="):
            mode = value.split("=", 1)[1]
    if mode not in (MODE_NEW, MODE_RESUME, MODE_RECONCILE):
        raise SessionError("HYRO_SESSION_MODE_INVALID")
    return mode


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # The strategy-driven candidate is dispatched from this same session CLI.
    # It never changes the default fixed-BUY session path below.
    if any(
        value == "--strategy-mode" or value.startswith("--strategy-mode=")
        or value == "--session-mode" or value.startswith("--session-mode=")
        for value in argv
    ):
        from scripts.cc_hyro_strategy_session_runner import main as strategy_main

        return strategy_main(argv)
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2

    def interrupted(_signum, _frame):
        raise SessionError("HYRO_SESSION_INTERRUPTED")

    signal.signal(signal.SIGINT, interrupted)
    signal.signal(signal.SIGTERM, interrupted)

    store = SessionStore()
    stage = "MODE"
    binding: str | None = None
    try:
        mode = _mode_from_argv(argv)
        # A new or resumed session can send; require the one overall approval.
        stage = "SCOPE_CONFIRMATION"
        _print_scope_and_confirm(DEFAULT_SESSION_POLICY)

        stage = "INPUT"
        trading, trial_id = _collect_owner_inputs()
        stage = "TARGET_BINDING"
        binding = verify_target_binding(trial_id)

        # Read-only identity proof first, using the same credential with a
        # narrow allowlist.
        stage = "READ_ONLY_IDENTITY"
        read_transport = HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference="HYRO_MCP_TRADING_TOKEN",
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
            ),
            _MemoryCredential(trading),
            allowed_tool_names=READ_IDENTITY_TOOLS,
        )
        challenge, _format = read_transport.call_tool_object(
            "get_challenge", {"challengePublicId": trial_id},
        )
        if challenge.get("publicId") != trial_id:
            raise SessionError("HYRO_SESSION_READ_ONLY_TARGET_MISMATCH")

        stage = "TRADING_SESSION"
        transport = HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference="HYRO_MCP_TRADING_TOKEN",
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
                timeout_seconds=3,
            ),
            _MemoryCredential(trading),
            allowed_tool_names=SESSION_TOOLS,
        )
        coordinator = SessionCoordinator(
            transport=transport,
            trial_public_id=trial_id,
            expected_binding_key=binding,
            driver_builder=build_driver_builder(transport, trial_id),
            store=store,
        )
        stage = "RUN"
        report = coordinator.run(mode=mode)
        safe = {
            "status": report.get("status"),
            "stopReason": report.get("stopReason"),
            "mode": mode,
            "sessionId": report.get("sessionId"),
            "targetBindingKey": binding,
            "counters": report.get("counters"),
            "loss": report.get("loss"),
            "pendingCycleId": report.get("pendingCycleId"),
            "deadlineAt": report.get("deadlineAt"),
            "cycles": report.get("cycles"),
            "reconcile": report.get("reconcile"),
            "policy": DEFAULT_SESSION_POLICY.to_dict(),
        }
        _persist_and_report(safe, store=store)
        return 0 if report.get("status") in ("COMPLETE", "STOPPED") else 3
    except (SessionError, BoundedTrialError) as error:
        safe_code = getattr(error, "safe_code", "HYRO_SESSION_FAILED")
        payload = {
            "status": "FAILED_SAFE",
            "failureStage": stage,
            "safeErrorCode": safe_code,
            "targetBindingKey": binding,
            "mode": _safe_mode(argv),
            "rawResponseStored": False,
        }
        _persist_and_report(payload, store=store)
        print(f"FAILED_SAFE_CODE={safe_code}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        payload = {
            "status": "FAILED_SAFE",
            "failureStage": stage,
            "safeErrorCode": "HYRO_SESSION_INTERRUPTED",
            "targetBindingKey": binding,
            "rawResponseStored": False,
        }
        _persist_and_report(payload, store=store)
        print("FAILED_SAFE_CODE=HYRO_SESSION_INTERRUPTED", file=sys.stderr)
        return 2
    except Exception:
        payload = {
            "status": "FAILED_SAFE",
            "failureStage": stage,
            "safeErrorCode": "HYRO_SESSION_FAILED",
            "targetBindingKey": binding,
            "rawResponseStored": False,
        }
        _persist_and_report(payload, store=store)
        print("FAILED_SAFE_CODE=HYRO_SESSION_FAILED", file=sys.stderr)
        return 2


def _safe_mode(argv: list[str]) -> str:
    try:
        return _mode_from_argv(argv)
    except SessionError:
        return "INVALID"


if __name__ == "__main__":
    raise SystemExit(main())
