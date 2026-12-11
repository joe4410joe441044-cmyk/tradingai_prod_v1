"""Authenticated account-registry HTTP boundary (FF02 consumer contract).

Exposes the canonical registry over ``/api/accounts/registry/*``:

* ``GET  /list``     — account listing (active + retired, no filtering).
* ``GET  /detail``   — single-account projection (unfiltered).
* ``POST /register`` — manual Free Trial / Paid Challenge registration.
* ``POST /verify``   — external-binding verification (fail-closed without provider).
* ``POST /refresh``  — account-scoped observation freshness (no external call).
* ``GET  /discover`` — discovery (provider capability unverified; fails closed).
* ``POST /lifecycle``— disable / enable / retire.
* ``GET  /universe`` — account-scoped universe (fail-closed).

Mutations require a valid operator session and CSRF double-submit.  Read routes
require a valid operator session.  Nothing here grants execution authority.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.accounts.account_management_service import (
    AccountManagementError,
    AccountManagementService,
)
from backend.accounts.registry_store import AccountRegistryStore, DurableAccountRegistry
from backend.auth.dependencies import require_csrf, require_operator_session

REGISTRY_DIR_ENV = "TRADINGAI_ACCOUNT_REGISTRY_DIR"
_DEFAULT_REGISTRY_DIR = Path("/var/lib/tradingai/account-registry")


def _no_store(response: JSONResponse) -> JSONResponse:
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie"
    return response


def _default_service() -> AccountManagementService:
    """Build the default service from an explicit, operator-configured path.

    When ``TRADINGAI_ACCOUNT_REGISTRY_DIR`` is unset the store targets a
    non-existent path and therefore fails closed on every mutation (the store
    refuses to create storage under a missing base directory).
    """
    raw = os.environ.get(REGISTRY_DIR_ENV)
    directory = Path(raw) if raw else _DEFAULT_REGISTRY_DIR
    registry = DurableAccountRegistry(AccountRegistryStore(directory))
    return AccountManagementService(registry)


def build_default_account_management_service() -> AccountManagementService:
    """Public alias used by sibling routers that must read, not mutate.

    Kept as a separate name so the account-registry router keeps its own
    service instance identity and existing tests can still patch
    ``_default_service``.
    """

    return _default_service()


def create_account_registry_router(
    service: AccountManagementService | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/accounts/registry", tags=["account-registry"])
    service = service or _default_service()

    def _error(error: AccountManagementError) -> JSONResponse:
        return _no_store(JSONResponse(
            status_code=error.status_code,
            content={"ok": False, "error": {"code": error.safe_code}},
        ))

    @router.get("/list")
    def list_accounts(
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            payload = service.list_accounts()
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content={"ok": True, **payload}))

    @router.get("/detail")
    def detail(
        account_id: str,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            result = service.detail(account_id)
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content=result))

    @router.post("/register")
    def register(
        request: Request,
        payload: dict[str, Any],
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        require_csrf(request)
        try:
            result = service.register(payload)
        except AccountManagementError as error:
            return _error(error)
        status = 201 if result.get("status") == "REGISTERED" else 200
        return _no_store(JSONResponse(status_code=status, content=result))

    @router.post("/verify")
    def verify(
        request: Request,
        payload: dict[str, Any],
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        require_csrf(request)
        account_id = payload.get("account_id")
        if not isinstance(account_id, str):
            return _no_store(JSONResponse(
                status_code=400,
                content={"ok": False, "error": {"code": "ACCOUNT_ID_REQUIRED"}},
            ))
        try:
            result = service.verify(account_id)
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content=result))

    @router.post("/refresh")
    def refresh(
        request: Request,
        payload: dict[str, Any],
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        require_csrf(request)
        account_id = payload.get("account_id")
        if not isinstance(account_id, str):
            return _no_store(JSONResponse(
                status_code=400,
                content={"ok": False, "error": {"code": "ACCOUNT_ID_REQUIRED"}},
            ))
        try:
            result = service.refresh(account_id)
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content=result))

    @router.get("/discover")
    def discover(
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        return _no_store(JSONResponse(status_code=501, content=service.discover()))

    @router.post("/lifecycle")
    def lifecycle(
        request: Request,
        payload: dict[str, Any],
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        require_csrf(request)
        account_id = payload.get("account_id")
        action = payload.get("action")
        if not isinstance(account_id, str) or not isinstance(action, str):
            return _no_store(JSONResponse(
                status_code=400,
                content={"ok": False, "error": {"code": "INVALID_DOCUMENT"}},
            ))
        try:
            result = service.lifecycle(account_id, action)
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content=result))

    @router.get("/universe")
    def universe(
        account_id: str,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            result = service.universe(account_id)
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content=result))

    @router.get("/context")
    def context(
        account_id: str,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        try:
            result = service.context(account_id)
        except AccountManagementError as error:
            return _error(error)
        return _no_store(JSONResponse(status_code=200, content=result))

    return router
