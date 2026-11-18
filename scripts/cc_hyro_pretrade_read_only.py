#!/usr/bin/env python3
"""Owner-only Hyro pretrade read/preview runner; no mutation tool is allowed."""

from __future__ import annotations

from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import HYRO_OFFICIAL_MCP_ENDPOINT, HyroMcpHttpConfig, HyroMcpHttpTransport
from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialCoordinator, BoundedTrialError
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential, _parse_expiry

READ_ONLY_TOOLS = (
    "get_challenge", "get_stage_metrics", "get_instruments", "preview_order",
    "list_open_orders", "list_positions",
)
FORBIDDEN_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage",
})
if FORBIDDEN_TOOLS.intersection(READ_ONLY_TOOLS):
    raise RuntimeError("HYRO_PRETRADE_ALLOWLIST_INVALID")


class _ReadOnlyTransport:
    def __init__(self, inner):
        self._inner = inner
        self.calls = []

    def initialize_and_list_tools(self):
        return self._inner.initialize_and_list_tools()

    def call_tool_object(self, name, arguments):
        if name not in READ_ONLY_TOOLS:
            raise BoundedTrialError("HYRO_PRETRADE_MUTATION_BLOCKED")
        self.calls.append(name)
        return self._inner.call_tool_object(name, arguments)


def safe_state(preflight, expiry):
    instrument = preflight.instrument
    return {
        "state": "READY",
        "source": "HYRO_OFFICIAL_MCP_READ_PREVIEW_ONLY",
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "target": {
            "account": "対象Trial（ID非表示・完全一致確認済み）",
            "accountVerified": True,
            "stage": "EVALUATION",
            "expiry": expiry.isoformat(),
        },
        "order": {"symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "leverage": "1x", "quantity": str(instrument.quantity), "estimatedNotional": f"{instrument.notional} USDT", "maximumSubmissions": 1, "referencePrice": f"{instrument.reference_price} USDT", "initialMargin": f"{instrument.initial_margin} USDT", "allInCost": f"{instrument.all_in_cost} USDT", "instrumentConstraints": "qtyStep/minOrderQty/maxOrderQty/minNotional PREFLIGHT_VERIFIED"},
        "containment": {"lossMonitoringThreshold": "25 USDT (NOT GUARANTEED)", "monitoringDeadline": "30 seconds", "cancel": "SAME_ORDER_LINK_ID_MAX_ONCE", "close": "ONE_WAY_EXPOSURE_REDUCE_ONLY_MAX_ONCE", "fill": "UNKNOWN", "stop": "IMMEDIATE_NEW_ENTRY_BLOCK_NOT_CANCEL_OR_CLOSE"},
        "blockers": [],
        "toolCalls": "READ_OR_PREVIEW_ONLY",
        "mutationCalls": 0,
        "orderCalls": 0,
    }


def write_state(payload):
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"cc_hyro_pretrade_{datetime.now(timezone.utc):%Y%m%d_%H%M%SZ}.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
    return path


def main():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise BoundedTrialError("TTY_REQUIRED")
    token = getpass.getpass("Hyro Trading token for read/preview only (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    expiry = _parse_expiry(getpass.getpass("Official Trial expiry ISO-8601 (hidden): "))
    if not token or not trial_id:
        raise BoundedTrialError("HYRO_PRETRADE_INPUT_REQUIRED")
    transport = _ReadOnlyTransport(HyroMcpHttpTransport(
        HyroMcpHttpConfig(credential_reference="HYRO_MCP_TRADING_TOKEN", endpoint=HYRO_OFFICIAL_MCP_ENDPOINT, allow_network=True, timeout_seconds=3),
        _MemoryCredential(token), allowed_tool_names=READ_ONLY_TOOLS,
    ))
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=trial_id, confirmed_expiry=expiry,
        driver_factory=lambda _preflight: None,
    )
    state = safe_state(coordinator.preflight(), expiry)
    state["toolCalls"] = ",".join(transport.calls)
    path = write_state(state)
    print("PRETRADE_STATUS=READY")
    print(f"OWNER_STATE_PATH={path}")
    print("MUTATION_CALL_COUNT=0")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BoundedTrialError as error:
        print(f"FAILED_SAFE_CODE={error.safe_code}", file=sys.stderr)
        raise SystemExit(2)
    except Exception:
        print("FAILED_SAFE_CODE=HYRO_PRETRADE_FAILED", file=sys.stderr)
        raise SystemExit(2)
