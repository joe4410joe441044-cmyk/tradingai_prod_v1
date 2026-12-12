"""Authenticated lifecycle API for Hyro external-simulation automation."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_csrf, require_operator_session
from backend.execution.hyro_mcp_trading_adapter import HyroTradingError
from backend.prop_trading.hyro_automation_service import (
    HyroAutomationService,
    get_hyro_automation_service,
)


def _same_origin(request: Request) -> bool:
    origin = request.headers.get("origin")
    host = request.headers.get("host")
    if not origin or not host:
        return False
    parsed = urlsplit(origin)
    return (
        parsed.scheme in {"http", "https"}
        and parsed.netloc == host
        and parsed.scheme == request.url.scheme
        and parsed.path == ""
        and not parsed.query
        and not parsed.fragment
        and parsed.username is None
    )


def create_hyro_automation_router(
    service: HyroAutomationService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/prop-accounts/hyro-automation", tags=["hyro-automation"])
    runtime = service or get_hyro_automation_service()

    @router.get("/status")
    def status(_identity: str = Depends(require_operator_session)) -> dict[str, Any]:
        return {
            "ok": True,
            "automation": runtime.status(),
            "manualEntry": runtime.manual_entry_readiness(),
        }

    @router.get("/manual-readiness")
    def manual_readiness(
        _identity: str = Depends(require_operator_session),
    ) -> dict[str, Any]:
        return {"ok": True, "manualEntry": runtime.manual_entry_readiness()}

    @router.post("/reconcile")
    def reconcile(
        request: Request,
        _identity: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ) -> JSONResponse:
        """Read-only reconciliation of ambiguous prior submissions.

        The default composition has no venue reader, so this fails closed
        instead of opening an authenticated provider connection.
        """

        if not _same_origin(request):
            return JSONResponse(
                status_code=403,
                content={"ok": False, "error": {"code": "ORIGIN_REJECTED"}},
            )
        result = runtime.reconcile()
        if result.get("ok") is not True:
            return JSONResponse(status_code=409, content=result)
        return JSONResponse(status_code=200, content=result)

    def mutate(request: Request, operation) -> JSONResponse:
        if not _same_origin(request):
            return JSONResponse(status_code=403, content={"ok": False, "error": {"code": "ORIGIN_REJECTED"}})
        try:
            result = operation()
        except HyroTradingError as error:
            return JSONResponse(status_code=409, content={"ok": False, "error": {"code": error.safe_code}})
        return JSONResponse(status_code=200, content={"ok": True, "automation": result})

    @router.post("/start")
    def start(
        request: Request,
        _identity: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ) -> JSONResponse:
        return mutate(request, runtime.start)

    @router.post("/stop")
    def stop(
        request: Request,
        _identity: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ) -> JSONResponse:
        return mutate(request, runtime.stop)

    @router.post("/runtime-lease/reconcile")
    async def reconcile_runtime_lease(
        request: Request,
        _identity: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ) -> JSONResponse:
        """Clear an ORPHANED runtime lease left by a dead process.

        This is the only supported recovery for a lease whose owner is gone, and
        it is deliberately explicit: the operator confirms the action and may pin
        the runtime id they reviewed.  An ACTIVE lease is never cleared here.
        """

        if not _same_origin(request):
            return JSONResponse(
                status_code=403,
                content={"ok": False, "error": {"code": "ORIGIN_REJECTED"}},
            )
        try:
            payload = await request.json()
        except Exception:
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": {"code": "HYRO_RUNTIME_LEASE_REQUEST_INVALID"},
                },
            )
        if not isinstance(payload, dict):
            return JSONResponse(
                status_code=400,
                content={
                    "ok": False,
                    "error": {"code": "HYRO_RUNTIME_LEASE_REQUEST_INVALID"},
                },
            )
        try:
            result = runtime.reconcile_runtime_lease(
                confirm=payload.get("confirm"),
                expected_runtime_id=payload.get("expectedRuntimeId"),
            )
        except HyroTradingError as error:
            return JSONResponse(
                status_code=409,
                content={"ok": False, "error": {"code": error.safe_code}},
            )
        if result.get("ok") is not True:
            return JSONResponse(status_code=409, content=result)
        return JSONResponse(status_code=200, content=result)

    return router
