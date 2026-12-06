"""Authenticated lifecycle API for Hyro external-simulation automation."""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_operator_session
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
        return {"ok": True, "automation": runtime.status()}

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
    ) -> JSONResponse:
        return mutate(request, runtime.start)

    @router.post("/stop")
    def stop(
        request: Request,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        return mutate(request, runtime.stop)

    return router
