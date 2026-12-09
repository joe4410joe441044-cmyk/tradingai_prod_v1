from datetime import datetime, timedelta, timezone
import json
import os

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.api.hyro_trial_read import create_hyro_trial_read_router
from backend.prop_trading.hyro_pretrade_state_service import (
    HyroPretradeStateError,
    HyroPretradeStateService,
)


NOW = datetime(2026, 11, 18, 5, 0, tzinfo=timezone.utc)


def payload(**overrides):
    value = {
        "state": "READY",
        "readStatus": "SUCCESS",
        "source": "HYRO_OFFICIAL_MCP_READ_PREVIEW_ONLY",
        "observedAt": (NOW - timedelta(seconds=10)).isoformat(),
        "target": {
            "account": "対象Trial（ID非表示・完全一致確認済み）",
            "accountVerified": True,
            "stage": "EVALUATION",
            "expiry": "2026-11-19T00:00:00+00:00",
            "expiryStatus": "CONFIRMED",
            "expirySource": "OFFICIAL",
        },
        "read": {
            "challenge": {"status": "active", "stageType": "EVALUATION"},
            "stage": {"type": "EVALUATION"},
            "metrics": {"currentLoss": "0", "currentDrawdown": "0", "violationCount": 0},
            "positions": [],
            "openOrders": [],
            "instrument": {"symbol": "BTCUSDT", "qtyStep": "0.001", "minOrderQty": "0.001"},
            "preview": {"referencePrice": "50000", "estimatedNotional": "50"},
        },
        "order": {
            "symbol": "BTCUSDT", "side": "BUY", "type": "MARKET", "leverage": "1x",
            "quantity": "0.001", "estimatedNotional": "50 USDT", "maximumSubmissions": 1,
        },
        "containment": {
            "lossMonitoringThreshold": "25 USDT (NOT GUARANTEED)",
            "monitoringDeadline": "30 seconds",
            "cancel": "SAME_ORDER_LINK_ID_MAX_ONCE",
            "close": "ONE_WAY_EXPOSURE_REDUCE_ONLY_MAX_ONCE",
            "fill": "UNKNOWN",
        },
        "orderAuthority": "BLOCKED",
        "blockers": [],
        "individualBlockers": {},
        "toolCalls": "get_challenge,get_stage_metrics",
        "mutationCalls": 0,
        "orderCalls": 0,
    }
    value.update(overrides)
    return value


def write_state(directory, value, name="cc_hyro_pretrade_20261118_050000Z.json"):
    path = directory / name
    path.write_text(json.dumps(value), encoding="utf-8")
    return path


def test_latest_valid_projection_is_returned_without_identifiers(tmp_path):
    write_state(tmp_path, payload())
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["state"] == "READY"
    assert result["target"]["accountVerified"] is True
    assert result["target"]["account"] == "対象Trial（ID非表示・完全一致確認済み）"
    assert result["order"]["estimatedNotional"] == "50 USDT"
    assert result["mutationCalls"] == 0
    assert result["stale"] is False


def test_stale_latest_is_marked_but_projection_is_finite(tmp_path):
    write_state(tmp_path, payload(observedAt=(NOW - timedelta(minutes=6)).isoformat()))
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["stale"] is True
    assert result["ageSeconds"] >= 360


def test_latest_file_wins_and_symlinks_are_ignored(tmp_path):
    older = write_state(tmp_path, payload(mutationCalls=1), name="cc_hyro_pretrade_20261118_045000Z.json")
    newer = write_state(tmp_path, payload(), name="cc_hyro_pretrade_20261118_050000Z.json")
    os.utime(older, (1, 1))
    target = tmp_path / "outside.json"
    target.write_text(json.dumps(payload()), encoding="utf-8")
    (tmp_path / "cc_hyro_pretrade_20261118_060000Z.json").symlink_to(target)
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["state"] == "READY"
    assert newer.name == "cc_hyro_pretrade_20261118_050000Z.json"


