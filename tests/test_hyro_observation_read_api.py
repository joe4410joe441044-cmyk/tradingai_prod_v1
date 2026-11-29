from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.api.hyro_observation_read import create_hyro_observation_read_router
from backend.prop_trading.hyro_observation_state_service import HyroObservationStateError

PATH = "/api/prop-accounts/hyro-trial/observation/read-model"


class Service:
    def __init__(self, result=None, error=None):
        self.result = result if result is not None else {"readKind": "SAVED_SNAPSHOT"}
        self.error = error
        self.calls = 0

    def latest(self):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def app_for(service, *, authenticated=True):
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
    app.include_router(create_hyro_observation_read_router(service))
    return app


def test_read_model_requires_authentication():
    service = Service()
    client = TestClient(app_for(service, authenticated=False))
    response = client.get(PATH)
    assert response.status_code == 401
    assert service.calls == 0


def test_read_model_returns_projection_with_no_store_headers():
    service = Service()
    client = TestClient(app_for(service))
    response = client.get(PATH)
    assert response.status_code == 200
    assert response.json() == {"ok": True, "readModel": service.result}
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["pragma"] == "no-cache"
    assert service.calls == 1


def test_read_model_maps_safe_error_codes():
    service = Service(error=HyroObservationStateError("HYRO_OBSERVATION_STATE_NOT_FOUND", 404))
    response = TestClient(app_for(service)).get(PATH)
    assert response.status_code == 404
    assert response.json() == {"ok": False, "error": {"code": "HYRO_OBSERVATION_STATE_NOT_FOUND"}}
    assert response.headers["cache-control"] == "private, no-store"


def test_query_parameters_cannot_inject_a_path():
    service = Service()
    response = TestClient(app_for(service)).get(
        PATH, params={"path": "../../etc/passwd", "file": "/etc/passwd"},
    )
    assert response.status_code == 200
    assert service.calls == 1
