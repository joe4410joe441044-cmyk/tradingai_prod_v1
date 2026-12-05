import copy
import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from backend.prop_trading.hyro_observation_state_service import (
    HyroObservationStateError,
    HyroObservationStateService,
)

NOW = datetime(2026, 11, 28, 2, 0, 0, tzinfo=timezone.utc)
NAME = "cc_hyro_observation_snapshot_20261128_011346Z.json"


def base_snapshot():
    return {
        "schemaVersion": "hyro-observation-read-model/v1",
        "readKind": "SAVED_SNAPSHOT",
        "notLiveObservation": True,
        "observedAt": "2026-11-28T01:13:46.830056Z",
        "source": {
            "provider": "HYRO_OFFICIAL_MCP_READ_ONLY",
            "observationVersion": "cc-hyro-universe-observation/v0.1",
            "evidencePath": "tmp/chatgpt_reviews/should-not-leak.json",
            "evidenceSha256": "c3e194fbf518f16b91bc2cf9aba0aaee9132d19fb8062be71adb9625907e4778",
            "planSha256": "d06c0bf0eddc71b450c3cdbcb00d56655453c5fd3bc4321f767a79ecde821464",
        },
        "target": {
            "provider": "HYRO",
            "executionVenue": "HYRO_MCP",
            "accountScope": "CURRENT_TRIAL_ONLY",
            "challengeStatus": "active",
            "stagePresent": True,
            "stageType": "evaluation",
            "identityVerified": True,
            "opaqueKey": "2fd1a9aa347b5ee5",
        },
        "safeStatus": "OBSERVED_COMPLETE",
        "account": {
            "complete": True,
            "targetActive": True,
            "equity": "24999.834525573635",
            "currentLoss": "0.165474426365",
            "violationCount": 0,
            "positionCount": 0,
            "openOrderCount": 0,
            "completeness": {
                "positions": "COMPLETE",
                "openOrders": "COMPLETE",
                "conditionalOpenOrders": "UNCONFIRMED_NOT_CALLED",
                "flatClaim": "FLAT_CONFIRMED",
                "positionsPages": 1,
                "openOrdersPages": 1,
            },
        },
        "universe": {
            "accountEligibilityIsNotListing": True,
            "symbolOmittedAccepted": False,
            "btcPresentInProviderList": False,
            "btcPresentInRegisteredList": True,
            "scopeNote": "provider list is not automatically a complete account-eligible list",
            "providerScope": {
                "status": "UNKNOWN_UNIVERSE",
                "complete": False,
                "providerComplete": False,
                "pages": 0,
                "symbols": [],
                "notes": ["UNIVERSE_READ_FAILED", "PROVIDER_WIDE_LIST_NOT_CONFIRMED"],
                "instruments": [],
            },
            "registeredScope": {
                "status": "RESTRICTED_REGISTERED_UNIVERSE",
                "complete": True,
                "providerComplete": False,
                "pages": 1,
                "symbols": ["BTCUSDT"],
                "notes": ["RESTRICTED_TO_REGISTERED_ALLOWLIST"],
                "instruments": [
                    {
                        "symbol": "BTCUSDT",
                        "exchangeSymbol": "BTCUSDT",
                        "venue": "HYRO_MCP",
                        "contractType": "LinearPerpetual",
                        "category": None,
                        "contractMultiplier": None,
                        "qtyUnit": None,
                        "qtyStep": "0.001",
                        "minQty": "0.001",
                        "maxQty": "1500.000",
                        "maxLeverage": None,
                        "takerFee": None,
                        "tickSize": "0.10",
                        "minNotional": "5",
                        "observedAt": "2026-11-28T01:13:46.830056Z",
                        "source": "HYRO_MCP:get_instruments",
                    },
                ],
            },
        },
        "marketData": {
            "dataVenue": "UNKNOWN",
            "executionVenue": "HYRO_MCP",
            "liveEligibility": "UNKNOWN_BLOCKED",
            "officialReadOnlyMarketFeedConfirmed": False,
            "liveObservationProducerImplemented": False,
            "producerKindsImplemented": ["SYNTHETIC", "SAVED_REPLAY"],
            "snapshotTaken": False,
            "reason": "NO_CONFIRMED_LIVE_MARKET_FEED_FOR_HYRO_UNIVERSE",
        },
        "decisionOnly": {
            "status": "DATA_UNAVAILABLE",
            "reason": "NO_RANKABLE_MARKET",
            "selectionStatus": "NO_RANKABLE_MARKET",
            "orderSent": False,
            "signal": None,
            "sizing": None,
        },
        "ffContract": {
            "atObservation": "ABSENT_PROPOSAL_ONLY",
            "current": "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED",
            "orderAuthority": False,
            "contractVersion": "work-ff-02-provider-selection/v1",
            "referenceCommit": "2d593b1e9caf348488943ad3677bb12357c14ef0",
            "contractSha256": "85aef41986f0c054769c444c9ae0c5c326c9afed8ed80b7c9d277b5f5b1c432d",
        },
        "readiness": {
            "autopilotReady": False,
            "liveMarketFeedConnected": False,
            "liveEligibility": "UNKNOWN_BLOCKED",
            "microEdgeMM": "SYNTHETIC_ONLY_NOT_LIVE_READY",
            "reason": "NO_CONFIRMED_LIVE_MARKET_FEED_FOR_HYRO_UNIVERSE",
        },
        "safety": {
            "productionImpact": "NONE",
            "mutationCallCount": 0,
            "orderCallCount": 0,
            "previewCallCount": 0,
            "cancelCallCount": 0,
            "closeCallCount": 0,
            "leverageChangeCount": 0,
            "protectionCallCount": 0,
            "rawPayloadStored": False,
        },
        "blockers": ["FF_CONTRACT_ISOLATED_NOT_INTEGRATED", "NO_CONFIRMED_LIVE_MARKET_FEED"],
        "limits": {
            "maxToolCalls": 48,
            "maxListPages": 5,
            "maxInstrumentPages": 5,
            "timeoutSeconds": 5,
            "marketSnapshotSecondsCap": 60,
            "marketConnectionSeriesCap": 1,
        },
    }