@pytest.mark.parametrize(
    "value,code",
    [
        (payload(mutationCalls=1), "HYRO_PRETRADE_STATE_INVALID"),
        (payload(orderCalls=1), "HYRO_PRETRADE_STATE_INVALID"),
        (payload(state="UNKNOWN"), "HYRO_PRETRADE_STATE_NOT_READY"),
        (payload(order={"symbol": "XBTUSDT", "side": "BUY", "type": "MARKET", "leverage": "1x", "quantity": "1", "estimatedNotional": "50 USDT", "maximumSubmissions": 1}), "HYRO_PRETRADE_ORDER_OUT_OF_SCOPE"),
        (payload(orderAuthority="ENABLED"), "HYRO_PRETRADE_ORDER_OUT_OF_SCOPE"),
        (payload(containment={}), "HYRO_PRETRADE_CONTAINMENT_INCOMPLETE"),
    ],
)
def test_out_of_scope_or_incomplete_state_is_rejected(tmp_path, value, code):
    write_state(tmp_path, value)
    with pytest.raises(HyroPretradeStateError) as error:
        HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert error.value.safe_code == code


def test_partial_read_with_unknown_expiry_is_projectable(tmp_path):
    value = payload(
        state="PARTIAL",
        readStatus="PARTIAL",
        target={
            **payload()["target"],
            "accountVerified": False,
            "expiry": None,
            "expiryStatus": "UNCONFIRMED",
            "expirySource": "UNKNOWN",
        },
        blockers=["HYRO_TRIAL_EXPIRY_UNCONFIRMED", "HYRO_READ_METRICS_FAILED"],
        individualBlockers={"metrics": "HYRO_READ_METRICS_FAILED", "expiry": "HYRO_TRIAL_EXPIRY_UNCONFIRMED"},
    )
    write_state(tmp_path, value)
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["state"] == "PARTIAL"
    assert result["readStatus"] == "PARTIAL"
    assert result["target"]["expiry"] is None
    assert result["target"]["expiryStatus"] == "UNCONFIRMED"
    assert result["target"]["accountVerified"] is False
    assert result["orderAuthority"] == "BLOCKED"
    assert result["individualBlockers"]["expiry"] == "HYRO_TRIAL_EXPIRY_UNCONFIRMED"


def test_blocked_read_and_operator_expiry_are_distinguished(tmp_path):
    value = payload(
        state="BLOCKED",
        readStatus="FAILED",
        target={
            **payload()["target"],
            "expiryStatus": "OPERATOR_INPUT",
            "expirySource": "OPERATOR_INPUT",
        },
        blockers=["HYRO_TRIAL_EXPIRY_OPERATOR_INPUT_NOT_OFFICIAL"],
    )
    write_state(tmp_path, value)
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["state"] == "BLOCKED"
    assert result["readStatus"] == "FAILED"
    assert result["target"]["expiryStatus"] == "OPERATOR_INPUT"
    assert result["target"]["expirySource"] == "OPERATOR_INPUT"
    assert result["orderAuthority"] == "BLOCKED"


def test_expired_expiry_is_reported_without_enabling_orders(tmp_path):
    value = payload(
        state="BLOCKED",
        target={
            **payload()["target"],
            "expiry": (NOW - timedelta(hours=1)).isoformat(),
            "expiryStatus": "EXPIRED",
        },
    )
    write_state(tmp_path, value)
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["target"]["expiryStatus"] == "EXPIRED"
    assert result["orderAuthority"] == "BLOCKED"


def test_forbidden_identifier_key_is_rejected(tmp_path):
    write_state(tmp_path, payload(debug={"trialPublicId": "secret"}))
    with pytest.raises(HyroPretradeStateError) as error:
        HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert error.value.safe_code == "HYRO_PRETRADE_STATE_INVALID"


