"""Tests for the Development Command Task API (auth + CSRF + validation)."""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

from backend.auth.dependencies import (
    require_csrf,
    require_operator_session,
)
from backend.development_command import task_api
from backend.development_command import task_types as tt


def _make_request(headers, operator_session=None):
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "root_path": "",
        "scheme": "http",
        "server": ("test", 80),
        "client": ("test", 123),
        "headers": headers,
        "state": {},
    }
    if operator_session is not None:
        scope["operator_session"] = operator_session
    return Request(scope)


# ---------------------------------------------------------------------------
# Dependency unit tests
# ---------------------------------------------------------------------------

def test_require_operator_session_present():
    req = _make_request([], operator_session={"identity": "operator", "session_id": "s1"})
    assert require_operator_session(req) == "operator"


def test_require_operator_session_missing():
    req = _make_request([])
    with pytest.raises(HTTPException) as exc:
        require_operator_session(req)
    assert exc.value.status_code == 401


def test_require_csrf_valid():
    req = _make_request([
        (b"cookie", b"tradingai_csrf=abc123"),
        (b"x-tradingai-csrf", b"abc123"),
    ])
    assert require_csrf(req) is None


def test_require_csrf_mismatch():
    req = _make_request([
        (b"cookie", b"tradingai_csrf=abc123"),
        (b"x-tradingai-csrf", b"different"),
    ])
    with pytest.raises(HTTPException) as exc:
        require_csrf(req)
    assert exc.value.status_code == 403


def test_require_csrf_missing():
    req = _make_request([])
    with pytest.raises(HTTPException) as exc:
        require_csrf(req)
    assert exc.value.status_code == 403


# ---------------------------------------------------------------------------
# Endpoint tests (auth override)
# ---------------------------------------------------------------------------

class StubController:
    def __init__(self):
        self.tasks = [
            {
                "task_id": "t1",
                "workstream_id": "DC",
                "task_type": "GIT_STATUS_AUDIT",
                "status": "COMPLETED",
                "created_at": "now",
            }
        ]

    def list_tasks(self, status=None, limit=200, offset=0):
        return self.tasks

    def get_task(self, task_id):
        for t in self.tasks:
            if t["task_id"] == task_id:
                return t
        return None

    def submit(self, task_type, target=None, agent=None, model=None):
        return {
            "task_id": "new",
            "task_type": task_type,
            "target_worktree": tt.resolve_target(target),
            "status": "QUEUED",
        }

    def cancel(self, task_id):
        return {"task_id": task_id, "status": "CANCELLED"}


def _make_client(monkeypatch, with_auth=True):
    stub = StubController()
    monkeypatch.setattr(task_api, "get_task_controller", lambda: stub)
    app = FastAPI()
    app.include_router(task_api.router)
    if with_auth:
        app.dependency_overrides[require_operator_session] = lambda: "operator"
        app.dependency_overrides[require_csrf] = lambda: None
    return TestClient(app)


def test_get_tasks_public(monkeypatch):
    client = _make_client(monkeypatch, with_auth=False)
    r = client.get("/api/development-command/tasks")
    assert r.status_code == 200
    assert r.json()["tasks"][0]["task_id"] == "t1"


def test_get_task_detail_public(monkeypatch):
    client = _make_client(monkeypatch, with_auth=False)
    r = client.get("/api/development-command/tasks/t1")
    assert r.status_code == 200


def test_post_requires_operator(monkeypatch):
    client = _make_client(monkeypatch, with_auth=False)
    r = client.post("/api/development-command/tasks", json={"task_type": "GIT_STATUS_AUDIT"})
    assert r.status_code == 401


def test_post_with_auth_succeeds(monkeypatch):
    client = _make_client(monkeypatch, with_auth=True)
    r = client.post("/api/development-command/tasks", json={"task_type": "GIT_STATUS_AUDIT"})
    assert r.status_code == 200
    assert r.json()["task_id"] == "new"


def test_post_invalid_task_type(monkeypatch):
    client = _make_client(monkeypatch, with_auth=True)
    r = client.post("/api/development-command/tasks", json={"task_type": "arbitrary_command"})
    assert r.status_code == 400
    assert r.json()["detail"]["status"] == "INVALID_TASK_TYPE"


def test_cancel_requires_operator(monkeypatch):
    client = _make_client(monkeypatch, with_auth=False)
    r = client.post("/api/development-command/tasks/t1/cancel")
    assert r.status_code == 401


def test_cancel_with_auth(monkeypatch):
    client = _make_client(monkeypatch, with_auth=True)
    r = client.post("/api/development-command/tasks/t1/cancel")
    assert r.status_code == 200
    assert r.json()["status"] == "CANCELLED"
