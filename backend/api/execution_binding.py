"""Operator-only API for the explicit Hyro execution account binding.

This boundary answers one question: *which registered PROP account is the Hyro
route bound to right now*.  It is deliberately separate from account display
selection and from any readiness or authority projection:

* binding an account starts nothing and grants nothing;
* the caller supplies only an ``accountId`` -- the identity that gets stored is
  read back from the durable account registry, so a client cannot claim a
  different programme or phase than the registry holds;
* clearing the binding leaves the revision monotonic so a stale request cannot
  resurrect a previous account.
"""

from __future__ import annotations

import json
from typing import Any, Mapping

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.accounts.account_management_service import (
    AccountManagementError,
    AccountManagementService,
)
from backend.auth.dependencies import require_csrf, require_operator_session
from backend.prop_trading.execution_account_binding import (
    BINDING_PATH_ENV,
    BindingMutationStatus,
    BindingState,
    ExecutionAccountBindingError,
    ExecutionAccountBindingStore,
    registry_eligibility,
    resolve_store,
    unconfigured_snapshot,
)
from backend.prop_trading.hyro_runtime_coordination import (
    HyroRuntimeLeaseStore,
    RuntimeLeaseError,
    RuntimeLeaseSnapshot,
    RuntimeLeaseState,
    binding_mutation_block,
    coordination_lock,
    resolve_runtime_lease_path,
)

MAX_REQUEST_BYTES = 8 * 1024

EXECUTION_BINDING_STATE_ATTRIBUTE = "execution_account_binding_store"
EXECUTION_BINDING_ACCOUNT_SERVICE_ATTRIBUTE = "execution_binding_account_service"


def _runtime_block(store: ExecutionAccountBindingStore) -> str | None:
    """Gate a binding mutation on a proven-stopped runtime.

    The durable lease is authoritative across processes; the in-process
    automation service adds the case where a manager is bound but the lease
    write has not landed yet.  Both must say "stopped" for a mutation to pass.
    """

    lease_path = resolve_runtime_lease_path(store.path)
    lease: RuntimeLeaseSnapshot | None = None
    if lease_path is not None:
        try:
            lease = HyroRuntimeLeaseStore(lease_path).read()
        except Exception:
            lease = RuntimeLeaseSnapshot(
                RuntimeLeaseState.UNSAFE, detail="LEASE_READ_FAILED"
            )
    try:
        from backend.prop_trading.hyro_automation_service import (
            get_existing_hyro_automation_service,
        )
    except ImportError:
        # This release keeps the DC-PRES exclusion of the in-process execution
        # service.  Nothing in-process can be bound ahead of the lease write, so
        # the durable lease is the whole mutation gate.  A live or unreadable
        # lease still blocks; absence of the module is not treated as FLAT.
        service = None
    else:
        service = get_existing_hyro_automation_service()
    bound = bool(service is not None and service.runtime_bound)
    return binding_mutation_block(lease=lease, in_process_bound=bound)