def test_non_owner_state_json_is_never_selected(tmp_path):
    (tmp_path / "cc_hyro_pretrade_browser_acceptance.json").write_text(
        json.dumps(payload()), encoding="utf-8",
    )
    with pytest.raises(HyroPretradeStateError) as error:
        HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert error.value.safe_code == "HYRO_PRETRADE_STATE_NOT_FOUND"


def test_target_key_filter_never_adopts_newest_unrelated_file(tmp_path):
    key_a, key_b = "a" * 32, "b" * 32
    matching = write_state(
        tmp_path,
        payload(target={**payload()["target"], "key": key_a, "binding": "BOUND"}),
        name="cc_hyro_pretrade_20261118_045000Z.json",
    )
    unrelated = write_state(
        tmp_path,
        payload(target={**payload()["target"], "key": key_b, "binding": "BOUND"}),
        name="cc_hyro_pretrade_20261118_050000Z.json",
    )
    os.utime(matching, (1, 1))
    os.utime(unrelated, (2, 2))
    service = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW)
    result = service.latest(key_a)
    assert result["target"]["key"] == key_a
    assert result["target"]["binding"] == "BOUND"
    with pytest.raises(HyroPretradeStateError) as error:
        service.latest("c" * 32)
    assert error.value.safe_code == "HYRO_PRETRADE_TARGET_NOT_FOUND"


def test_unbound_multiple_keyed_targets_are_ambiguous_not_newest(tmp_path):
    write_state(
        tmp_path,
        payload(target={**payload()["target"], "key": "a" * 32, "binding": "BOUND"}),
        name="cc_hyro_pretrade_20261118_045000Z.json",
    )
    write_state(
        tmp_path,
        payload(target={**payload()["target"], "key": "b" * 32, "binding": "BOUND"}),
        name="cc_hyro_pretrade_20261118_050000Z.json",
    )
    service = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW)
    with pytest.raises(HyroPretradeStateError) as error:
        service.latest()
    assert error.value.safe_code == "HYRO_PRETRADE_TARGET_AMBIGUOUS"


def test_unbound_prefers_keyed_projection_over_legacy_evidence(tmp_path):
    write_state(
        tmp_path,
        payload(target={**payload()["target"], "key": "a" * 32, "binding": "BOUND"}),
        name="cc_hyro_pretrade_20261118_045000Z.json",
    )
    # A newer legacy file without a key must not override a keyed target.
    write_state(
        tmp_path,
        payload(),
        name="cc_hyro_pretrade_20261118_050000Z.json",
    )
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["target"]["key"] == "a" * 32


def test_legacy_state_without_target_key_is_skipped_when_bound(tmp_path):
    write_state(tmp_path, payload())
    service = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW)
    assert service.latest()["target"]["binding"] == "UNBOUND"
    with pytest.raises(HyroPretradeStateError) as error:
        service.latest("a" * 32)
    assert error.value.safe_code == "HYRO_PRETRADE_TARGET_NOT_FOUND"


def test_invalid_target_key_is_rejected(tmp_path):
    write_state(tmp_path, payload())
    service = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW)
    with pytest.raises(HyroPretradeStateError) as error:
        service.latest("not-a-safe-key")
    assert error.value.safe_code == "HYRO_PRETRADE_TARGET_KEY_INVALID"


def test_pre_order_validity_is_projected_with_safe_fields(tmp_path):
    value = payload(
        preOrderValidity={
            "status": "BLOCKED",
            "targetMatches": True,
            "challengeActive": True,
            "stageConfirmed": True,
            "riskConfirmed": False,
            "instrumentConfirmed": True,
            "positionsComplete": True,
            "ordersComplete": False,
            "expiryStatus": "UNCONFIRMED",
            "hardReasons": [],
            "unknownReasons": ["HYRO_RISK_UNCONFIRMED"],
            "rawMessage": "must-not-survive",
        },
        order={**payload()["order"], "notionalBasis": "LOCAL_ESTIMATE"},
    )
    write_state(tmp_path, value)
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert result["preOrderValidity"]["status"] == "BLOCKED"
    assert result["preOrderValidity"]["positionsComplete"] is True
    assert result["preOrderValidity"]["ordersComplete"] is False
    assert result["preOrderValidity"]["unknownReasons"] == ["HYRO_RISK_UNCONFIRMED"]
    assert result["order"]["notionalBasis"] == "LOCAL_ESTIMATE"
    assert "must-not-survive" not in json.dumps(result)


