from datetime import datetime, timezone
import json
import os
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.api.hyro_trial_read import create_hyro_trial_read_router
from backend.prop_trading.hyro_saved_snapshot_service import (
    ACCEPTANCE_SCHEMA_VERSION,
    HyroSavedSnapshotError,
    HyroSavedSnapshotService,
    _project,
)

NOW = datetime(2026, 11, 28, 8, 0, 0, tzinfo=timezone.utc)
SHA = "fc92370a6d3e2a9d0eff6a83670782a7777d615e217660ac49f82b2108fff513"
PATH = "/api/prop-accounts/hyro-trial/saved-snapshot"


def snapshot_payload(**overrides):
    payload = {
        "acceptanceVersion": ACCEPTANCE_SCHEMA_VERSION,
        "source": "HYRO_OFFICIAL_MCP_READ_ONLY",
        "safeStatus": "ACCEPTED_READ_ONLY",
        "generatedAtUtc": "2026-11-28T07:02:20.883765Z",
        "orderAuthority": False,
        "authenticatedExternalCallCount": 5,
        "account": {
            "complete": True,
            "equity": "24999.834525573635",
            "currentLoss": "0.165474426365",
            "violationCount": 0,
            "positionCount": 0,
            "openOrderCount": 0,
            "completeness": {
                "positions": "COMPLETE",
                "positionsPages": 1,
                "openOrders": "COMPLETE",
                "openOrdersPages": 1,
                "conditionalOpenOrders": "UNCONFIRMED_NOT_CALLED",
                "flatClaim": "FLAT_CONFIRMED",
            },
        },
        "target": {
            "provider": "HYROTRADER",
            "accountType": "PROP",
            "accountScope": "CURRENT_TRIAL_ONLY",
            "propProgram": "HYROTRADER",
            "propPhase": "CHALLENGE",
            "challengeStatus": "active",
            "stageType": "evaluation",
            "stagePresent": True,
            "executionMode": "EXTERNAL_SIMULATION",
            "executionVenue": "BYBIT_DEMO",
            "officialReadVenue": "HYRO_MCP",
            "identityVerified": True,
            "trialFingerprint": "0123456789abcdef",
        },
        "safety": {
            "bybitCredentialRead": False,
            "orderCallCount": 0,
            "previewCallCount": 0,
            "cancelCallCount": 0,
            "closeCallCount": 0,
            "leverageChangeCount": 0,
            "protectionCallCount": 0,
            "mutationCallCount": 0,
            "productionImpact": "NONE",
            "rawPayloadStored": False,
        },
        "executionRevalidation": {
            "provider": "HYROTRADER",
            "accountId": "acc_FIXTURE000000000000000000000000",
            "actionable": False,
            "orderAuthority": False,
            "selectedSymbol": None,
            "requiresExecutionTimeRevalidation": True,
            "reasons": [
                "SELECTION_NOT_ACTIONABLE",
                "MM_ENTRY_LOCKED",
                "PROP_AUTHORITY_UNAVAILABLE",
                "LIQUIDITY_NOT_EVALUATED",
            ],
        },
        "providerSelection": {
            "provider": "HYROTRADER",
            "status": "NO_EXECUTABLE_SYMBOL",
            "stage": "CHALLENGE",
            "selectedSymbol": None,
            "completeness": "UNKNOWN",
            "orderAuthority": False,
            "fallbackApplied": False,
            "reasonCodes": [
                "UNIVERSE_COMPLETENESS_UNKNOWN",
                "SELECTION_NOT_ACTIONABLE",
                "MM_ENTRY_LOCKED",
                "PROP_AUTHORITY_UNAVAILABLE",
                "LIQUIDITY_NOT_EVALUATED",
            ],
        },
        "universe": {
            "completeness": "UNKNOWN",
            "status": "UNKNOWN_UNIVERSE",
            "instrumentCount": 0,
            "accountVerified": False,
            "reasonCodes": ["ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE"],
        },
        "marketData": {
            "available": False,
            "compatibilityStatus": "UNKNOWN",
            "observationCount": 0,
            "dataVenue": "BYBIT_DEMO_PUBLIC",
            "reason": "BYBIT_DEMO_PUBLIC_MARKET_DATA_SOURCE_UNAVAILABLE",
        },
        "microEdge": {
            "status": "NO_EXECUTABLE_SYMBOL",
            "orderSent": False,
            "signal": None,
        },
        "prop": {
            "authority": "UNAVAILABLE",
            "reason": "PROP_RULE_AUTHORITY_UNAVAILABLE",
        },
    }
    payload.update(overrides)
    return payload


def projected(**overrides):
    return _project(snapshot_payload(**overrides), artifact_sha256=SHA, now=NOW)


