#!/usr/bin/env python3
"""CC-DEV-008: value-free structure probe for get_wallet_balance.

The first wallet value-read completed but its response keys did not match the
candidate allowlist (unknownFieldCount=2, all financial fields UNAVAILABLE).
This probe records only field NAMES and JSON value-types (never values), so the
wallet parser allowlist can be corrected without exposing balances.

Usage: python3 scripts/cc_hyro_dev_008_wallet_structure.py /path/to/credential.env
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.execution.hyro_mcp_http_transport import (  # noqa: E402
    HYRO_OFFICIAL_MCP_ENDPOINT,
    HyroMcpHttpConfig,
    HyroMcpHttpTransport,
)
from backend.prop_trading.hyro_trial_read_service import (  # noqa: E402
    EnvironmentHyroCredentialResolver,
    HyroTrialReadConfig,
)

OUTPUT_DIRECTORY = REPO_ROOT / "tmp" / "chatgpt_reviews"
MAX_DEPTH = 4
MAX_ARRAY_ITEMS = 5


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def load_credential_file(path: Path) -> None:
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            os.environ[key] = value.strip()


def _value_type(value: object) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return "unknown"


def describe(value: object, depth: int) -> object:
    if depth > MAX_DEPTH:
        return {"depthExceeded": True}
    if isinstance(value, dict):
        out = {}
        for key, child in sorted(value.items()):
            name = key if isinstance(key, str) else f"<{_value_type(key)}>"
            out[name] = describe(child, depth + 1)
        return out
    if isinstance(value, list):
        sample = value[:MAX_ARRAY_ITEMS]
        described = [describe(item, depth + 1) for item in sample]
        return {
            "type": "array",
            "length": len(value),
            "items": described,
        }
    return {"type": _value_type(value)}


def main(argv) -> int:
    if len(argv) != 2:
        print("FAILED_SAFE_CODE=USAGE", file=sys.stderr)
        return 2
    credential_path = Path(argv[1])
    if not credential_path.is_file():
        print("FAILED_SAFE_CODE=CREDENTIAL_FILE_MISSING", file=sys.stderr)
        return 2
    load_credential_file(credential_path)

    config = HyroTrialReadConfig.from_environment()
    now = datetime.now(timezone.utc)
    trial_id = config.trial_public_id
    resolver = EnvironmentHyroCredentialResolver()

    evidence = {
        "version": "cc-hyro-dev-008-wallet-structure/v1",
        "generatedAtUtc": now.isoformat().replace("+00:00", "Z"),
        "targetFingerprint": (
            _fingerprint(trial_id) if isinstance(trial_id, str) and trial_id.strip() else None
        ),
        "structure": None,
        "safety": {"rawValuesStored": False, "productionImpact": "NONE"},
    }

    try:
        transport = HyroMcpHttpTransport(
            HyroMcpHttpConfig(
                credential_reference="HYRO_MCP_TRADING_OFF_TOKEN",
                endpoint=HYRO_OFFICIAL_MCP_ENDPOINT,
                allow_network=True,
                timeout_seconds=10.0,
            ),
            resolver,
            allowed_tool_names=("get_challenge", "get_wallet_balance"),
        )
        challenge, _ = transport.call_tool_object(
            "get_challenge", {"challengePublicId": trial_id},
        )
        wallet, _ = transport.call_tool_object(
            "get_wallet_balance", {"challengePublicId": trial_id},
        )
        evidence["structure"] = {
            "status": "COMPLETED",
            "challengeStatus": (
                str(challenge.get("status") or "").strip().upper() or "UNKNOWN"
            ),
            "shape": describe(wallet, 0),
        }
    except Exception as exc:
        evidence["structure"] = {
            "status": "FAILED",
            "safeCode": getattr(exc, "safe_code", None) or exc.__class__.__name__,
        }

    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_dev_008_wallet_structure_{stamp}"
    body = (json.dumps(evidence, sort_keys=True) + "\n").encode("utf-8")
    tmp = OUTPUT_DIRECTORY / f".{base}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as handle:
        handle.write(body)
        handle.flush()
        os.fsync(handle.fileno())
    path = OUTPUT_DIRECTORY / f"{base}.json"
    tmp.replace(path)
    sha = hashlib.sha256(path.read_bytes()).hexdigest()

    ok = isinstance(evidence["structure"], dict) and evidence["structure"].get("status") == "COMPLETED"
    print("STRUCTURE_PROBE_STATUS=" + (evidence["structure"].get("status") if isinstance(evidence["structure"], dict) else "FAILED"))
    print("TARGET_FINGERPRINT=" + str(evidence["targetFingerprint"]))
    print("OWNER_EVIDENCE_PATH=" + str(path))
    print("EVIDENCE_SHA256=" + sha)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
