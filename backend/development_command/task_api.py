"""Development Command Task API.

* GET  /api/development-command/tasks             (list, read-only)
* GET  /api/development-command/tasks/{task_id}   (detail, read-only)
* POST /api/development-command/tasks             (operator + CSRF)
* POST /api/development-command/tasks/{task_id}/cancel (operator + CSRF)

POST is authenticated-operator only and CSRF-protected. Requests may only
select an allowed task type and an allowlisted target; arbitrary commands,
paths, or models are rejected server-side.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from backend.auth.dependencies import require_csrf, require_operator_session
from backend.development_command import development_state as ds
from backend.development_command import task_types as tt
from backend.development_command.development_orchestrator import get_development_orchestrator
from backend.development_command.executor import get_task_controller

router = APIRouter(prefix="/api/development-command", tags=["development-command-tasks"])


class TaskCreateRequest(BaseModel):
    task_type: str = Field(..., description="Allowed task type")
    target: Optional[str] = Field(None, description="Allowlisted target key")
    agent: Optional[str] = Field(None)
    model: Optional[str] = Field(None)


@router.get("/tasks")
def list_tasks(status: Optional[str] = None, limit: int = 200, offset: int = 0):
    ctl = get_task_controller()
    return {"tasks": ctl.list_tasks(status=status, limit=limit, offset=offset)}


@router.get("/tasks/{task_id}")
def get_task(task_id: str):
    ctl = get_task_controller()
    task = ctl.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"status": "NOT_FOUND"})
    return task


@router.post("/tasks")
def create_task(
    payload: TaskCreateRequest,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    if not tt.is_allowed_task_type(payload.task_type):
        raise HTTPException(
            status_code=400,
            detail={
                "status": "INVALID_TASK_TYPE",
                "allowed": sorted(tt.ALLOWED_TASK_TYPES.keys()),
            },
        )
    ctl = get_task_controller()
    task = ctl.submit(
        payload.task_type,
        target=payload.target,
        agent=payload.agent,
        model=payload.model,
    )
    return task


@router.post("/tasks/{task_id}/cancel")
def cancel_task(
    task_id: str,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    ctl = get_task_controller()
    updated = ctl.cancel(task_id)
    if updated is None:
        raise HTTPException(
            status_code=404,
            detail={"status": "NOT_FOUND_OR_NOT_CANCELLABLE"},
        )
    return updated


@router.post("/bc-ingestion/run")
def bc_ingestion_run(
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    """Operator-gated ingestion of DELIVERED handoff events into the DC test store.

    Never writes to the Production Knowledge Store (G12 import stays NOT_EXECUTED).
    """
    from backend.development_command.bc_ingestion_adapter import ingest_from_outbox

    return ingest_from_outbox(get_outbox())


# ---------------------------------------------------------------------------
# DC-06: development-task orchestration (operator + CSRF)
# ---------------------------------------------------------------------------

class DevelopmentTaskCreateRequest(BaseModel):
    goal: str = Field(..., min_length=1)
    scope: List[str] = Field(..., min_length=1)
    acceptance_criteria: List[str] = Field(default_factory=list)
    target_worktree: str = Field(..., min_length=1)
    base_commit: Optional[str] = Field(None)
    execution_mode: str = Field(ds.DEV_MODE_MOCK_AGENT)
    workstream_id: str = Field("DC")
    denied_paths: List[str] = Field(default_factory=list)


class DevelopmentCommitRequest(BaseModel):
    operator_authorized: bool = Field(True)
    message: Optional[str] = Field(None)


@router.post("/development-tasks")
def create_development_task(
    payload: DevelopmentTaskCreateRequest,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    orch = get_development_orchestrator()
    return orch.create(
        goal=payload.goal,
        scope=payload.scope,
        acceptance_criteria=payload.acceptance_criteria,
        target_worktree=payload.target_worktree,
        base_commit=payload.base_commit,
        execution_mode=payload.execution_mode,
        workstream_id=payload.workstream_id,
        denied_paths=payload.denied_paths,
    )


@router.post("/development-tasks/{task_id}/advance")
def advance_development_task(
    task_id: str,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    """Advance a task through validate → plan → ready (or APPROVAL_REQUIRED)."""
    orch = get_development_orchestrator()
    validated = orch.validate(task_id)
    if not validated.get("ok") and validated.get("reason") != "STATE_CONFLICT":
        return validated
    planned = orch.plan(task_id)
    if not planned.get("ok"):
        return planned
    return orch.mark_ready(task_id)


@router.post("/development-tasks/{task_id}/run")
def run_development_task(
    task_id: str,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    orch = get_development_orchestrator()
    return orch.run(task_id)


@router.post("/development-tasks/{task_id}/commit")
def commit_development_task(
    task_id: str,
    payload: DevelopmentCommitRequest,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    orch = get_development_orchestrator()
    return orch.commit(task_id, operator_authorized=payload.operator_authorized, message=payload.message)


@router.post("/development-tasks/{task_id}/cancel")
def cancel_development_task(
    task_id: str,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    orch = get_development_orchestrator()
    updated = orch.cancel(task_id)
    if updated is None:
        raise HTTPException(status_code=404, detail={"status": "NOT_FOUND_OR_NOT_CANCELLABLE"})
    return updated


# ---------------------------------------------------------------------------
# DC-11: operator approval contract (operator + CSRF)
# ---------------------------------------------------------------------------

class OperatorApprovalRequest(BaseModel):
    task_type: str = Field("READ_ONLY_SOURCE_AUDIT")
    workstream_id: str = Field("DC")


class OperatorApprovalGrantRequest(BaseModel):
    approved_provider: str = Field("deepseek")
    approved_model: str = Field(...)
    task_type: str = Field("READ_ONLY_SOURCE_AUDIT")
    execution_scope: List[str] = Field(default_factory=list)
    budget_policy: Optional[Dict[str, Any]] = Field(None)
    expires_at: Optional[str] = Field(None)


class OperatorApprovalRejectRequest(BaseModel):
    reason: str = Field("")


@router.post("/operator-approval/{task_id}/request")
def operator_approval_request(
    task_id: str,
    payload: OperatorApprovalRequest,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    """Record APPROVAL_REQUESTED for a task (operator-authenticated only)."""
    from backend.development_command import operator_approval as oa

    store = oa.get_operator_approval_store()
    record = store.request(
        task_id,
        workstream_id=payload.workstream_id,
        task_type=payload.task_type,
        requested_by=_operator,
    )
    return oa.approval_status_dict(record)


@router.post("/operator-approval/{task_id}/grant")
def operator_approval_grant(
    task_id: str,
    payload: OperatorApprovalGrantRequest,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    """Grant task-scoped, one-time, bounded approval (operator-authenticated only)."""
    from backend.development_command import operator_approval as oa

    store = oa.get_operator_approval_store()
    try:
        record = store.grant(
            task_id,
            approved_by=_operator,
            approved_provider=payload.approved_provider,
            approved_model=payload.approved_model,
            task_type=payload.task_type,
            execution_scope=payload.execution_scope,
            budget_policy=payload.budget_policy,
            expires_at=payload.expires_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"status": str(exc)}) from exc
    return oa.approval_status_dict(record)


@router.post("/operator-approval/{task_id}/reject")
def operator_approval_reject(
    task_id: str,
    payload: OperatorApprovalRejectRequest,
    _operator: str = Depends(require_operator_session),
    _csrf: None = Depends(require_csrf),
):
    """Reject a pending approval (operator-authenticated only)."""
    from backend.development_command import operator_approval as oa

    store = oa.get_operator_approval_store()
    try:
        record = store.reject(task_id, rejected_by=_operator, reason=payload.reason)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"status": str(exc)}) from exc
    return oa.approval_status_dict(record)