def write_snapshot(directory: Path, payload, name="cc_hyro_read_only_acceptance_20261128_070223Z.json"):
    path = directory / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_valid_snapshot_projects_saved_snapshot_with_provenance():
    result = projected()
    assert result["schemaVersion"] == "hyro-saved-snapshot-projection/v1"
    assert result["dataSource"] == "SAVED_SNAPSHOT"
    assert result["notLiveObservation"] is True
    assert result["provider"] == "HYROTRADER"
    assert result["snapshotSha256"] == SHA
    assert result["observedAtUtc"] == "2026-11-28T07:02:20.883765+00:00"
    assert result["freshness"]["className"] == "HISTORICAL_SNAPSHOT"
    assert result["freshness"]["notLiveObservation"] is True
    assert result["accountContext"]["accountType"] == "PROP"
    assert result["accountContext"]["identityVerified"] is True
    assert result["stageMetrics"]["equity"]["value"] == "24999.834525573635"
    assert result["stageMetrics"]["equity"]["currency"] == "USDT"
    assert result["stageMetrics"]["currentLoss"]["value"] == "0.165474426365"


def test_unknown_and_unavailable_fields_are_not_backfilled_or_zeroed():
    result = projected()
    completeness = result["completeness"]
    assert completeness["conditionalOpenOrders"] == "UNKNOWN"
    assert completeness["universe"] == "UNKNOWN"
    assert completeness["accountInstrumentAuthority"] == "UNAVAILABLE"
    assert completeness["propRuleAuthority"] == "UNAVAILABLE"
    assert completeness["marketDataAuthority"] == "UNAVAILABLE"
    selection = result["marketSelection"]
    assert selection["status"] == "NO_EXECUTABLE_SYMBOL"
    assert selection["selectedSymbol"] is None
    assert selection["universeCompleteness"] == "UNKNOWN"
    assert selection["universeInstrumentCount"] == 0
    assert selection["universeCountIsVerifiedEmpty"] is False
    assert selection["accountInstrumentAuthority"] == "UNAVAILABLE"
    assert selection["propRuleAuthority"] == "UNAVAILABLE"
    assert selection["marketDataAvailable"] is False
    assert selection["liquidityStatus"] == "NOT_EVALUATED"
    assert selection["mmEntryLocked"] is True
    assert selection["orderAuthority"] is False
    assert result["unavailableFields"]
    assert "conditionalOpenOrders" in result["unavailableFields"]


def test_projection_never_leaks_raw_identifiers_or_credentials():
    result = projected()
    rendered = json.dumps(result)
    assert "acc_FIXTURE000000000000000000000000" not in rendered
    assert "0123456789abcdef" not in rendered
    assert "accountId" not in rendered
    for forbidden in ("token", "secret", "credential", "authorization"):
        assert forbidden not in rendered.lower().replace("currencyauthority", "")


def test_invalid_version_is_rejected():
    try:
        projected(acceptanceVersion="unexpected/v9")
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_VERSION_UNSUPPORTED"
    else:
        raise AssertionError("expected rejection")


def test_cross_provider_snapshot_is_rejected_without_fallback():
    payload = snapshot_payload()
    payload["target"] = {**payload["target"], "provider": "KUCOIN", "propProgram": "KUCOIN"}
    try:
        _project(payload, artifact_sha256=SHA, now=NOW)
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_PROVIDER_MISMATCH"
    else:
        raise AssertionError("expected rejection")


def test_unverified_target_and_execution_authority_are_rejected():
    try:
        projected(target={**snapshot_payload()["target"], "identityVerified": False})
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_TARGET_UNVERIFIED"
    else:
        raise AssertionError("expected rejection")

    for overrides in (
        {"executionRevalidation": {**snapshot_payload()["executionRevalidation"], "actionable": True}},
        {"providerSelection": {**snapshot_payload()["providerSelection"], "selectedSymbol": "BTCUSDT"}},
        {"safety": {**snapshot_payload()["safety"], "orderCallCount": 1}},
        {"microEdge": {**snapshot_payload()["microEdge"], "orderSent": True}},
    ):
        try:
            projected(**overrides)
        except HyroSavedSnapshotError as error:
            assert error.safe_code == "HYRO_SNAPSHOT_EXECUTION_AUTHORITY_REJECTED"
        else:
            raise AssertionError(f"expected rejection for {overrides}")


def test_missing_timestamp_and_metrics_are_rejected():
    try:
        projected(generatedAtUtc=None)
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_TIMESTAMP_INVALID"
    else:
        raise AssertionError("expected rejection")

    payload = snapshot_payload()
    payload["account"] = {**payload["account"], "equity": None}
    try:
        _project(payload, artifact_sha256=SHA, now=NOW)
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_METRICS_UNAVAILABLE"
    else:
        raise AssertionError("expected rejection")


