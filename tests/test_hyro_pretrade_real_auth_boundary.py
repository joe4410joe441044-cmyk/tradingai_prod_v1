from datetime import datetime, timedelta, timezone
import json

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api.hyro_trial_read import create_hyro_trial_read_router
from backend.auth.api import create_operator_auth_router
from backend.auth.auth_config import OperatorAuthConfig
from backend.auth.csrf import CSRF_TOKEN_HEADER, OperatorCsrfProtection
from backend.auth.operator_auth import OperatorAuthenticator, hash_operator_credential
from backend.auth.operator_session import OperatorSessionManager
from backend.auth.session_middleware import OperatorSessionMiddleware
from backend.prop_trading.hyro_pretrade_state_service import HyroPretradeStateService


NOW = datetime(2026, 11, 21, 7, 0, tzinfo=timezone.utc)
CREDENTIAL = "isolated-hyro-operator"
REFRESH_PATH = "/api/prop-accounts/hyro-trial/refresh"


class SyntheticRefreshService:
    def __init__(self):
        self.calls = 0

    def refresh(self):
        self.calls += 1
        return {
            "status": "PARTIAL",
            "updatedAt": NOW.isoformat(),
            "orderAuthority": "BLOCKED",
        }


def state_payload():
    return {
        "state": "PARTIAL",
        "readStatus": "PARTIAL",
        "source": "SYNTHETIC_MCP_TRANSPORT",
        "observedAt": (NOW - timedelta(minutes=6)).isoformat(),
        "target": {
            "account": "target verified; identifier withheld",
            "accountVerified": True,
            "stage": "EVALUATION",
            "expiry": None,
            "expiryStatus": "UNCONFIRMED",
            "expirySource": "UNKNOWN",
        },
        "read": {
            "challenge": {"status": "ACTIVE"},
            "positions": [],
            "openOrders": [],
            "conditionalOrders": "UNKNOWN",
        },
        "readDiagnostics": {
            "failureStage": "instrument",
            "inventoryVerified": True,
            "itemsObtained": ["challenge", "stage", "metrics", "positions", "openOrders"],
            "failureCodes": {"instrument": "HYRO_INSTRUMENT_CONTRACT_UNCONFIRMED"},
        },
        "order": {
            "symbol": "BTCUSDT",
            "side": "BUY",
            "type": "MARKET",
            "leverage": "1x",
            "quantity": None,
            "estimatedNotional": None,
            "maximumSubmissions": 1,
        },
        "containment": {
            "lossMonitoringThreshold": "25 USDT (NOT GUARANTEED)",
            "monitoringDeadline": "30 seconds",
            "cancel": "MAX_ONCE",
            "close": "REDUCE_ONLY_MAX_ONCE",
            "fill": "UNKNOWN",
        },
        "orderAuthority": "BLOCKED",
        "blockers": [
            "HYRO_INSTRUMENT_CONTRACT_UNCONFIRMED",
            "HYRO_TRIAL_EXPIRY_UNCONFIRMED",
        ],
        "individualBlockers": {
            "instrument": "HYRO_INSTRUMENT_CONTRACT_UNCONFIRMED",
            "expiry": "HYRO_TRIAL_EXPIRY_UNCONFIRMED",
        },
        "toolCalls": "SYNTHETIC_READ_ONLY",
        "mutationCalls": 0,
        "orderCalls": 0,
    }


def build_app(tmp_path):
    state_path = tmp_path / "cc_hyro_pretrade_20261121_070000Z.json"
    state_path.write_text(json.dumps(state_payload()), encoding="utf-8")
    pretrade = HyroPretradeStateService(directory=tmp_path, clock=lambda: NOW)
    refresh = SyntheticRefreshService()

    config = OperatorAuthConfig(
        credential_hash=hash_operator_credential(CREDENTIAL),
        session_secret="r" * 32,
        session_ttl_seconds=3600,
        secure_cookie=False,
        auth_rate_limit=10,
        auth_rate_window_seconds=60,
    )
    manager = OperatorSessionManager(config.session_secret, config.session_ttl_seconds)
    authenticator = OperatorAuthenticator(config.credential_hash)
    app = FastAPI()
    app.add_middleware(OperatorSessionMiddleware, session_manager=manager, config=config)
    app.add_middleware(
        OperatorCsrfProtection,
        csrf_required_paths=frozenset({REFRESH_PATH, "/api/auth/logout"}),
    )
    app.include_router(create_operator_auth_router(authenticator, manager, config))
    app.include_router(
        create_hyro_trial_read_router(refresh, pretrade_service=pretrade),
    )
    return app, refresh


def test_real_operator_auth_projection_and_mutation_boundary(tmp_path):
    app, refresh = build_app(tmp_path)
    client = TestClient(app, base_url="http://testserver")

    denied = client.get("/api/prop-accounts/hyro-trial/pretrade")
    assert denied.status_code == 401

    login = client.post("/api/auth/login", json={"credential": CREDENTIAL})
    assert login.status_code == 200
    csrf = login.headers[CSRF_TOKEN_HEADER]

    projected = client.get("/api/prop-accounts/hyro-trial/pretrade")
    assert projected.status_code == 200
    body = projected.json()["pretrade"]
    assert body["readStatus"] == "PARTIAL"
    assert body["stale"] is True
    assert body["target"]["expiryStatus"] == "UNCONFIRMED"
    assert body["orderAuthority"] == "BLOCKED"
    assert body["read"]["conditionalOrders"] == "UNKNOWN"
    serialized = json.dumps(projected.json()).lower()
    assert "publicid" not in serialized
    assert "trialid" not in serialized
    assert "authorization" not in serialized
    assert "token" not in serialized

    missing_csrf = client.post(
        REFRESH_PATH,
        headers={"Origin": "http://testserver"},
    )
    assert missing_csrf.status_code == 403
    assert refresh.calls == 0

    wrong_origin = client.post(
        REFRESH_PATH,
        headers={
            "Origin": "https://outside.invalid",
            CSRF_TOKEN_HEADER: csrf,
        },
    )
    assert wrong_origin.status_code == 403
    assert wrong_origin.json()["error"]["code"] == "ORIGIN_REJECTED"
    assert refresh.calls == 0

    accepted = client.post(
        REFRESH_PATH,
        headers={"Origin": "http://testserver", CSRF_TOKEN_HEADER: csrf},
    )
    assert accepted.status_code == 200
    assert accepted.json()["challenge"]["orderAuthority"] == "BLOCKED"
    assert refresh.calls == 1
