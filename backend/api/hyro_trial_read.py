"""Authenticated operator API for a bounded Hyro Trading-OFF refresh."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_operator_session
from backend.prop_trading.hyro_pretrade_state_service import (
    HyroPretradeStateError,
    HyroPretradeStateService,
)
from backend.prop_trading.hyro_saved_snapshot_service import (
    HyroSavedSnapshotError,
    HyroSavedSnapshotService,
)
from backend.prop_trading.hyro_trial_read_service import (
    HyroTrialReadError,
    HyroTrialReadService,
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


def create_hyro_trial_read_router(
    service: HyroTrialReadService | None = None,
    snapshot_service: HyroSavedSnapshotService | None = None,
    pretrade_service: HyroPretradeStateService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/prop-accounts/hyro-trial", tags=["hyro-trial-read"])
    reader = service or HyroTrialReadService()
    snapshot_reader = snapshot_service or HyroSavedSnapshotService()
    pretrade_reader = pretrade_service or HyroPretradeStateService()

    @router.get("/saved-snapshot")
    def saved_snapshot(
        target: str | None = None,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            snapshot = snapshot_reader.latest(target) if target is not None else snapshot_reader.latest()
        except HyroSavedSnapshotError as error:
            response = JSONResponse(
                status_code=error.status_code,
                content={"ok": False, "error": {"code": error.safe_code}},
            )
        else:
            response = JSONResponse(status_code=200, content={"ok": True, "snapshot": snapshot})
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["Vary"] = "Cookie"
        return response

    @router.get("/pretrade")
    def pretrade(
        target: str | None = None,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            # An optional safe binding key narrows the projection to one Trial
            # without ever accepting a raw ID.  Unbound calls keep the legacy
            # newest-file behaviour for read-only historical evidence.
            state = (
                pretrade_reader.latest(target)
                if target is not None
                else pretrade_reader.latest()
            )
        except HyroPretradeStateError as error:
            return JSONResponse(
                status_code=error.status_code,
                content={"ok": False, "error": {"code": error.safe_code}},
            )
        response = JSONResponse(status_code=200, content={"ok": True, "pretrade": state})
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Pragma"] = "no-cache"
        response.headers["Vary"] = "Cookie"
        return response

    @router.post("/refresh")
    def refresh(
        request: Request,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        if not _same_origin(request):
            return JSONResponse(
                status_code=403,
                content={"ok": False, "error": {"code": "ORIGIN_REJECTED"}},
            )
        try:
            challenge = reader.refresh()
        except HyroTrialReadError as error:
            return JSONResponse(
                status_code=error.status_code,
                content={"ok": False, "error": {"code": error.safe_code}},
            )
        return JSONResponse(status_code=200, content={"ok": True, "challenge": challenge})

    return router
