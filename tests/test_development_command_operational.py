from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from backend.development_command import handoff_outbox, operator_approval, task_api, task_types
from backend.development_command.execution_adapter import MockExecutionAdapter
from backend.development_command.executor import TaskController
from backend.development_command.task_store import TaskStore

BASE = "/api/development-command"
AUTH = {"X-Test-Operator": "operator"}
CSRF = {**AUTH, "Cookie": "tradingai_csrf=token", "X-TradingAI-CSRF": "token"}
INSTRUCTION = "  変更点を確認してください。\n<script>テキストのまま</script>  "


@contextmanager
def app_client(tmp_path, monkeypatch):
    store = TaskStore(tmp_path / "tasks.sqlite3")
    outbox = handoff_outbox.HandoffOutbox(tmp_path / "handoff.sqlite3")
    approvals = operator_approval.OperatorApprovalStore(tmp_path / "approvals.sqlite3")
    controller = TaskController(store=store, adapter=MockExecutionAdapter(), outbox=outbox)
    monkeypatch.setattr(task_api, "get_task_controller", lambda: controller)
    monkeypatch.setattr(handoff_outbox, "get_outbox", lambda: outbox)
    monkeypatch.setattr(operator_approval, "get_operator_approval_store", lambda: approvals)
    app = FastAPI()

    @app.middleware("http")
    async def session(request: Request, call_next):
        if request.headers.get("X-Test-Operator") == "operator":
            request.scope["operator_session"] = {"identity": "operator", "session_id": "test"}
        return await call_next(request)

    app.include_router(task_api.router)
    try:
        with TestClient(app) as client:
            yield client, controller
    finally:
        store.close()
        outbox.close()
        approvals.close()


def task_input(**overrides):
    return {
        "task_type": "GIT_STATUS_AUDIT",
        "workstream_id": "DC",
        "instruction": INSTRUCTION,
        "execution_mode": task_types.MODE_DIRECT_READONLY,
        "submission_key": str(uuid4()),
        **overrides,
    }


def test_operator_queue_result_history_and_handoff(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch) as (client, controller):
        options = client.get(f"{BASE}/tasks?operator_view=true", headers=AUTH)
        assert options.json()["submission"]["workstream_ids"] == ["DC"]
        body = task_input()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: client.post(f"{BASE}/tasks", json=body, headers=CSRF), range(2)))
        assert [r.status_code for r in results] == [200, 200]
        first, duplicate = [response.json() for response in results]
        assert first["task_id"] == duplicate["task_id"]
        assert first["status"] == "QUEUED"
        assert first["instruction"] == INSTRUCTION
        legacy = controller.store.conn.execute("SELECT * FROM tasks WHERE task_id = ?", (first["task_id"],)).fetchone()
        assert "instruction" not in legacy.keys()  # The previous release still uses SELECT *.
        assert controller.store.conn.execute(
            "SELECT instruction FROM task_operator_instructions WHERE task_id = ?", (first["task_id"],),
        ).fetchone()["instruction"] == INSTRUCTION
        assert first["execution_mode"] == task_types.MODE_DIRECT_READONLY
        task_id = first["task_id"]
        conflict = client.post(f"{BASE}/tasks", json={**body, "instruction": "別の指示"}, headers=CSRF)
        assert conflict.status_code == 409
        assert len(client.get(f"{BASE}/tasks").json()["tasks"]) == 1
        assert "instruction" not in client.get(f"{BASE}/tasks/{task_id}").json()

        final = controller.run_one()
        assert final["status"] == "COMPLETED"
        assert controller.run_one() is None
        detail = client.get(f"{BASE}/tasks/{task_id}?operator_view=true", headers=AUTH)
        assert detail.headers["cache-control"] == "no-store"
        assert detail.json()["instruction"] == INSTRUCTION
        assert detail.json()["knowledge_outbox_status"] == "PENDING"
        assert detail.json()["stdout_summary"] == "mock output"
        public = client.get(f"{BASE}/tasks/{task_id}").json()
        assert "stdout_summary" not in public and "target_worktree" not in public
        assert client.get(f"{BASE}/tasks/{task_id}?operator_view=true").status_code == 401
        assert detail.json()["updated_at"] >= first["created_at"]
        params = {
            "operator_view": True, "workstream_id": "DC", "status": "COMPLETED",
            "created_from": first["created_at"][:10], "created_through": first["created_at"][:10],
        }
        listed = client.get(f"{BASE}/tasks", params=params, headers=AUTH).json()["tasks"]
        assert [task["task_id"] for task in listed] == [task_id]
        assert listed[0]["instruction_summary"] == INSTRUCTION
        assert "result" not in listed[0]
        assert client.get(f"{BASE}/tasks", params={**params, "workstream_id": "FF02"}, headers=AUTH).json()["tasks"] == []


def test_operational_submission_enforces_session_csrf_scope_and_fixed_mode(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch) as (client, controller):
        endpoint = f"{BASE}/tasks"
        assert client.get(endpoint, params={"operator_view": True}).status_code == 401
        assert client.post(endpoint, json=task_input()).status_code == 401
        assert client.post(endpoint, json=task_input(), headers=AUTH).status_code == 403
        for overrides, code in [
            ({"workstream_id": "FF02"}, 403),
            ({"target": "CANONICAL"}, 403),
            ({"execution_mode": "OPENCODE_AGENT"}, 422),
            ({"task_type": "READ_ONLY_SOURCE_AUDIT"}, 422),
            ({"model": "deepseek"}, 422),
            ({"instruction": "  "}, 422),
        ]:
            assert client.post(endpoint, json=task_input(**overrides), headers=CSRF).status_code == code
        assert controller.list_tasks() == []


def test_pending_approval_rejection_is_operator_and_csrf_protected(tmp_path, monkeypatch):
    with app_client(tmp_path, monkeypatch) as (client, _):
        base = f"{BASE}/operator-approval/audit-1"
        requested = client.post(base + "/request", headers=CSRF, json={})
        assert requested.json()["OPERATOR_APPROVAL_STATUS"] == "APPROVAL_REQUESTED"
        assert client.post(base + "/reject", headers=AUTH, json={}).status_code == 403
        rejected = client.post(base + "/reject", headers=CSRF, json={})
        assert rejected.json()["OPERATOR_APPROVAL_STATUS"] == "APPROVAL_REJECTED"
