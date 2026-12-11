"""Authenticated HTTP boundary for PROP Challenge configuration (V5).

The boundary persists provider / challenge / phase / account scoped settings.
It never starts a runtime, connects to an exchange, mutates a real PROP account,
or places an order.
"""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_operator_session
from backend.prop_trading.configuration import (
    PROP_CONFIGURATION_STORE_SCHEMA_VERSION,
    ContractVerificationStatus,
    PropConfigurationError,
    RuntimeConnectionStatus,
    challenge_ids,
    default_configuration,
    normalize_account_id,
    phase_ids,
    provider_catalog,
    provider_ids,
    validate_profile,
)
from backend.prop_trading.configuration_store import (
    PropConfigurationConflictError,
    PropConfigurationCorruptError,
    PropConfigurationStore,
    PropConfigurationStoreError,
)

PROP_CONFIGURATION_STATE_ATTRIBUTE = "prop_configuration_store"
MAX_REQUEST_BYTES = 64 * 1024


def _safe_error(status: int, code: str, message: str, *, fields=None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "fields": fields or {}},
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _store_from(app, fallback: PropConfigurationStore) -> PropConfigurationStore:
    store = getattr(getattr(app, "state", None), PROP_CONFIGURATION_STATE_ATTRIBUTE, None)
    return store if isinstance(store, PropConfigurationStore) else fallback