def write_snapshot(directory: Path, payload, name=NAME):
    path = directory / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    os.chmod(path, 0o600)
    return path


def service(directory: Path):
    return HyroObservationStateService(directory=directory, clock=lambda: NOW)


def test_valid_snapshot_projects_allowlist_and_flags_stale(tmp_path):
    write_snapshot(tmp_path, base_snapshot())
    read_model = service(tmp_path).latest()

    assert read_model["readKind"] == "SAVED_SNAPSHOT"
    assert read_model["notLiveObservation"] is True
    assert read_model["freshness"] == "STALE"
    assert read_model["stale"] is True
    assert read_model["target"]["opaqueKey"] == "2fd1a9aa347b5ee5"
    assert read_model["target"]["binding"] == "BOUND"
    assert read_model["account"]["equity"] == "24999.834525573635"
    assert read_model["account"]["completeness"]["conditionalOpenOrders"] == "UNCONFIRMED_NOT_CALLED"
    assert read_model["universe"]["providerScope"]["status"] == "UNKNOWN_UNIVERSE"
    assert read_model["universe"]["registeredScope"]["symbols"] == ["BTCUSDT"]
    assert read_model["ffContract"]["current"] == "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED"
    assert read_model["ffContract"]["orderAuthority"] is False
    assert read_model["readiness"]["autopilotReady"] is False
    assert read_model["safety"]["mutationCallCount"] == 0
    # Internal evidence file path must not be served to the browser.
    assert "evidencePath" not in read_model["source"]
    assert "should-not-leak" not in json.dumps(read_model)
    assert read_model["savedAnalysis"] is None


def test_saved_analysis_is_projected_without_becoming_order_authority(tmp_path):
    payload = base_snapshot()
    payload["savedAnalysis"] = {
        "notLiveObservation": True,
        "orderAuthority": False,
        "analysisStrategyEvaluated": True,
        "strategyEvaluated": False,
        "analysisRankingStatus": "RANKED_CANDIDATES_AVAILABLE",
        "analysisTopSymbol": "BTCUSDT",
        "microEdgeAction": "NO_TRADE",
        "microEdgeDecision": "HOLD",
        "microEdgeReason": "LIQUIDITY_INSTABILITY",
        "executionStatus": "NO_EXECUTABLE_SYMBOL",
        "executionRootReasons": ["MM_ENTRY_LOCKED", "PROP_AUTHORITY_UNAVAILABLE"],
        "moneyManagementStatus": "NOT_SIZED",
    }
    write_snapshot(tmp_path, payload)
    read_model = service(tmp_path).latest()
    assert read_model["savedAnalysis"]["analysisStrategyEvaluated"] is True
    assert read_model["savedAnalysis"]["strategyEvaluated"] is False
    assert read_model["savedAnalysis"]["orderAuthority"] is False
    assert read_model["notLiveObservation"] is True


def test_saved_analysis_cannot_claim_execution_evaluation(tmp_path):
    payload = base_snapshot()
    payload["savedAnalysis"] = {
        "notLiveObservation": True,
        "orderAuthority": False,
        "analysisStrategyEvaluated": True,
        "strategyEvaluated": True,
        "executionRootReasons": [],
    }
    write_snapshot(tmp_path, payload)
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_INVALID"