def _safe_error(status: int, code: str) -> JSONResponse:
    response = JSONResponse(
        status_code=status,
        content={"ok": False, "error": {"code": code}},
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    return response


def _ok(payload: Mapping[str, Any]) -> JSONResponse:
    response = JSONResponse(status_code=200, content={"ok": True, **payload})
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["Pragma"] = "no-cache"
    return response


async def _read_json_body(request: Request) -> tuple[Mapping[str, Any] | None, str | None]:
    content_type = request.headers.get("content-type", "")
    if "application/json" not in content_type.lower():
        return None, "INVALID_CONTENT_TYPE"
    raw = await request.body()
    if len(raw) > MAX_REQUEST_BYTES:
        return None, "REQUEST_TOO_LARGE"
    try:
        parsed = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "INVALID_JSON"
    if not isinstance(parsed, Mapping):
        return None, "INVALID_JSON"
    return parsed, None


def _store_from(app, fallback: ExecutionAccountBindingStore | None):
    store = getattr(
        getattr(app, "state", None), EXECUTION_BINDING_STATE_ATTRIBUTE, None
    )
    if isinstance(store, ExecutionAccountBindingStore):
        return store
    return fallback


def _account_service_from(app, fallback: AccountManagementService | None):
    service = getattr(
        getattr(app, "state", None), EXECUTION_BINDING_ACCOUNT_SERVICE_ATTRIBUTE, None
    )
    if isinstance(service, AccountManagementService):
        return service
    return fallback


def create_execution_binding_router(
    *,
    store: ExecutionAccountBindingStore | None = None,
    account_service: AccountManagementService | None = None,
) -> APIRouter:
    router = APIRouter(
        prefix="/api/prop-accounts/execution-binding", tags=["execution-binding"]
    )
    default_store = store if store is not None else resolve_store()

    def _selected_store(request: Request):
        return _store_from(request.app, default_store)

    def _selected_accounts(request: Request):
        selected = _account_service_from(request.app, account_service)
        if selected is not None:
            return selected
        from backend.api.account_registry import build_default_account_management_service

        return build_default_account_management_service()

    def _state_payload(store, accounts) -> dict[str, Any]:
        if store is None:
            payload = unconfigured_snapshot().to_dict()
            payload["configuredPath"] = None
            payload["mutationAllowed"] = False
            payload["mutationBlock"] = "HYRO_EXECUTION_BINDING_UNCONFIGURED"
            return payload
        snapshot = store.read()
        payload = snapshot.to_dict()
        payload["configuredPath"] = str(store.path)
        block = _runtime_block(store)
        # Binding mutation is a whitelist: no live runtime, proven stopped.
        payload["mutationAllowed"] = block is None
        payload["mutationBlock"] = block
        if snapshot.bound:
            payload["eligibility"] = _eligibility(accounts, snapshot.binding)
        return payload

    def _eligibility(accounts, binding) -> dict[str, Any]:
        if accounts is None:
            return {"state": "UNKNOWN", "code": "ACCOUNT_REGISTRY_UNAVAILABLE"}
        try:
            projection = accounts.detail(binding.account_id)
        except AccountManagementError as error:
            return {"state": "BLOCKED", "code": error.safe_code}
        code = registry_eligibility(binding, projection)
        return {
            "state": "READY" if code is None else "BLOCKED",
            "code": code,
            # Verification is reported, never required, and never inferred.
            "verified": bool(projection.get("verified")),
            "lifecycleState": projection.get("lifecycleState"),
            "program": projection.get("program"),
            "phase": projection.get("phase"),
        }

    @router.get("")
    def read_binding(
        request: Request,
        _identity: str = Depends(require_operator_session),
    ) -> JSONResponse:
        store = _selected_store(request)
        accounts = None
        if store is not None:
            snapshot = store.read()
            if snapshot.bound:
                try:
                    accounts = _selected_accounts(request)
                except Exception:
                    accounts = None
        return _ok({"binding": _state_payload(store, accounts)})

    @router.post("")
    async def bind(
        request: Request,
        _identity: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ) -> JSONResponse:
        store = _selected_store(request)
        if store is None:
            return _safe_error(503, "HYRO_EXECUTION_BINDING_UNCONFIGURED")
        body, error = await _read_json_body(request)
        if error is not None:
            return _safe_error(400, error)
        account_id = body.get("accountId")
        expected_revision = body.get("expectedRevision")
        if not isinstance(account_id, str) or not account_id.strip():
            return _safe_error(400, "INVALID_ACCOUNT_ID")
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 0
        ):
            return _safe_error(400, "INVALID_EXPECTED_REVISION")

        try:
            accounts = _selected_accounts(request)
        except Exception:
            return _safe_error(503, "ACCOUNT_REGISTRY_UNAVAILABLE")
        try:
            projection = accounts.detail(account_id.strip())
        except AccountManagementError as error_value:
            return _safe_error(
                error_value.status_code, error_value.safe_code
            )

        # The registry is the source of truth for the identity fields.  The
        # request may only choose *which* account, never what it is.
        from backend.accounts.models import (
            AccountType,
            ExecutionMode,
            ExecutionVenue,
            PropPhase,
            PropProgram,
        )

        if projection.get("accountType") != AccountType.PROP.value:
            return _safe_error(409, "HYRO_EXECUTION_ACCOUNT_NOT_PROP")
        if projection.get("executionVenue") != ExecutionVenue.HYRO_MCP.value:
            return _safe_error(409, "HYRO_EXECUTION_VENUE_MISMATCH")
        if projection.get("executionMode") != ExecutionMode.EXTERNAL_SIMULATION.value:
            return _safe_error(409, "HYRO_EXECUTION_MODE_MISMATCH")
        if projection.get("lifecycleState") in {"DISABLED", "RETIRED"}:
            return _safe_error(409, "HYRO_EXECUTION_ACCOUNT_INACTIVE")
        program = projection.get("program")
        phase = projection.get("phase")
        if not program or not phase:
            return _safe_error(409, "HYRO_EXECUTION_ACCOUNT_IDENTITY_INCOMPLETE")

        # M7: the write is only legal while no runtime is live.  The check and
        # the write happen under one cross-process lock so a concurrent START
        # cannot capture the account between them.
        try:
            with coordination_lock(store.path.parent, timeout=store.lock_timeout):
                block = _runtime_block(store)
                if block is not None:
                    return _safe_error(409, block)
                status, snapshot = store.bind(
                    account_id=projection["accountId"],
                    account_type=AccountType(projection["accountType"]),
                    execution_mode=ExecutionMode(projection["executionMode"]),
                    execution_venue=ExecutionVenue(projection["executionVenue"]),
                    prop_program=PropProgram(program),
                    prop_phase=PropPhase(phase),
                    expected_revision=expected_revision,
                )
        except RuntimeLeaseError as error_value:
            return _safe_error(409, error_value.safe_code)
        except ExecutionAccountBindingError as error_value:
            return _safe_error(409, error_value.safe_code)

        if status is BindingMutationStatus.REVISION_MISMATCH:
            return JSONResponse(
                status_code=409,
                content={
                    "ok": False,
                    "error": {
                        "code": "HYRO_EXECUTION_BINDING_REVISION_CONFLICT",
                        "currentRevision": snapshot.binding_revision,
                    },
                },
            )
        payload = _state_payload(store, accounts)
        payload["mutation"] = status.value
        return _ok({"binding": payload})

    @router.post("/clear")
    async def clear(
        request: Request,
        _identity: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ) -> JSONResponse:
        store = _selected_store(request)
        if store is None:
            return _safe_error(503, "HYRO_EXECUTION_BINDING_UNCONFIGURED")
        body, error = await _read_json_body(request)
        if error is not None:
            return _safe_error(400, error)
        expected_revision = body.get("expectedRevision")
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 0
        ):
            return _safe_error(400, "INVALID_EXPECTED_REVISION")
        try:
            with coordination_lock(store.path.parent, timeout=store.lock_timeout):
                block = _runtime_block(store)
                if block is not None:
                    return _safe_error(409, block)
                status, snapshot = store.clear(expected_revision=expected_revision)
        except RuntimeLeaseError as error_value:
            return _safe_error(409, error_value.safe_code)
        except ExecutionAccountBindingError as error_value:
            return _safe_error(409, error_value.safe_code)
        if status is BindingMutationStatus.REVISION_MISMATCH:
            return JSONResponse(
                status_code=409,
                content={
                    "ok": False,
                    "error": {
                        "code": "HYRO_EXECUTION_BINDING_REVISION_CONFLICT",
                        "currentRevision": snapshot.binding_revision,
                    },
                },
            )
        payload = _state_payload(store, None)
        payload["mutation"] = status.value
        return _ok({"binding": payload})

    return router


__all__ = [
    "BINDING_PATH_ENV",
    "BindingState",
    "EXECUTION_BINDING_ACCOUNT_SERVICE_ATTRIBUTE",
    "EXECUTION_BINDING_STATE_ATTRIBUTE",
    "create_execution_binding_router",
]
