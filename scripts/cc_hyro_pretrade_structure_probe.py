#!/usr/bin/env python3
"""Owner-only, one-shot structure probe for the three unresolved trade reads.

It verifies the target Trial with ``get_challenge`` and then calls exactly
``list_positions``, ``list_open_orders`` and ``get_instruments`` once each.  It
never calls ``preview_order`` or any mutation tool, never retries, and writes a
value-free structure report (recognised key names/types, capped array lengths,
``BTCUSDT`` match, pagination/success markers).  Unknown/dynamic key names and
all response values are discarded.
"""

from __future__ import annotations

from datetime import datetime, timezone
import getpass
import hashlib
import json
import os
from pathlib import Path
import re
import signal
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
from backend.prop_trading.hyro_bounded_trial_runner import BoundedTrialError
from scripts.cc_hyro_bounded_trial_runner import _MemoryCredential

PROBE_TOOLS = ("list_positions", "list_open_orders", "get_instruments")
FORBIDDEN_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage", "preview_order",
})
if FORBIDDEN_TOOLS.intersection(PROBE_TOOLS):
    raise RuntimeError("HYRO_STRUCTURE_PROBE_ALLOWLIST_INVALID")

_SAFE_ENUM = re.compile(r"^[A-Za-z0-9_.:-]{1,32}$")
MAX_TOOL_CALLS = 1 + len(PROBE_TOOLS)


def _safe_enum(value: object) -> str:
    if isinstance(value, str) and _SAFE_ENUM.fullmatch(value):
        return value
    return "UNKNOWN"


def probe(transport, trial_id: str) -> dict[str, Any]:
    discovery = transport.initialize_and_list_tools()
    advertised = {
        getattr(tool, "name", None) for tool in getattr(discovery, "tools", ())
    }
    if any(name not in advertised for name in PROBE_TOOLS):
        raise BoundedTrialError("HYRO_STRUCTURE_PROBE_TOOL_MISSING")

    challenge = transport.call_tool_object(
        "get_challenge", {"challengePublicId": trial_id}
    )
    if not isinstance(challenge, Mapping):
        raise BoundedTrialError("HYRO_STRUCTURE_PROBE_CHALLENGE_INVALID")
    if challenge.get("publicId") != trial_id:
        raise BoundedTrialError("HYRO_STRUCTURE_PROBE_IDENTITY_MISMATCH")
    stage = challenge.get("currentStage")
    reports: dict[str, Any] = {}
    for name in PROBE_TOOLS:
        report = transport.call_tool_structure(
            name, {"challengePublicId": trial_id}
        )
        reports[name] = report.as_safe_dict()

    return {
        "source": "HYRO_OFFICIAL_MCP_STRUCTURE_PROBE",
        "observedAt": datetime.now(timezone.utc).isoformat(),
        "target": {
            "identityVerified": True,
            "status": _safe_enum(challenge.get("status")),
            "stageType": _safe_enum(stage.get("type")) if isinstance(stage, Mapping) else "UNKNOWN",
        },
        "tools": reports,
        "toolCalls": "get_challenge," + ",".join(PROBE_TOOLS),
        "toolCallCount": MAX_TOOL_CALLS,
        "mutationCalls": 0,
        "orderCalls": 0,
    }


def write_probe_state(payload: Mapping[str, Any]) -> Path:
    directory = REPO_ROOT / "tmp" / "chatgpt_reviews"
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (
        f"cc_hyro_pretrade_structure_{datetime.now(timezone.utc):%Y%m%d_%H%M%SZ}.json"
    )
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


def _interrupted(_signum, _frame):
    raise KeyboardInterrupt


def main() -> int:
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise BoundedTrialError("TTY_REQUIRED")
    signal.signal(signal.SIGINT, _interrupted)
    signal.signal(signal.SIGTERM, _interrupted)
    token = getpass.getpass("Hyro Trading token (hidden, read-only): ")
    trial_id = getpass.getpass("Hyro Trial public ID (hidden): ")
    if not token or not trial_id:
        raise BoundedTrialError("HYRO_STRUCTURE_PROBE_INPUT_REQUIRED")
    transport = HyroMcpHttpTransport(
        HyroMcpHttpConfig(
            credential_reference="HYRO_MCP_TRADING_TOKEN",
            endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
            allow_network=True,
            timeout_seconds=3,
        ),
        _MemoryCredential(token),
        allowed_tool_names=("get_challenge",) + PROBE_TOOLS,
    )
    state = probe(transport, trial_id)
    path = write_probe_state(state)
    print("STRUCTURE_PROBE_STATUS=OK")
    print(f"TOOLS_PROBED={','.join(PROBE_TOOLS)}")
    print(f"OWNER_STRUCTURE_PATH={path}")
    print(f"STRUCTURE_SHA256={_sha256(path)}")
    print(f"MAX_TOOL_CALLS={MAX_TOOL_CALLS}")
    print("MUTATION_CALL_COUNT=0")
    print("ORDER_CALL_COUNT=0")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BoundedTrialError as error:
        print(f"FAILED_SAFE_CODE={error.safe_code}", file=sys.stderr)
        raise SystemExit(2)
    except KeyboardInterrupt:
        print("FAILED_SAFE_CODE=HYRO_STRUCTURE_PROBE_INTERRUPTED", file=sys.stderr)
        raise SystemExit(2)
    except Exception:
        print("FAILED_SAFE_CODE=HYRO_STRUCTURE_PROBE_FAILED", file=sys.stderr)
        raise SystemExit(2)
