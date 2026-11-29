"""Authenticated, read-only GET for the saved Hyro observation snapshot.

The endpoint serves a pre-computed, allow-listed read model from an anonymized
snapshot file.  It never calls Hyro/MCP, never mutates, and never changes BOT,
order, execution, or runtime state.  A caller cannot supply a path.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_operator_session
from backend.prop_trading.hyro_observation_state_service import (
    HyroObservationStateError,
    HyroObservationStateService,
)


def _no_store(response: JSONResponse) -> JSONResponse:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie"
    return response


def create_hyro_observation_read_router(
    service: HyroObservationStateService | None = None,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/prop-accounts/hyro-trial",
        tags=["hyro-observation-read"],
    )
    reader = service or HyroObservationStateService()

    @router.get("/observation/read-model")
    def read_model(
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            read_model = reader.latest()
        except HyroObservationStateError as error:
            return _no_store(JSONResponse(
                status_code=error.status_code,
                content={"ok": False, "error": {"code": error.safe_code}},
            ))
        return _no_store(JSONResponse(
            status_code=200,
            content={"ok": True, "readModel": read_model},
        ))

    return router
