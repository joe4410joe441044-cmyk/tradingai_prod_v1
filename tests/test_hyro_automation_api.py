from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.api.hyro_automation import create_hyro_automation_router


class Service:
    def __init__(self):
        self.value = {
            "runtimeState": "STOPPED",
            "newOrderAllowed": False,
            "browserOrderSubmissionAllowed": False,
        }

    def status(self):
        return dict(self.value)

    def start(self):
        self.value.update(runtimeState="RUNNING", newOrderAllowed=True)
        return self.status()

    def stop(self):
        self.value.update(runtimeState="STOPPED", newOrderAllowed=False)
        return self.status()


def app(service):
    subject = FastAPI()
    @subject.middleware("http")
    async def inject_operator(request: Request, call_next):
        request.scope["operator_session"] = {
            "identity": "operator",
            "session_id": "fixture",
            "created_at": 1,
            "expires_at": 9999999999,
        }
        return await call_next(request)
    subject.include_router(create_hyro_automation_router(service))
    return subject


def test_status_is_read_only_and_browser_has_no_order_submission_route():
    client = TestClient(app(Service()))
    response = client.get("/api/prop-accounts/hyro-automation/status")
    assert response.status_code == 200
    assert response.json()["automation"]["browserOrderSubmissionAllowed"] is False
    assert client.post("/api/prop-accounts/hyro-automation/order").status_code == 404


def test_mutations_require_same_origin_and_stop_revokes_new_order_authority():
    service = Service()
    client = TestClient(app(service), base_url="http://testserver")
    rejected = client.post(
        "/api/prop-accounts/hyro-automation/start",
        headers={"origin": "https://attacker.invalid"},
    )
    assert rejected.status_code == 403
    started = client.post(
        "/api/prop-accounts/hyro-automation/start",
        headers={"origin": "http://testserver"},
    )
    assert started.json()["automation"]["newOrderAllowed"] is True
    stopped = client.post(
        "/api/prop-accounts/hyro-automation/stop",
        headers={"origin": "http://testserver"},
    )
    assert stopped.json()["automation"]["newOrderAllowed"] is False
