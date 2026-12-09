#!/usr/bin/env python3
"""One-shot, owner-run Hyro BTCUSDT instrument-contract diagnostic.

The probe verifies the hidden Trial id with ``get_challenge`` and calls only
``get_instruments`` once. It records a fixed allowlist of public instrument
constraint paths/values; raw payloads, arbitrary keys, ids and credentials are
never written. It cannot preview or mutate an order and never retries.
"""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import getpass
import hashlib
import json
import os
from pathlib import Path
import sys
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import (
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.execution.hyro_read_payload import rows
from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential

SYMBOL = "BTCUSDT"
ALLOWED_TOOLS = ("get_challenge", "get_instruments")
MAX_TOOL_CALLS = 2

# These are diagnostic candidates only. Presence is evidence; absence is not.
# A path is not adopted by the order parser until its provider meaning/unit is
# separately confirmed.
CONSTRAINT_PATHS: dict[str, tuple[tuple[str, ...], ...]] = {
    "qtyStep": (
        ("qtyStep",), ("qty_step",),
        ("lotSizeFilter", "qtyStep"),
        ("lot_size_filter", "qty_step"),
    ),
    "minOrderQty": (
        ("minOrderQty",), ("min_order_qty",),
        ("lotSizeFilter", "minOrderQty"),
        ("lot_size_filter", "min_order_qty"),
    ),
    "maxOrderQty": (
        ("maxOrderQty",), ("max_order_qty",),
        ("lotSizeFilter", "maxOrderQty"),
        ("lot_size_filter", "max_order_qty"),
    ),
    "maxMarketOrderQty": (
        ("maxMktOrderQty",), ("maxMarketOrderQty",),
        ("max_mkt_order_qty",), ("max_market_order_qty",),
        ("lotSizeFilter", "maxMktOrderQty"),
        ("lotSizeFilter", "maxMarketOrderQty"),
        ("lot_size_filter", "max_mkt_order_qty"),
    ),
    "minNotional": (
        ("minNotional",), ("min_notional",),
        ("minOrderValue",), ("min_order_value",),
        ("minOrderNotional",), ("min_order_notional",),
        ("lotSizeFilter", "minNotionalValue"),
        ("lotSizeFilter", "minNotional"),
        ("lot_size_filter", "min_notional_value"),
    ),
    "tickSize": (
        ("tickSize",), ("tick_size",), ("priceStep",), ("price_step",),
        ("priceFilter", "tickSize"),
        ("price_filter", "tick_size"),
    ),
}

SAFE_CONTAINERS = (
    "lotSizeFilter", "lot_size_filter", "priceFilter", "price_filter",
    "leverageFilter", "leverage_filter",
)


def _at_path(value: Mapping[str, Any], path: tuple[str, ...]) -> object:
    current: object = value
    for part in path:
        if not isinstance(current, Mapping) or part not in current:
            return None
        current = current[part]
    return current


def _positive_decimal_text(value: object) -> str | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    if not parsed.is_finite() or parsed <= 0:
        return None
    return format(parsed, "f")


def _constraint(row: Mapping[str, Any], paths: tuple[tuple[str, ...], ...]) -> dict[str, Any]:
    matches: list[tuple[str, str]] = []
    invalid_paths: list[str] = []
    for path in paths:
        raw = _at_path(row, path)
        if raw is None:
            continue
        safe_path = ".".join(path)
        numeric = _positive_decimal_text(raw)
        if numeric is None:
            invalid_paths.append(safe_path)
        else:
            matches.append((safe_path, numeric))
    if invalid_paths:
        return {"status": "INVALID", "paths": invalid_paths}
    if not matches:
        return {"status": "MISSING"}
    values = {value for _path, value in matches}
    if len(values) != 1:
        return {"status": "AMBIGUOUS", "paths": [path for path, _ in matches]}
    return {
        "status": "OBSERVED",
        "path": matches[0][0],
        "value": matches[0][1],
        "duplicateEquivalentPaths": [path for path, _ in matches[1:]],
    }


class _CountingTransport:
    def __init__(self, inner) -> None:
        self._inner = inner
        self.tool_call_count = 0

    def initialize_and_list_tools(self):
        return self._inner.initialize_and_list_tools()

    def call_tool_object(self, name: str, arguments: Mapping[str, Any]):
        if name not in ALLOWED_TOOLS or self.tool_call_count >= MAX_TOOL_CALLS:
            raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_CALL_LIMIT")
        self.tool_call_count += 1
        return self._inner.call_tool_object(name, arguments)


def probe(transport, trial_id: str) -> dict[str, Any]:
    discovery = transport.initialize_and_list_tools()
    tools = {getattr(tool, "name", None): tool for tool in getattr(discovery, "tools", ())}
    for name in ALLOWED_TOOLS:
        if name not in tools:
            raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_TOOL_MISSING")

    challenge, _ = transport.call_tool_object(
        "get_challenge", {"challengePublicId": trial_id},
    )
    if challenge.get("publicId") != trial_id:
        raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_IDENTITY_MISMATCH")
    status = challenge.get("status")
    if not isinstance(status, str) or status.lower() != "active":
        raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_CHALLENGE_NOT_ACTIVE")
    stage = challenge.get("currentStage")
    stage_type = stage.get("type") if isinstance(stage, Mapping) else None

    payload, result_format = transport.call_tool_object(
        "get_instruments", {"challengePublicId": trial_id, "symbol": SYMBOL},
    )
    parsed_rows = rows(payload)
    if parsed_rows is None:
        raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_CONTAINER_UNKNOWN")
    if "nextPageCursor" not in payload or payload.get("nextPageCursor") != "":
        raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_PAGE_INCOMPLETE")
    matches = [row for row in parsed_rows if row.get("symbol") == SYMBOL]
    if len(matches) != 1:
        raise BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_SYMBOL_AMBIGUOUS")
    row = matches[0]
    constraints = {
        name: _constraint(row, paths) for name, paths in CONSTRAINT_PATHS.items()
    }
    return {
        "source": "HYRO_OFFICIAL_MCP_INSTRUMENT_CONTRACT_DIAGNOSTIC",
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "outcome": "OK",
        "target": {
            "identityVerified": True,
            "status": "ACTIVE",
            "stageType": stage_type if isinstance(stage_type, str) else "UNKNOWN",
            "symbol": SYMBOL,
        },
        "resultFormat": result_format,
        "containersPresent": [name for name in SAFE_CONTAINERS if isinstance(row.get(name), Mapping)],
        "constraints": constraints,
        "semanticContractStatus": "REQUIRES_OFFICIAL_MAPPING_REVIEW",
        "toolCalls": "get_challenge,get_instruments",
        "toolCallCount": MAX_TOOL_CALLS,
        "previewCalls": 0,
        "orderCalls": 0,
        "mutationCalls": 0,
        "orderAuthority": "BLOCKED",
    }


def failure_state(error: BoundedTrialError, *, tool_call_count: int) -> dict[str, Any]:
    return {
        "source": "HYRO_OFFICIAL_MCP_INSTRUMENT_CONTRACT_DIAGNOSTIC",
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "outcome": "FAILED_SAFE",
        "failureCode": error.safe_code,
        "toolCallCount": tool_call_count,
        "previewCalls": 0,
        "orderCalls": 0,
        "mutationCalls": 0,
        "orderAuthority": "BLOCKED",
    }


def write_state(payload: Mapping[str, Any]) -> Path:
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"cc_hyro_instrument_contract_{datetime.now(timezone.utc):%Y%m%d_%H%M%SZ}.json"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, sort_keys=True)
        handle.write("\n")
    return path


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        print("FAILED_SAFE_CODE=TTY_REQUIRED", file=sys.stderr)
        return 2
    token = getpass.getpass("Hyro Trading token (hidden, instrument read only): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        print("FAILED_SAFE_CODE=HYRO_INSTRUMENT_DIAGNOSTIC_INPUT_REQUIRED", file=sys.stderr)
        return 2
    transport = _CountingTransport(HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
            allow_network=True,
            timeout_seconds=3,
        ),
        _MemoryCredential(token),
        allowed_tool_names=ALLOWED_TOOLS,
    ))
    try:
        state = probe(transport, trial_id)
    except BoundedTrialError as error:
        state = failure_state(error, tool_call_count=transport.tool_call_count)
        result = 2
    except Exception:
        state = failure_state(
            BoundedTrialError("HYRO_INSTRUMENT_DIAGNOSTIC_FAILED"),
            tool_call_count=transport.tool_call_count,
        )
        result = 2
    else:
        result = 0
    path = write_state(state)
    print(f"INSTRUMENT_DIAGNOSTIC_STATUS={state['outcome']}")
    if state["outcome"] != "OK":
        print(f"FAILED_SAFE_CODE={state['failureCode']}")
    print(f"OWNER_RESULT_PATH={path}")
    print(f"RESULT_SHA256={_sha256(path)}")
    print(f"MAX_TOOL_CALLS={MAX_TOOL_CALLS}")
    print("PREVIEW_CALL_COUNT=0")
    print("ORDER_CALL_COUNT=0")
    print("MUTATION_CALL_COUNT=0")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