def create_prop_configuration_router(
    store: PropConfigurationStore | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/prop-configuration", tags=["prop-configuration"])
    fallback_store = store or PropConfigurationStore()

    def store_for(request: Request) -> PropConfigurationStore:
        return _store_from(request.app, store if store is not None else fallback_store)

    @router.get("/providers")
    def get_providers(
        request: Request,
        _identity: str = Depends(require_operator_session),
    ):
        return {
            "ok": True,
            "catalog": provider_catalog(),
            "providers": list(provider_ids()),
            "runtimeConnection": RuntimeConnectionStatus.NOT_CONNECTED.value,
            "contractVerificationDefault": (
                ContractVerificationStatus.UNVERIFIED.value
            ),
        }

    @router.get("/challenges")
    def get_challenges(
        request: Request,
        providerId: str,
        _identity: str = Depends(require_operator_session),
    ):
        try:
            return {
                "ok": True,
                "providerId": providerId,
                "challenges": list(challenge_ids(providerId)),
            }
        except PropConfigurationError as error:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": error.to_dict()},
            )

    @router.get("/phases")
    def get_phases(
        request: Request,
        providerId: str,
        challengeId: str,
        _identity: str = Depends(require_operator_session),
    ):
        try:
            return {
                "ok": True,
                "providerId": providerId,
                "challengeId": challengeId,
                "phases": list(phase_ids(providerId, challengeId)),
            }
        except PropConfigurationError as error:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": error.to_dict()},
            )

    @router.get("/configuration")
    def get_configuration(
        request: Request,
        providerId: str,
        challengeId: str,
        phaseId: str,
        accountId: str = "UNLINKED",
        _identity: str = Depends(require_operator_session),
    ):
        try:
            validate_profile(providerId, challengeId, phaseId)
            normalized_account = normalize_account_id(accountId)
        except PropConfigurationError as error:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": error.to_dict()},
            )
        try:
            configuration = store_for(request).get(
                providerId, challengeId, phaseId, normalized_account
            )
        except PropConfigurationCorruptError:
            return _safe_error(
                503,
                "PROP_CONFIGURATION_CORRUPT",
                "Persisted PROP configuration is unreadable.",
            )
        except PropConfigurationStoreError:
            return _safe_error(
                503,
                "PROP_CONFIGURATION_UNAVAILABLE",
                "PROP configuration storage is unavailable.",
            )
        if configuration is None:
            configuration = default_configuration(
                providerId,
                challengeId,
                phaseId,
                normalized_account,
                now=_now(),
            )
        return {"ok": True, "configuration": configuration.to_dict()}

    @router.get("/status")
    def get_status(
        request: Request,
        _identity: str = Depends(require_operator_session),
    ):
        try:
            snapshot = store_for(request).load()
        except PropConfigurationCorruptError:
            return _safe_error(
                503,
                "PROP_CONFIGURATION_CORRUPT",
                "Persisted PROP configuration is unreadable.",
            )
        except PropConfigurationStoreError:
            return _safe_error(
                503,
                "PROP_CONFIGURATION_UNAVAILABLE",
                "PROP configuration storage is unavailable.",
            )
        return {
            "ok": True,
            "storeSchemaVersion": PROP_CONFIGURATION_STORE_SCHEMA_VERSION,
            "configurationCount": snapshot.count,
            "accounts": list(snapshot.accounts()),
            "providers": list(provider_ids()),
            "runtimeConnection": RuntimeConnectionStatus.NOT_CONNECTED.value,
            "contractVerificationDefault": (
                ContractVerificationStatus.UNVERIFIED.value
            ),
        }

    @router.put("/configuration")
    async def update_configuration(
        request: Request,
        _operator: str = Depends(require_operator_session),
    ):
        content_type = request.headers.get("content-type", "")
        if not content_type.lower().startswith("application/json"):
            return _safe_error(
                415,
                "PROP_CONFIGURATION_INVALID",
                "Content-Type must be application/json.",
            )
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                declared = int(content_length)
            except ValueError:
                return _safe_error(
                    400,
                    "PROP_CONFIGURATION_INVALID",
                    "Content-Length is invalid.",
                )
            if declared < 0 or declared > MAX_REQUEST_BYTES:
                return _safe_error(
                    413,
                    "PROP_CONFIGURATION_TOO_LARGE",
                    "Request body exceeds the allowed size.",
                )
        try:
            payload = await request.json()
        except Exception:
            return _safe_error(
                400,
                "PROP_CONFIGURATION_INVALID",
                "Request body must contain valid JSON.",
            )
        if not isinstance(payload, dict):
            return _safe_error(
                400,
                "PROP_CONFIGURATION_INVALID",
                "Request body must be a JSON object.",
            )
        required = (
            "providerId",
            "challengeId",
            "phaseId",
            "expectedRevision",
            "contractRules",
            "userPreferences",
        )
        missing = [name for name in required if name not in payload]
        if missing:
            return _safe_error(
                400,
                "PROP_CONFIGURATION_INVALID",
                "Request is missing required fields.",
                fields={name: "required" for name in missing},
            )
        if "accountId" in payload:
            try:
                normalize_account_id(payload["accountId"])
            except PropConfigurationError as error:
                return JSONResponse(
                    status_code=400,
                    content={"ok": False, "error": error.to_dict()},
                )
        try:
            saved = store_for(request).save(
                provider_id=payload["providerId"],
                challenge_id=payload["challengeId"],
                phase_id=payload["phaseId"],
                account_id=payload.get("accountId", "UNLINKED"),
                expected_revision=payload["expectedRevision"],
                contract_rules=payload["contractRules"],
                user_preferences=payload["userPreferences"],
            )
        except PropConfigurationConflictError as error:
            return _safe_error(
                409,
                "PROP_CONFIGURATION_REVISION_CONFLICT",
                "The configuration revision is stale.",
                fields={"currentRevision": str(error.current_revision)},
            )
        except PropConfigurationError as error:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": error.to_dict()},
            )
        except PropConfigurationCorruptError:
            return _safe_error(
                503,
                "PROP_CONFIGURATION_CORRUPT",
                "Persisted PROP configuration is unreadable.",
            )
        except PropConfigurationStoreError:
            return _safe_error(
                503,
                "PROP_CONFIGURATION_UNAVAILABLE",
                "PROP configuration could not be persisted.",
            )
        except ValueError:
            return _safe_error(
                400,
                "PROP_CONFIGURATION_INVALID",
                "Request contains an invalid revision.",
            )
        return {"ok": True, "saved": True, "configuration": saved.to_dict()}

    return router


def register_prop_configuration_store(app, store: PropConfigurationStore) -> None:
    state = getattr(app, "state", None)
    if state is None:
        return
    setattr(state, PROP_CONFIGURATION_STATE_ATTRIBUTE, store)