def test_fresh_window(tmp_path):
    write_snapshot(tmp_path, base_snapshot())
    fresh = HyroObservationStateService(
        directory=tmp_path,
        clock=lambda: datetime(2026, 11, 28, 1, 15, 0, tzinfo=timezone.utc),
    ).latest()
    assert fresh["freshness"] == "FRESH"
    assert fresh["stale"] is False


def test_missing_state_is_not_found(tmp_path):
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_NOT_FOUND"
    assert error.value.status_code == 404


def test_invalid_json_is_rejected(tmp_path):
    (tmp_path / NAME).write_text("{not-json", encoding="utf-8")
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_INVALID"


def test_duplicate_json_keys_are_rejected(tmp_path):
    raw = json.dumps(base_snapshot())[:-1] + ', "safeStatus": "OBSERVED_BLOCKED"}'
    (tmp_path / NAME).write_text(raw, encoding="utf-8")
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_INVALID"


def test_forbidden_key_is_rejected(tmp_path):
    payload = base_snapshot()
    payload["safety"]["rawToken"] = "should-not-be-here"
    write_snapshot(tmp_path, payload)
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_INVALID"


def test_schema_version_mismatch_is_rejected(tmp_path):
    payload = base_snapshot()
    payload["schemaVersion"] = "other/v9"
    write_snapshot(tmp_path, payload)
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_SCHEMA_UNSUPPORTED"


def test_live_claim_is_rejected(tmp_path):
    payload = base_snapshot()
    payload["notLiveObservation"] = False
    write_snapshot(tmp_path, payload)
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_LIVE_CLAIM_REJECTED"


@pytest.mark.parametrize(
    "mutate, code",
    [
        (lambda p: p["ffContract"].__setitem__("orderAuthority", True),
         "HYRO_OBSERVATION_ORDER_AUTHORITY_REJECTED"),
        (lambda p: p["readiness"].__setitem__("autopilotReady", True),
         "HYRO_OBSERVATION_AUTOPILOT_CLAIM_REJECTED"),
        (lambda p: p["safety"].__setitem__("mutationCallCount", 1),
         "HYRO_OBSERVATION_MUTATION_CLAIM_REJECTED"),
    ],
)
def test_unsafe_claims_are_rejected(tmp_path, mutate, code):
    payload = base_snapshot()
    mutate(payload)
    write_snapshot(tmp_path, payload)
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == code


def test_mixed_targets_are_ambiguous(tmp_path):
    write_snapshot(tmp_path, base_snapshot(), name="cc_hyro_observation_snapshot_20261128_011346Z.json")
    other = copy.deepcopy(base_snapshot())
    other["target"]["opaqueKey"] = "deadbeefdeadbeef"
    write_snapshot(tmp_path, other, name="cc_hyro_observation_snapshot_20261128_011400Z.json")
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_TARGET_AMBIGUOUS"


def test_explicit_target_selects_matching_file(tmp_path):
    write_snapshot(tmp_path, base_snapshot())
    other = copy.deepcopy(base_snapshot())
    other["target"]["opaqueKey"] = "deadbeefdeadbeef"
    write_snapshot(tmp_path, other, name="cc_hyro_observation_snapshot_20261128_011400Z.json")
    read_model = service(tmp_path).latest(target_key="2fd1a9aa347b5ee5")
    assert read_model["target"]["opaqueKey"] == "2fd1a9aa347b5ee5"


def test_invalid_target_key_is_rejected(tmp_path):
    write_snapshot(tmp_path, base_snapshot())
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest(target_key="../etc/passwd")
    assert error.value.safe_code == "HYRO_OBSERVATION_TARGET_KEY_INVALID"


def test_target_not_found(tmp_path):
    write_snapshot(tmp_path, base_snapshot())
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest(target_key="aaaaaaaaaaaaaaaa")
    assert error.value.safe_code == "HYRO_OBSERVATION_TARGET_NOT_FOUND"


def test_symlink_is_ignored(tmp_path):
    target = tmp_path / "real.json"
    target.write_text(json.dumps(base_snapshot()), encoding="utf-8")
    (tmp_path / NAME).symlink_to(target)
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_NOT_FOUND"


def test_oversized_state_is_rejected(tmp_path):
    path = tmp_path / NAME
    path.write_text("{}" + " " * (70 * 1024), encoding="utf-8")
    with pytest.raises(HyroObservationStateError) as error:
        service(tmp_path).latest()
    assert error.value.safe_code == "HYRO_OBSERVATION_STATE_TOO_LARGE"
