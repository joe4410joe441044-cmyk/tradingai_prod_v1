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
        "source": "HYRO_OFFICIAL_MCP_READ_PREVIEW_ONLY",
        "observedAt": (NOW - timedelta(seconds=10)).isoformat(),
        "target": {
            "account": "対象Trial（ID非表示・完全一致確認済み）",
            "accountVerified": True,
            "stage": "EVALUATION",
            "expiry": "2026-11-19T00:00:00+00:00",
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
        "blockers": [],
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
        (payload(state="BLOCKED"), "HYRO_PRETRADE_STATE_NOT_READY"),
        (payload(order={"symbol": "XBTUSDT", "side": "BUY", "type": "MARKET", "leverage": "1x", "quantity": "1", "estimatedNotional": "50 USDT", "maximumSubmissions": 1}), "HYRO_PRETRADE_ORDER_OUT_OF_SCOPE"),
        (payload(target={**payload()["target"], "accountVerified": False}), "HYRO_PRETRADE_TARGET_UNVERIFIED"),
        (payload(containment={}), "HYRO_PRETRADE_CONTAINMENT_INCOMPLETE"),
    ],
)
def test_out_of_scope_or_incomplete_state_is_rejected(tmp_path, value, code):
    write_state(tmp_path, value)
    with pytest.raises(HyroPretradeStateError) as error:
        HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW).latest()
    assert error.value.safe_code == code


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
