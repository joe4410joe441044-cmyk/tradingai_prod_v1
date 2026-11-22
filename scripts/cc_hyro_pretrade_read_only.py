#!/usr/bin/env python3
"""Owner-only Hyro pretrade read/preview runner; no mutation tool is allowed."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import getpass
import json
import os
from pathlib import Path
import signal
import sys
from typing import Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import HYRO_OFFICIAL_MCP_ENDPOINT, HyroMcpHttpConfig, HyroMcpHttpTransport
from backend.prop_trading.hyro_bounded_trial_runner import (
    BoundedTrialCoordinator,
    BoundedTrialError,
    ReadSnapshot,
    assess_validity,
)
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential

READ_ONLY_TOOLS = (
    "get_challenge", "get_stage_metrics", "get_instruments", "preview_order",
    "list_open_orders", "list_positions",
)
MAX_TOOL_CALLS = 64  # challenge + metrics + 3x20 paged reads + instrument + preview
MAX_PREVIEW_CALLS = 1  # one non-ordering preview per run; no automatic retry
FORBIDDEN_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage",
})
if FORBIDDEN_TOOLS.intersection(READ_ONLY_TOOLS):
    raise RuntimeError("HYRO_PRETRADE_ALLOWLIST_INVALID")

READ_ITEMS = (
    "challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview",
)


class _ReadOnlyTransport:
    def __init__(self, inner):
        self._inner = inner
        self.calls = []

    def initialize_and_list_tools(self):
        return self._inner.initialize_and_list_tools()

    def call_tool_object(self, name, arguments):
        if name not in READ_ONLY_TOOLS:
            raise BoundedTrialError("HYRO_PRETRADE_MUTATION_BLOCKED")
        if len(self.calls) >= MAX_TOOL_CALLS:
            raise BoundedTrialError("HYRO_PRETRADE_READ_CALL_LIMIT")
        if name == "preview_order" and self.calls.count("preview_order") >= MAX_PREVIEW_CALLS:
            raise BoundedTrialError("HYRO_PRETRADE_PREVIEW_LIMIT")
        self.calls.append(name)
        return self._inner.call_tool_object(name, arguments)


def _usdt(value):
    if value is None:
        return None
    text = str(value)
    return text if "USDT" in text else f"{text} USDT"


def _official_expiry_view(snapshot, now):
    """Only an official expiry field can ever produce CONFIRMED/EXPIRED."""

    expiry = snapshot.official_expiry
    if expiry is None:
        return None, "UNKNOWN", "UNCONFIRMED"
    expiry = expiry.astimezone(timezone.utc)
    if expiry <= now:
        return expiry, "OFFICIAL", "EXPIRED"
    return expiry, "OFFICIAL", "CONFIRMED"


def _read_status(snapshot):
    present = [snapshot.data.get(name) is not None for name in READ_ITEMS]
    if snapshot.reasons:
        return "PARTIAL" if any(present) else "FAILED"
    return "SUCCESS" if all(present) else "PARTIAL"


def _overall_state(read_status, validity):
    if read_status == "FAILED":
        return "BLOCKED"
    if validity.hard_reasons:
        return "BLOCKED"
    if read_status == "SUCCESS" and validity.status == "PASS":
        return "READY"
    # Retrieval or required-field gaps without an explicit disqualification are
    # shown as PARTIAL.  They still block new orders; they do not claim closure.
    return "PARTIAL"


def _local_notional(quantity, reference):
    if quantity is None or reference is None:
        return None
    try:
        return Decimal(str(quantity)) * Decimal(str(reference))
    except (InvalidOperation, ValueError):
        return None


def _validity_blockers(validity):
    individual = {}
    for code in validity.reasons:
        if code == "HYRO_TARGET_ID_MISMATCH":
            individual.setdefault("target", code)
        elif code == "HYRO_STAGE_TYPE_NOT_ELIGIBLE":
            individual.setdefault("stage", code)
        elif code == "HYRO_STAGE_UNCONFIRMED":
            individual.setdefault("stage", code)
        elif code == "HYRO_RISK_UNCONFIRMED":
            individual.setdefault("risk", code)
        elif code == "HYRO_INSTRUMENT_UNCONFIRMED":
            individual.setdefault("instrument", code)
        elif code == "HYRO_POSITIONS_UNCONFIRMED":
            individual.setdefault("positions", code)
        elif code == "HYRO_OPEN_ORDERS_UNCONFIRMED":
            individual.setdefault("openOrders", code)
        elif code == "HYRO_TRIAL_EXPIRED":
            individual.setdefault("expiry", code)
        elif code.startswith("HYRO_TRIAL_") or code.startswith("HYRO_CHALLENGE_"):
            individual.setdefault("challenge", code)
        else:
            individual.setdefault("validity", code)
    return individual


def _instrument_summary(instrument):
    fields = ("qtyStep", "minOrderQty", "maxOrderQty", "maxMarketOrderQty", "minNotional", "tickSize")
    if not isinstance(instrument, Mapping) or any(instrument.get(name) is None for name in fields):
        return "UNCONFIRMED"
    return (
        f"BASE_ASSET qty step={instrument['qtyStep']} min={instrument['minOrderQty']} "
        f"marketMax={instrument['maxMarketOrderQty']} limitMax={instrument['maxOrderQty']}; "
        f"QUOTE_ASSET minNotional={instrument['minNotional']}; "
        f"QUOTE_PER_BASE_ASSET tick={instrument['tickSize']}"
    )


def _read_diagnostics(snapshot):
    stages = ("inventory",) + READ_ITEMS
    failure_stage = next((name for name in stages if name in snapshot.blockers), "NONE")
    diagnostics = {
        "failureStage": failure_stage,
        "failureCodes": dict(snapshot.blockers),
        "itemsObtained": [name for name in READ_ITEMS if snapshot.data.get(name) is not None],
        "inventoryVerified": "inventory" not in snapshot.blockers,
    }
    classifications = {
        name: dict(value)
        for name, value in getattr(snapshot, "error_classifications", {}).items()
        if isinstance(name, str) and isinstance(value, Mapping)
    }
    if classifications:
        diagnostics["errorClassifications"] = classifications
    return diagnostics


def safe_state(snapshot: ReadSnapshot):
    now = datetime.now(timezone.utc)
    expiry, expiry_source, expiry_status = _official_expiry_view(snapshot, now)
    validity = assess_validity(snapshot, now)
    read_status = _read_status(snapshot)
    state = _overall_state(read_status, validity)
    data = snapshot.data
    stage = data.get("stage") if isinstance(data.get("stage"), Mapping) else {}
    instrument = data.get("instrument") if isinstance(data.get("instrument"), Mapping) else {}
    preview = data.get("preview") if isinstance(data.get("preview"), Mapping) else {}
    gate = snapshot.instrument_gate

    quantity = str(gate.quantity) if gate is not None else instrument.get("minOrderQty")
    if gate is not None:
        reference = str(gate.reference_price)
        notional = str(gate.notional)
        notional_basis = gate.notional_basis
        margin = gate.initial_margin if gate.initial_margin is not None else preview.get("initialMargin")
        all_in = gate.all_in_cost if gate.all_in_cost is not None else preview.get("allInCost")
    else:
        reference = preview.get("referencePrice")
        provider_notional = preview.get("estimatedNotional")
        if provider_notional is not None:
            notional, notional_basis = provider_notional, "PROVIDER"
        else:
            local = _local_notional(quantity, reference)
            notional = str(local) if local is not None else None
            notional_basis = "LOCAL_ESTIMATE" if local is not None else "UNKNOWN"
        margin = preview.get("initialMargin")
        all_in = preview.get("allInCost")

    blockers = list(snapshot.reasons)
    blockers.extend(validity.reasons)
    blockers = list(dict.fromkeys(blockers))

    individual = dict(snapshot.blockers)
    for name, code in _validity_blockers(validity).items():
        individual.setdefault(name, code)

    return {
        "state": state,
        "readStatus": read_status,
        "source": "HYRO_OFFICIAL_MCP_READ_PREVIEW_ONLY",
        "observedAt": now.isoformat(),
        "target": {
            "account": "対象Trial（ID非表示・完全一致確認済み）" if snapshot.identity_verified else "対象Trial（未確認）",
            "accountVerified": snapshot.identity_verified,
            "stage": stage.get("type") or "UNKNOWN",
            "expiry": expiry.astimezone(timezone.utc).isoformat() if expiry is not None else None,
            "expiryStatus": expiry_status,
            "expirySource": expiry_source,
            "key": snapshot.target_key if snapshot.target_key else None,
        },
        "read": {
            "challenge": data.get("challenge"),
            "stage": data.get("stage"),
            "metrics": data.get("metrics"),
            "positions": data.get("positions"),
            "openOrders": data.get("openOrders"),
            "instrument": data.get("instrument"),
            "preview": data.get("preview"),
            "orderPlan": data.get("orderPlan"),
            "completeness": data.get("completeness"),
        },
        "order": {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "leverage": "1x",
            "quantity": quantity,
            "quantityBasis": "MIN_ORDER_QTY_STEP_ALIGNED" if quantity is not None else None,
            "estimatedNotional": _usdt(notional),
            "notionalBasis": notional_basis,
            "notionalCap": "100 USDT (MARKET price movement not guaranteed)",
            "maximumSubmissions": 1,
            "referencePrice": _usdt(reference),
            "priceSource": "PREVIEW_ESTIMATED_FILL" if reference is not None else "UNKNOWN",
            "priceObservedAt": now.isoformat(),
            "initialMargin": _usdt(margin),
            "allInCost": _usdt(all_in),
            "instrumentConstraints": _instrument_summary(instrument),
        },
        "containment": {
            "lossMonitoringThreshold": "25 USDT (NOT GUARANTEED)",
            "monitoringDeadline": "30 seconds",
            "cancel": "SAME_ORDER_LINK_ID_MAX_ONCE",
            "close": "ONE_WAY_EXPOSURE_REDUCE_ONLY_MAX_ONCE",
            "fill": "UNKNOWN",
            "stop": "IMMEDIATE_NEW_ENTRY_BLOCK_NOT_CANCEL_OR_CLOSE",
        },
        "preOrderValidity": {
            "status": validity.status,
            "targetMatches": validity.target_matches,
            "challengeActive": validity.challenge_active,
            "stageConfirmed": validity.stage_confirmed,
            "riskConfirmed": validity.risk_confirmed,
            "instrumentConfirmed": validity.instrument_confirmed,
            "positionsComplete": validity.positions_complete,
            "ordersComplete": validity.orders_complete,
            "expiryStatus": validity.expiry_status,
            "hardReasons": list(validity.hard_reasons),
            "unknownReasons": list(validity.unknown_reasons),
        },
        "orderAuthority": "BLOCKED",
        "blockers": blockers,
        "individualBlockers": individual,
        "readDiagnostics": _read_diagnostics(snapshot),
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


def _interrupted(_signum, _frame):
    raise KeyboardInterrupt


def main():
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise BoundedTrialError("TTY_REQUIRED")
    signal.signal(signal.SIGINT, _interrupted)
    signal.signal(signal.SIGTERM, _interrupted)
    # Exactly two connection inputs.  No expiry prompt exists; any official
    # expiry is read from the provider response instead.
    token = getpass.getpass("Hyro Trading ON token (hidden): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        raise BoundedTrialError("HYRO_PRETRADE_INPUT_REQUIRED")
    transport = _ReadOnlyTransport(HyroMcpHttpTransport(
        HyroMcpHttpConfig(credential_reference="HYRO_MCP_TRADING_TOKEN", endpoint=HYRO_OFFICIAL_MCP_ENDPOINT, allow_network=True, timeout_seconds=3),
        _MemoryCredential(token), allowed_tool_names=READ_ONLY_TOOLS,
    ))
    coordinator = BoundedTrialCoordinator(
        transport=transport, trial_public_id=trial_id, confirmed_expiry=None,
        driver_factory=lambda _preflight: None,
    )
    include_preview = "--diagnostics-only" not in sys.argv[1:]
    state = safe_state(coordinator.collect_read_only(include_preview=include_preview))
    state["toolCalls"] = ",".join(transport.calls) or "NONE"
    state["toolCallCount"] = len(transport.calls)
    path = write_state(state)
    print(f"PRETRADE_STATUS={state['state']}")
    print(f"READ_STATUS={state['readStatus']}")
    print(f"EXPIRY_STATUS={state['target']['expiryStatus']}")
    print(f"TARGET_BINDING_KEY={state['target']['key']}")
    print("ORDER_AUTHORITY=BLOCKED")
    print(f"OWNER_STATE_PATH={path}")
    print(f"TOOL_CALL_COUNT={len(transport.calls)}; MAX_TOOL_CALLS={MAX_TOOL_CALLS}")
    print(f"PREVIEW_CALL_COUNT={transport.calls.count('preview_order')}; MAX_PREVIEW_CALLS={MAX_PREVIEW_CALLS}")
    print("MUTATION_CALL_COUNT=0; AUTO_RETRY=NONE")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BoundedTrialError as error:
        print(f"FAILED_SAFE_CODE={error.safe_code}", file=sys.stderr)
        raise SystemExit(2)
    except KeyboardInterrupt:
        print("FAILED_SAFE_CODE=HYRO_PRETRADE_INTERRUPTED", file=sys.stderr)
        raise SystemExit(2)
    except Exception:
        print("FAILED_SAFE_CODE=HYRO_PRETRADE_FAILED", file=sys.stderr)
        raise SystemExit(2)
