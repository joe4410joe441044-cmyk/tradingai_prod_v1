#!/usr/bin/env python3
"""Record an official PROP contract verification (offline, no network).

Until a contract revision is VERIFIED the ``apply`` endpoint refuses it, so the
runtime can never start against a contract nobody confirmed.  This script is
the deliberate, out-of-band step that closes that loop *after* an operator has
read the official document:

    python3 scripts/cc_hyro_record_contract_verification.py \
        --request /path/to/verification-request.json

The request document is exact — no fields are inferred and no rules are
changed::

    {
      "storePath": "/abs/path/prop_configuration.json",
      "providerId": "HYROTRADER",
      "challengeId": "CORE",
      "phaseId": "PHASE_1",
      "accountId": "acc_...",
      "expectedRevision": 1,
      "contractRules": {"profitTarget": "10", ...},
      "evidence": {
        "sourceKind": "OFFICIAL_DOCUMENT",
        "sourceReference": "https://.../challenge-rules",
        "documentSha256": "<64 lowercase hex>",
        "observedAt": "2026-12-01T00:00:00Z",
        "verifiedBy": "<operator identity>",
        "confirmation": "RECORD_OFFICIAL_CONTRACT_VERIFICATION"
      }
    }

The output is a safe summary: no credential, no full rules payload, no
document body.  Recording a verification grants no execution authority by
itself; a runtime must still be armed by an operator.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backend.prop_trading.configuration import ContractVerificationEvidenceError
from backend.prop_trading.configuration_store import (
    PropConfigurationConflictError,
    PropConfigurationStore,
    PropConfigurationStoreError,
)

REQUIRED_KEYS = frozenset(
    {
        "storePath",
        "providerId",
        "challengeId",
        "phaseId",
        "accountId",
        "expectedRevision",
        "contractRules",
        "evidence",
    }
)


def _load_request(path: Path) -> dict:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError("request document is unreadable") from exc
    if not isinstance(payload, dict) or set(payload) != REQUIRED_KEYS:
        raise ValueError("request document must carry exactly the documented fields")
    return payload


def _run(request: dict) -> dict:
    store = PropConfigurationStore(Path(str(request["storePath"])))
    verified = store.record_official_contract_verification(
        provider_id=request["providerId"],
        challenge_id=request["challengeId"],
        phase_id=request["phaseId"],
        account_id=request["accountId"],
        expected_revision=request["expectedRevision"],
        contract_rules=request["contractRules"],
        evidence=request["evidence"],
    )
    return {
        "ok": True,
        "status": "RECORDED",
        "providerId": verified.provider_id,
        "challengeId": verified.challenge_id,
        "phaseId": verified.phase_id,
        "configurationRevision": verified.configuration_revision,
        "contractVerificationStatus": verified.contract_verification_status,
        "contractVerifiedAt": verified.contract_verified_at,
        "evidencePath": str(store.evidence_path),
        "grantsExecutionAuthority": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    arguments = parser.parse_args(argv)
    try:
        summary = _run(_load_request(arguments.request))
    except ContractVerificationEvidenceError as error:
        print(json.dumps({"ok": False, "code": error.safe_code}))
        return 2
    except PropConfigurationConflictError as error:
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "PROP_CONFIGURATION_REVISION_CONFLICT",
                    "currentRevision": error.current_revision,
                }
            )
        )
        return 3
    except PropConfigurationStoreError as error:
        print(json.dumps({"ok": False, "code": str(error) or "PROP_CONFIGURATION_UNAVAILABLE"}))
        return 4
    except (TypeError, ValueError):
        print(json.dumps({"ok": False, "code": "REQUEST_INVALID"}))
        return 5
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
