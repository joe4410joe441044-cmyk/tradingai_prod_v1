#!/usr/bin/env python3
"""Phase 2 bounded READ-ONLY probe for the HyroTrader Native MCP (CC① §7).

Hard limits enforced here, not by policy text:

* one MCP session
* one ``initialize`` / one ``tools/list``
* at most four ``tools/call``

The transport is constructed with an explicit four-name allowlist; every other
tool (``place_order``, ``cancel_order``, ``close_position``, ``set_trading_stop``,
``set_leverage``, ``preview_order`` ...) is rejected inside the transport, and a
counter wrapper refuses a fifth call.  Nothing in this file can submit, cancel,
close or protect an order.

Credentials are read with ``getpass`` and kept in memory only: no argv, no
``os.environ`` export, no artifact field, no log line.  Only the redacted
tool results and their SHA-256 digests are written.

Usage::

    python3 scripts/cc_hyro_phase2_readonly_probe.py            # interactive
    python3 scripts/cc_hyro_phase2_readonly_probe.py --check    # offline check
"""

from __future__ import annotations

from datetime import datetime, timezone
import getpass
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Mapping

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import (  # noqa: E402
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.prop_trading.hyro_wallet_read_service import (  # noqa: E402
    parse_wallet_snapshot,
)
class _MemoryCredential:  # noqa: E402
    """In-process token holder.  The order runner that used to define this is
    excluded from this release, and this probe must not import it."""

    def __init__(self, value: str) -> None:
        self._value = value

    def resolve(self, _reference: str) -> str:
        return self._value

OUTPUT_DIR = Path("/home/joe4410joe/tmp/chatgpt_reviews")
CREDENTIAL_REFERENCE = "HYRO_MCP_TRADING_TOKEN"
MAX_TOOL_CALLS = 4
BASE_TOOLS = ("get_challenge", "get_stage_metrics", "get_wallet_balance")
OPTIONAL_FOURTH = ("list_positions", "list_open_orders")
ALLOWED_TOOLS = BASE_TOOLS + OPTIONAL_FOURTH
FORBIDDEN_TOOLS = frozenset({
    "place_order", "cancel_order", "cancel_all_orders", "close_position",
    "set_trading_stop", "set_protective_order", "set_leverage", "preview_order",
})


class ProbeError(RuntimeError):
    pass


class _BudgetedTransport:
    """Counts every tool call and refuses anything outside the allowlist."""

    def __init__(self, inner: HyroMcpHttpTransport) -> None:
        self._inner = inner
        self.calls: list[str] = []

    def initialize_and_list_tools(self):
        return self._inner.initialize_and_list_tools()

    def call(self, name: str, arguments: Mapping[str, Any]):
        if name not in BASE_TOOLS and name not in OPTIONAL_FOURTH:
            raise ProbeError("HYRO_PHASE2_TOOL_NOT_ALLOWED")
        if name in FORBIDDEN_TOOLS:
            raise ProbeError("HYRO_PHASE2_MUTATION_BLOCKED")
        if len(self.calls) >= MAX_TOOL_CALLS:
            raise ProbeError("HYRO_PHASE2_CALL_BUDGET_EXHAUSTED")
        if name in self.calls:
            raise ProbeError("HYRO_PHASE2_DUPLICATE_CALL")
        self.calls.append(name)
        return self._inner.call_tool_object(name, arguments)


def _digest(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _stage_id(challenge: Mapping[str, Any]) -> str | None:
    stage = challenge.get("currentStage")
    if isinstance(stage, Mapping):
        value = stage.get("publicId")
        if isinstance(value, str) and value.strip():
            return value.strip()
    value = challenge.get("stagePublicId")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _preflight() -> None:
    if FORBIDDEN_TOOLS.intersection(ALLOWED_TOOLS):
        raise ProbeError("HYRO_PHASE2_ALLOWLIST_INVALID")
    if len(BASE_TOOLS) + 1 > MAX_TOOL_CALLS:
        raise ProbeError("HYRO_PHASE2_BUDGET_INVALID")


def _collect() -> dict[str, Any]:
    token = getpass.getpass("HyroTrader MCP token (hidden, never logged): ")
    challenge_id = getpass.getpass("Challenge public id (hidden): ")
    token = token.strip()
    challenge_id = challenge_id.strip()
    if not token or not challenge_id:
        raise ProbeError("HYRO_PHASE2_INPUT_REQUIRED")

    transport = _BudgetedTransport(
        HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference=CREDENTIAL_REFERENCE,
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
            ),
            _MemoryCredential(token),
            allowed_tool_names=ALLOWED_TOOLS,
        )
    )
    token = ""  # the resolver holds it; nothing else needs the plaintext

    discovery = transport.initialize_and_list_tools()
    advertised = tuple(tool.name for tool in discovery.tools)
    report: dict[str, Any] = {
        "task": "TRADINGAI-WORK-CC01-AUTONOMOUS-INDEPENDENT-PRODUCTION-COMPLETION-1",
        "phase": "PHASE_2_HYRO_EXTERNAL_READ_ONLY",
        "endpoint": HYRO_OFFICIAL_MCP_ENDPOINT,
        "observedAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sessionCount": 1,
        "initializeCount": 1,
        "toolsListCount": 1,
        "negotiatedProtocolVersion": discovery.negotiated_protocol_version,
        "serverName": discovery.server_name,
        "serverVersion": discovery.server_version,
        "toolsAdvertised": list(advertised),
        "results": {},
        "unavailable": [],
        "errors": {},
        "credentialPersisted": False,
    }

    def record(name: str, arguments: Mapping[str, Any]) -> Mapping[str, Any] | None:
        try:
            payload, result_format = transport.call(name, arguments)
        except ProbeError:
            raise
        except Exception as exc:  # transport errors only carry HYRO_MCP_* codes
            report["errors"][name] = type(exc).__name__
            report["unavailable"].append(name)
            return None
        if not isinstance(payload, Mapping):
            report["errors"][name] = "HYRO_PHASE2_NON_OBJECT_RESULT"
            report["unavailable"].append(name)
            return None
        report["results"][name] = {
            "resultFormat": result_format,
            "payloadSha256": _digest(payload),
            "payload": dict(payload),
        }
        return payload

    challenge = record("get_challenge", {"challengePublicId": challenge_id})
    stage = _stage_id(challenge) if isinstance(challenge, Mapping) else None
    if stage is None:
        report["unavailable"].append("get_stage_metrics")
        report["errors"]["get_stage_metrics"] = "HYRO_STAGE_ID_UNCONFIRMED"
    else:
        record("get_stage_metrics", {"stagePublicId": stage, "period": "all"})

    wallet = record("get_wallet_balance", {"challengePublicId": challenge_id})
    if isinstance(wallet, Mapping):
        report["wallet"] = parse_wallet_snapshot(wallet).to_safe_dict()
    else:
        report["wallet"] = None

    fourth = next((name for name in OPTIONAL_FOURTH if name in advertised), None)
    if fourth is None:
        report["unavailable"].append("OPTIONAL_FOURTH")
        report["errors"]["OPTIONAL_FOURTH"] = "HYRO_NO_OPTIONAL_READ_TOOL"
    else:
        arguments: dict[str, Any] = {"challengePublicId": challenge_id}
        if fourth == "list_open_orders":
            arguments["limit"] = 50
        record(fourth, arguments)

    report["toolCallCount"] = len(transport.calls)
    report["toolCalls"] = list(transport.calls)
    report["budget"] = MAX_TOOL_CALLS
    if report["toolCallCount"] > MAX_TOOL_CALLS:
        raise ProbeError("HYRO_PHASE2_CALL_BUDGET_EXHAUSTED")
    return report


def main(argv: list[str]) -> int:
    _preflight()
    if "--check" in argv:
        print("PHASE2_PRECHECK_OK budget=4 allowlist=%s" % ",".join(ALLOWED_TOOLS))
        return 0
    try:
        report = _collect()
    except ProbeError as exc:
        print(f"PHASE2_ABORTED {exc}")
        return 2
    except Exception as exc:
        # Never echo the exception text: transport errors are redacted, but an
        # unexpected one could quote a request.  Report the type only.
        print(f"PHASE2_FAILED {type(exc).__name__}")
        return 1

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = OUTPUT_DIR / f"WORK_CC01_PHASE2_READONLY_PROBE_{stamp}.json"
    path.write_text(json.dumps(report, indent=2, sort_keys=True, default=str), encoding="utf-8")
    print(f"PHASE2_OK calls={report['toolCallCount']}/{MAX_TOOL_CALLS} artifact={path}")
    for name in report["toolCalls"]:
        print(f"  {name}: sha256={report['results'][name]['payloadSha256'][:16]}…")
    for name in report["unavailable"]:
        print(f"  {name}: UNAVAILABLE ({report['errors'].get(name)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
