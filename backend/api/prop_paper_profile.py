"""Authenticated HTTP boundary for the INTERNAL PROP PAPER PROFILE.

Every mutating route requires an operator session *and* the CSRF double-submit
token. Reads never mutate the runtime. No route creates a paper account, starts
the bot, contacts a provider, or places an order.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_csrf, require_operator_session
from backend.prop_trading.paper_profile import PaperProfileError, capabilities
from backend.prop_trading.paper_profile_store import (
    PaperProfileCorruptError,
    PaperProfileRevisionConflict,
    PaperProfileStoreError,
)

MANAGER_STATE_ATTRIBUTE = "prop_paper_profile_runtime"
MAX_REQUEST_BYTES = 64 * 1024


def _safe_error(status: int, code: str, message: str, *, fields=None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"ok": False, "code": code, "message": message, "fields": fields or {}},
    )


def _manager(request: Request):
    return getattr(getattr(request.app, "state", None), MANAGER_STATE_ATTRIBUTE, None)


def _unavailable():
    return _safe_error(
        503,
        "PROFILE_UNAVAILABLE",
        "The internal PAPER profile service is not available.",
    )


def _error_response(error: Exception) -> JSONResponse:
    if isinstance(error, PaperProfileRevisionConflict):
        return _safe_error(
            409,
            "PROFILE_REVISION_CONFLICT",
            "The profile revision is stale.",
            fields={"currentRevision": str(error.current_revision)},
        )
    if isinstance(error, PaperProfileError):
        transient = error.code in {
            "PAPER_ENGINE_UNAVAILABLE",
            "PAPER_ENGINE_BIND_REJECTED",
            "RUNTIME_NOT_BOUND",
            "PROFILE_NOT_ACTIVE",
            "SIMULATION_CAPITAL_MISMATCH",
            "LOSS_AUTHORITY_UNVERIFIED",
            "DEDUP_PERSISTENCE_UNVERIFIED",
            "RUNTIME_REVISION_CONFLICT",
        }
        return _safe_error(
            409 if transient else 422,
            error.code,
            error.message,
            fields=({error.field: error.message} if error.field else {}),
        )
    if isinstance(error, PaperProfileCorruptError):
        return _safe_error(503, "PROFILE_CORRUPT", "The persisted profile is unreadable.")
    if isinstance(error, PaperProfileStoreError):
        return _safe_error(503, "PROFILE_UNAVAILABLE", "The profile store is unavailable.")
    return _safe_error(500, "PROFILE_UNKNOWN_ERROR", "The request could not be completed.")


async def _json_body(request: Request):
    content_type = request.headers.get("content-type", "")
    if not content_type.lower().startswith("application/json"):
        return None, _safe_error(415, "PROFILE_INVALID", "Content-Type must be application/json.")
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared)
        except ValueError:
            return None, _safe_error(400, "PROFILE_INVALID", "Content-Length is invalid.")
        if length < 0 or length > MAX_REQUEST_BYTES:
            return None, _safe_error(413, "PROFILE_TOO_LARGE", "Request body is too large.")
    try:
        payload = await request.json()
    except Exception:
        return None, _safe_error(400, "PROFILE_INVALID", "Request body must be valid JSON.")
    if not isinstance(payload, dict):
        return None, _safe_error(400, "PROFILE_INVALID", "Request body must be a JSON object.")
    return payload, None


def _expected_revision(payload):
    value = payload.get("expectedRevision")
    if type(value) is not int or value < 0:
        return None
    return value


def create_prop_paper_profile_router() -> APIRouter:
    router = APIRouter(prefix="/api/prop/paper-profile", tags=["PROP PAPER profile"])

    @router.get("", dependencies=[Depends(require_operator_session)])
    def read(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        try:
            return manager.status()
        except PaperProfileCorruptError:
            return _safe_error(503, "PROFILE_CORRUPT", "The persisted profile is unreadable.")
        except PaperProfileStoreError:
            return _safe_error(503, "PROFILE_UNAVAILABLE", "The profile store is unavailable.")

    @router.get("/capabilities", dependencies=[Depends(require_operator_session)])
    def catalog():
        return {"ok": True, "capabilities": capabilities()}

    @router.put("/draft", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    async def save_draft(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        payload, failure = await _json_body(request)
        if failure is not None:
            return failure
        expected = _expected_revision(payload)
        if expected is None:
            return _safe_error(
                400,
                "PROFILE_INVALID",
                "expectedRevision must be a non-negative integer.",
                fields={"expectedRevision": "required"},
            )
        body = {key: value for key, value in payload.items() if key != "expectedRevision"}
        try:
            result = manager.save_draft(body, expected)
        except (PaperProfileError, PaperProfileStoreError, ValueError) as error:
            return _error_response(error)
        return {"ok": True, "saved": True, "status": result}

    @router.post("/validate", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    async def validate(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        payload, failure = await _json_body(request)
        if failure is not None:
            return failure
        expected = _expected_revision(payload)
        if expected is None:
            return _safe_error(400, "PROFILE_INVALID", "expectedRevision is required.")
        try:
            result = manager.validate(expected)
        except (PaperProfileError, PaperProfileStoreError, ValueError) as error:
            return _error_response(error)
        return {"ok": True, "validated": True, "status": result}

    @router.post("/confirm", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    async def confirm(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        payload, failure = await _json_body(request)
        if failure is not None:
            return failure
        expected = _expected_revision(payload)
        if expected is None:
            return _safe_error(400, "PROFILE_INVALID", "expectedRevision is required.")
        try:
            result = manager.confirm(expected)
        except (PaperProfileError, PaperProfileStoreError, ValueError) as error:
            return _error_response(error)
        return {"ok": True, "confirmed": True, "status": result}

    @router.post("/activate", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    async def activate(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        payload, failure = await _json_body(request)
        if failure is not None:
            return failure
        expected = _expected_revision(payload)
        if expected is None:
            return _safe_error(400, "PROFILE_INVALID", "expectedRevision is required.")
        try:
            result = manager.activate(expected)
        except (PaperProfileError, PaperProfileStoreError, ValueError) as error:
            return _error_response(error)
        runtime = result.get("runtime") or {}
        return {
            "ok": True,
            "activated": True,
            "runtimeApplicationStatus": runtime.get("runtimeApplicationStatus"),
            "status": result,
        }

    @router.post("/deactivate", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    async def deactivate(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        payload, failure = await _json_body(request)
        if failure is not None:
            return failure
        expected = _expected_revision(payload)
        if expected is None:
            return _safe_error(400, "PROFILE_INVALID", "expectedRevision is required.")
        try:
            result = manager.deactivate(expected)
        except (PaperProfileError, PaperProfileStoreError, ValueError) as error:
            return _error_response(error)
        return {"ok": True, "deactivated": True, "status": result}

    @router.post("/restart", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    async def restart(request: Request):
        manager = _manager(request)
        if manager is None:
            return _unavailable()
        payload, failure = await _json_body(request)
        if failure is not None:
            return failure
        expected = _expected_revision(payload)
        if expected is None:
            return _safe_error(400, "PROFILE_INVALID", "expectedRevision is required.")
        try:
            result = manager.restart(expected)
        except (PaperProfileError, PaperProfileStoreError, ValueError) as error:
            return _error_response(error)
        return {"ok": True, "restarted": True, "status": result}

    return router


def register_paper_profile_runtime(app, manager) -> None:
    state = getattr(app, "state", None)
    if state is not None:
        setattr(state, MANAGER_STATE_ATTRIBUTE, manager)