def test_missing_and_unreadable_state_fail_closed(tmp_path):
    with pytest.raises(HyroPretradeStateError) as error:
        HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert error.value.safe_code == "HYRO_PRETRADE_STATE_NOT_FOUND"
    write_state(tmp_path, payload()).write_text("{not-json", encoding="utf-8")
    with pytest.raises(HyroPretradeStateError) as error:
        HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert error.value.safe_code == "HYRO_PRETRADE_STATE_INVALID"


class StubPretradeService:
    def __init__(self, result=None, error=None):
        self.result = result or payload()
        self.error = error
        self.calls = 0

    def latest(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def app_for(pretrade_service):
    app = FastAPI()

    @app.middleware("http")
    async def inject_operator(request: Request, call_next):
        request.scope["operator_session"] = {
            "identity": "operator",
            "session_id": "fixture",
            "created_at": 1,
            "expires_at": 9999999999,
        }
        return await call_next(request)

    app.include_router(create_hyro_trial_read_router(pretrade_service=pretrade_service))
    return app


def test_pretrade_api_returns_only_projection_and_safe_error():
    service = StubPretradeService()
    client = TestClient(app_for(service))
    response = client.get("/api/prop-accounts/hyro-trial/pretrade")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "pretrade": service.result}
    assert service.calls == 1

    failed = StubPretradeService(error=HyroPretradeStateError("HYRO_PRETRADE_STATE_NOT_FOUND", 404))
    response = TestClient(app_for(failed)).get("/api/prop-accounts/hyro-trial/pretrade")
    assert response.status_code == 404
    assert response.json() == {"ok": False, "error": {"code": "HYRO_PRETRADE_STATE_NOT_FOUND"}}


def test_projection_surfaces_only_safe_read_diagnostics(tmp_path):
    value = payload(
        state="PARTIAL",
        readStatus="PARTIAL",
        readDiagnostics={
            "failureStage": "positions",
            "failureCodes": {"positions": "HYRO_MCP_TOOL_REPORTED_ERROR", "raw": "secret"},
            "itemsObtained": ["challenge", "stage", "metrics", "raw-id"],
            "inventoryVerified": True,
            "errorClassifications": {
                "positions": {
                    "category": "AUTH_SCOPE",
                    "confidence": "LOW",
                    "evidence": ["MCP_TOOL_IS_ERROR", "MESSAGE_HINT"],
                    "rawMessage": "must-not-survive",
                    "jsonrpcCode": -32602,
                },
                "raw": {"category": "AUTH_SCOPE", "confidence": "LOW", "evidence": []},
            },
        },
    )
    write_state(tmp_path, value)
    result = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    diagnostics = result["readDiagnostics"]
    assert diagnostics == {
        "failureStage": "positions",
        "inventoryVerified": True,
        "itemsObtained": ["challenge", "stage", "metrics"],
        "failureCodes": {"positions": "HYRO_MCP_TOOL_REPORTED_ERROR"},
        "errorClassifications": {
            "positions": {
                "category": "AUTH_SCOPE",
                "confidence": "LOW",
                "evidence": ["MCP_TOOL_IS_ERROR", "MESSAGE_HINT"],
                "jsonrpcCode": -32602,
            },
        },
    }
    assert "must-not-survive" not in json.dumps(result)
    assert result["orderAuthority"] == "BLOCKED"