def test_service_verifies_artifact_sha256(tmp_path):
    import hashlib
    path = write_snapshot(tmp_path, snapshot_payload())
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    service = HyroSavedSnapshotService(directory=tmp_path, clock=lambda: NOW)
    result = service.latest(expected_sha256=actual)
    assert result["dataSource"] == "SAVED_SNAPSHOT"
    assert result["snapshotSha256"] == actual
    try:
        service.latest(expected_sha256="0" * 64)
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_INTEGRITY_MISMATCH"
    else:
        raise AssertionError("expected integrity rejection")


def test_service_rejects_cross_account_target_and_symlinks(tmp_path):
    write_snapshot(tmp_path, snapshot_payload())
    service = HyroSavedSnapshotService(directory=tmp_path, clock=lambda: NOW)
    try:
        service.latest(target_key="aaaaaaaaaaaaaaaa")
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_TARGET_MISMATCH"
    else:
        raise AssertionError("expected target mismatch")

    link = tmp_path / "cc_hyro_read_only_acceptance_20261128_080000Z.json"
    os.symlink(tmp_path / "cc_hyro_read_only_acceptance_20261128_070223Z.json", link)
    result = service.latest(target_key="0123456789abcdef")
    assert result["snapshotSha256"]
    candidates = [path.name for path in service._candidate_paths()]
    assert link.name not in candidates


def test_service_rejects_duplicate_json_keys(tmp_path):
    path = tmp_path / "cc_hyro_read_only_acceptance_20261128_070223Z.json"
    path.write_text('{"acceptanceVersion": "x", "acceptanceVersion": "y"}', encoding="utf-8")
    service = HyroSavedSnapshotService(directory=tmp_path, clock=lambda: NOW)
    try:
        service.latest()
    except HyroSavedSnapshotError as error:
        assert error.safe_code == "HYRO_SNAPSHOT_INVALID"
    else:
        raise AssertionError("expected duplicate key rejection")


class SnapshotService:
    def __init__(self, result=None, error=None):
        self.result = result
        self.error = error
        self.calls = 0

    def latest(self, target=None):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result or projected()


def app_for(snapshot_service, *, authenticated=True):
    app = FastAPI()
    if authenticated:
        @app.middleware("http")
        async def inject_operator(request: Request, call_next):
            request.scope["operator_session"] = {
                "identity": "operator",
                "session_id": "fixture",
                "created_at": 1,
                "expires_at": 9999999999,
            }
            return await call_next(request)
    app.include_router(create_hyro_trial_read_router(snapshot_service=snapshot_service))
    return app


def test_saved_snapshot_endpoint_requires_operator_auth():
    service = SnapshotService()
    response = TestClient(app_for(service, authenticated=False)).get(PATH)
    assert response.status_code == 401
    assert service.calls == 0


def test_saved_snapshot_endpoint_returns_safe_projection_and_safe_error():
    service = SnapshotService()
    response = TestClient(app_for(service)).get(PATH)
    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["snapshot"]["dataSource"] == "SAVED_SNAPSHOT"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert response.headers["vary"] == "Cookie"
    assert service.calls == 1

    failed = SnapshotService(error=HyroSavedSnapshotError("HYRO_SNAPSHOT_NOT_FOUND", 404))
    response = TestClient(app_for(failed)).get(PATH)
    assert response.status_code == 404
    assert response.json() == {"ok": False, "error": {"code": "HYRO_SNAPSHOT_NOT_FOUND"}}
    assert response.headers["cache-control"] == "private, no-store"


def test_documented_cc_acceptance_artifact_integrity_if_present():
    import hashlib
    import pytest

    artifact = Path(
        "/home/joe4410joe/tradingai_prod_v1.worktrees/"
        "hyrotrader-automation-consolidated/tmp/chatgpt_reviews/"
        "cc_hyro_read_only_acceptance_20261128_070223Z.json"
    )
    if not artifact.is_file():
        pytest.skip("CC acceptance artifact not present in this environment")
    assert hashlib.sha256(artifact.read_bytes()).hexdigest() == SHA
    payload = json.loads(artifact.read_text(encoding="utf-8"))
    result = _project(payload, artifact_sha256=SHA, now=NOW)
    assert result["dataSource"] == "SAVED_SNAPSHOT"
    assert result["notLiveObservation"] is True
    assert result["marketSelection"]["status"] == "NO_EXECUTABLE_SYMBOL"
    assert result["marketSelection"]["selectedSymbol"] is None
    assert result["safety"]["executionAuthority"] == "NONE"
