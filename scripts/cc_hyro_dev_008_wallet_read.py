#!/usr/bin/env python3
"""CC-DEV-008 PHASE C2: approved read-only wallet balance read.

Usage: python3 scripts/cc_hyro_dev_008_wallet_read.py /path/to/credential.env

Approved scope (CC-DEV-008 C2): get_challenge (binding verification) +
get_wallet_balance, challengePublicId only, no pagination, no retry.  This
script never prints or stores the token, trial public id, or stage id.  The
emitted evidence is anonymized (SHA-256 fingerprint of the target).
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

from backend.prop_trading.hyro_trial_read_service import (  # noqa: E402
    HyroTrialReadConfig,
    HyroTrialReadError,
)
from backend.prop_trading.hyro_wallet_read_service import (  # noqa: E402
    HyroWalletReadService,
)

OUTPUT_DIRECTORY = REPO_ROOT / "tmp" / "chatgpt_reviews"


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
    evidence = {
        "version": "cc-hyro-dev-008-wallet-evidence/v1",
        "generatedAtUtc": now.isoformat().replace("+00:00", "Z"),
        "targetFingerprint": (
            _fingerprint(trial_id) if isinstance(trial_id, str) and trial_id.strip() else None
        ),
        "approvedScope": "GET_WALLET_BALANCE_READ_ONLY",
        "wallet": None,
        "safety": {
            "orderCallCount": 0,
            "previewCallCount": 0,
            "mutationCallCount": 0,
            "cancelCallCount": 0,
            "closeCallCount": 0,
            "setTradingStopCallCount": 0,
            "getTradingSessionCallCount": 0,
            "productionImpact": "NONE",
            "rawPayloadStored": False,
        },
    }

    try:
        service = HyroWalletReadService(config=config)
        evidence["wallet"] = {"status": "COMPLETED", "projection": service.refresh()}
    except HyroTrialReadError as exc:
        evidence["wallet"] = {"status": "FAILED", "safeCode": exc.safe_code}
    except Exception as exc:
        evidence["wallet"] = {
            "status": "FAILED",
            "safeCode": getattr(exc, "safe_code", None) or exc.__class__.__name__,
        }

    OUTPUT_DIRECTORY.mkdir(parents=True, exist_ok=True)
    stamp = now.strftime("%Y%m%d_%H%M%SZ")
    base = f"cc_hyro_dev_008_wallet_evidence_{stamp}"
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

    wallet_ok = isinstance(evidence["wallet"], dict) and evidence["wallet"].get("status") == "COMPLETED"
    print("WALLET_READ_STATUS=" + (evidence["wallet"].get("status") if isinstance(evidence["wallet"], dict) else "FAILED"))
    print("TARGET_FINGERPRINT=" + str(evidence["targetFingerprint"]))
    print("OWNER_EVIDENCE_PATH=" + str(path))
    print("EVIDENCE_SHA256=" + sha)
    return 0 if wallet_ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
