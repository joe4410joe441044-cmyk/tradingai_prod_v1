#!/usr/bin/env python3
"""Generate an anonymized, read-only Hyro observation snapshot.

This reads the immutable observation evidence plus the CC->FF handoff hashes and
writes a strict, allow-listed snapshot as operational data.  It never rewrites
the source evidence, never embeds the snapshot in frontend source, and never
copies anything into Production storage.

Usage:
    python3 scripts/build_hyro_observation_snapshot.py \
        --evidence <observation.json> \
        --handoff <WORK_CC_TO_FF_HYRO_UNIVERSE_HANDOFF.md> \
        --out tmp/chatgpt_reviews/cc_hyro_observation_snapshot_YYYYMMDD_HHMMSSZ.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "hyro-observation-read-model/v1"
EVIDENCE_LOGICAL_PATH = "tmp/chatgpt_reviews/cc_hyro_universe_observation_20261128_011349Z.json"
PLAN_LOGICAL_PATH = (
    "tmp/chatgpt_reviews/"
    "cc_hyro_universe_observation_20261128_011349Z_PRODUCTION_READ_ONLY_DISPLAY_PLAN.md"
)

# FF-02 formal contract reference discovered after the observation ran.  These
# are documented facts from the CC->FF reconciliation FINAL report/handoff.
FF_REFERENCE = {
    "contractVersion": "work-ff-02-provider-selection/v1",
    "referenceCommit": "2d593b1e9caf348488943ad3677bb12357c14ef0",
    "contractSha256": "85aef41986f0c054769c444c9ae0c5c326c9afed8ed80b7c9d277b5f5b1c432d",
}

BLOCKERS = [
    "FF_CONTRACT_ISOLATED_NOT_INTEGRATED",
    "NO_CONFIRMED_LIVE_MARKET_FEED",
    "PROVIDER_UNIVERSE_UNKNOWN",
    "RESTRICTED_TO_REGISTERED_ALLOWLIST",
    "INSTRUMENT_CONTRACT_INCOMPLETE",
    "ACCOUNT_ELIGIBILITY_NOT_PROVEN",
    "CONDITIONAL_ORDERS_UNCONFIRMED",
    "NO_MARKET_DATA_COMPATIBILITY",
    "NO_AUTHORITATIVE_CAPITAL_ELIGIBILITY",
    "AUTOPILOT_NOT_READY",
]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _instrument(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "symbol": raw.get("symbol"),
        "exchangeSymbol": raw.get("exchangeSymbol"),
        "venue": raw.get("venue"),
        "contractType": raw.get("contractType"),
        "category": raw.get("category"),
        "contractMultiplier": raw.get("contractMultiplier"),
        "qtyUnit": raw.get("qtyUnit"),
        "qtyStep": raw.get("qtyStep"),
        "minQty": raw.get("minQty"),
        "maxQty": raw.get("maxQty"),
        "maxLeverage": raw.get("maxLeverage"),
        "takerFee": raw.get("takerFee"),
        "tickSize": raw.get("tickSize"),
        "minNotional": raw.get("minNotional"),
        "observedAt": raw.get("observedAt"),
        "source": raw.get("source"),
    }


def _scope(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": raw.get("status"),
        "complete": raw.get("complete"),
        "providerComplete": raw.get("providerComplete"),
        "pages": raw.get("pages"),
        "symbols": list(raw.get("symbols") or []),
        "notes": list(raw.get("notes") or []),
        "instruments": [_instrument(item) for item in (raw.get("instruments") or [])],
    }


def build_snapshot(observation: dict[str, Any], *, evidence_sha: str, plan_sha: str) -> dict[str, Any]:
    account = observation["account"]
    universe = observation["universe"]
    market = observation["marketData"]
    decision = observation["decisionOnly"]
    safety = observation["safety"]
    target = observation["target"]
    limits = observation["limits"]

    return {
        "schemaVersion": SCHEMA_VERSION,
        "readKind": "SAVED_SNAPSHOT",
        "notLiveObservation": True,
        "observedAt": observation["generatedAtUtc"],
        "source": {
            "provider": observation["source"],
            "observationVersion": observation["observationVersion"],
            "evidencePath": EVIDENCE_LOGICAL_PATH,
            "evidenceSha256": evidence_sha,
            "planPath": PLAN_LOGICAL_PATH,
            "planSha256": plan_sha,
        },
        "target": {
            "provider": target["provider"],
            "executionVenue": target["executionVenue"],
            "accountScope": target["accountScope"],
            "challengeStatus": target["challengeStatus"],
            "stagePresent": target["stagePresent"],
            "stageType": target["stageType"],
            "identityVerified": target["identityVerified"],
            "opaqueKey": target["trialFingerprint"],
        },
        "safeStatus": observation["safeStatus"],
        "account": {
            "complete": account["complete"],
            "targetActive": account["targetActive"],
            "equity": account["equity"],
            "currentLoss": account["currentLoss"],
            "violationCount": account["violationCount"],
            "positionCount": account["positionCount"],
            "openOrderCount": account["openOrderCount"],
            "completeness": {
                "positions": account["completeness"]["positions"],
                "openOrders": account["completeness"]["openOrders"],
                "conditionalOpenOrders": account["completeness"]["conditionalOpenOrders"],
                "flatClaim": account["completeness"]["flatClaim"],
                "positionsPages": account["completeness"]["positionsPages"],
                "openOrdersPages": account["completeness"]["openOrdersPages"],
            },
        },
        "universe": {
            "accountEligibilityIsNotListing": universe["accountEligibilityIsNotListing"],
            "symbolOmittedAccepted": universe["symbolOmittedAccepted"],
            "btcPresentInProviderList": universe["btcPresentInProviderList"],
            "btcPresentInRegisteredList": universe["btcPresentInRegisteredList"],
            "scopeNote": universe["scopeNote"],
            "providerScope": _scope(universe["providerScopeCall"]),
            "registeredScope": _scope(universe["registeredScopeCall"]),
        },
        "marketData": {
            "dataVenue": market["dataVenue"],
            "executionVenue": market["executionVenue"],
            "liveEligibility": market["liveEligibility"],
            "officialReadOnlyMarketFeedConfirmed": market["officialReadOnlyMarketFeedConfirmed"],
            "liveObservationProducerImplemented": market["liveObservationProducerImplemented"],
            "producerKindsImplemented": list(market["producerKindsImplemented"]),
            "snapshotTaken": market["snapshotTaken"],
            "reason": market["reason"],
        },
        "decisionOnly": {
            "status": decision["status"],
            "reason": decision["reason"],
            "selectionStatus": decision["selectionStatus"],
            "orderSent": decision["orderSent"],
            "signal": decision["signal"],
            "sizing": decision["sizing"],
        },
        "ffContract": {
            "atObservation": observation["ffContractStatus"],
            "current": "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED",
            "orderAuthority": False,
            "contractVersion": FF_REFERENCE["contractVersion"],
            "referenceCommit": FF_REFERENCE["referenceCommit"],
            "contractSha256": FF_REFERENCE["contractSha256"],
        },
        "readiness": {
            "autopilotReady": observation["autopilotReady"],
            "liveMarketFeedConnected": market["officialReadOnlyMarketFeedConfirmed"],
            "liveEligibility": market["liveEligibility"],
            "microEdgeMM": "SYNTHETIC_ONLY_NOT_LIVE_READY",
            "reason": market["reason"],
        },
        "safety": {
            "productionImpact": safety["productionImpact"],
            "mutationCallCount": safety["mutationCallCount"],
            "orderCallCount": safety["orderCallCount"],
            "previewCallCount": safety["previewCallCount"],
            "cancelCallCount": safety["cancelCallCount"],
            "closeCallCount": safety["closeCallCount"],
            "leverageChangeCount": safety["leverageChangeCount"],
            "protectionCallCount": safety["protectionCallCount"],
            "rawPayloadStored": safety["rawPayloadStored"],
        },
        "blockers": list(BLOCKERS),
        "limits": {
            "maxToolCalls": limits["maxToolCalls"],
            "maxListPages": limits["maxListPages"],
            "maxInstrumentPages": limits["maxInstrumentPages"],
            "timeoutSeconds": limits["timeoutSeconds"],
            "marketSnapshotSecondsCap": limits["marketSnapshotSecondsCap"],
            "marketConnectionSeriesCap": limits["marketConnectionSeriesCap"],
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--handoff", required=True, type=Path)
    parser.add_argument("--plan", type=Path, default=None)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    observation = json.loads(args.evidence.read_text(encoding="utf-8"))
    evidence_sha = sha256_file(args.evidence)
    plan_sha = sha256_file(args.plan) if args.plan else ""
    # The handoff is read to confirm provenance exists; its hash is recorded in
    # the release report, not embedded in the browser-facing read model.
    sha256_file(args.handoff)

    snapshot = build_snapshot(
        observation, evidence_sha=evidence_sha, plan_sha=plan_sha,
    )
    encoded = json.dumps(snapshot, ensure_ascii=False, indent=2, sort_keys=True) + "\n"

    args.out.parent.mkdir(parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if args.force else os.O_EXCL)
    descriptor = os.open(args.out, flags, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(encoded)

    moment = datetime.fromisoformat(snapshot["observedAt"].replace("Z", "+00:00"))
    print(f"WROTE={args.out}")
    print(f"SNAPSHOT_SHA256={hashlib.sha256(encoded.encode('utf-8')).hexdigest()}")
    print(f"OBSERVED_AT={moment.isoformat()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
