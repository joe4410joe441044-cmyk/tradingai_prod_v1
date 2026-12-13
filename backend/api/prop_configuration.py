"""Authenticated HTTP boundary for PROP Challenge configuration (V5).

The boundary persists provider / challenge / phase / account scoped settings.
It never starts a runtime, connects to an exchange, mutates a real PROP account,
or places an order.
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from backend.auth.dependencies import require_csrf, require_operator_session
from backend.prop_trading.configuration import (
    CONTRACT_VERIFICATION_MAX_AGE_DAYS,
    PROP_CONFIGURATION_STORE_SCHEMA_VERSION,
    UNLINKED_ACCOUNT_ID,
    ContractVerificationStatus,
    PropChallenge,
    PropConfigurationError,
    RuntimeConnectionStatus,
    challenge_ids,
    contract_verification_is_fresh,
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
from backend.prop_trading.prop_runtime_application import (
    ApplicationMutationStatus,
    ApplicationState,
    PropRuntimeApplicationError,
    PropRuntimeApplicationStore,
    contract_sha256,
    resolve_application_store,
)

PROP_CONFIGURATION_STATE_ATTRIBUTE = "prop_configuration_store"
PROP_CONFIGURATION_ACCOUNT_SERVICE_ATTRIBUTE = "prop_configuration_account_service"
PROP_RUNTIME_APPLICATION_STATE_ATTRIBUTE = "prop_runtime_application_store"
MAX_REQUEST_BYTES = 64 * 1024


def _safe_error(status: int, code: str, message: str, *, fields=None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "fields": fields or {}},
    )


@contextmanager
def _null_lock():
    """No-op stand-in used when this composition has no coordination root.

    A runtime cannot be live without a durable lease, so a composition with no
    resolvable lease path has nothing to serialise against.
    """

    yield


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _store_from(app, fallback: PropConfigurationStore) -> PropConfigurationStore:
    store = getattr(getattr(app, "state", None), PROP_CONFIGURATION_STATE_ATTRIBUTE, None)
    return store if isinstance(store, PropConfigurationStore) else fallback


def create_prop_configuration_router(
    store: PropConfigurationStore | None = None,
    account_service=None,
    application_store: PropRuntimeApplicationStore | None = None,
) -> APIRouter:
    router = APIRouter(prefix="/api/prop-configuration", tags=["prop-configuration"])
    fallback_store = store or PropConfigurationStore()
    fallback_applications = (
        application_store
        if application_store is not None
        else resolve_application_store()
    )

    def store_for(request: Request) -> PropConfigurationStore:
        return _store_from(request.app, store if store is not None else fallback_store)

    def applications_for(request: Request):
        selected = getattr(
            getattr(request.app, "state", None),
            PROP_RUNTIME_APPLICATION_STATE_ATTRIBUTE,
            None,
        )
        if isinstance(selected, PropRuntimeApplicationStore):
            return selected
        return fallback_applications

    def application_projection(request: Request, configuration) -> dict | None:
        applications = applications_for(request)
        if applications is None:
            return {
                "state": "UNCONFIGURED",
                "key": configuration.key,
                "appliedRevision": None,
                "grantsAuthority": False,
                "detail": "PROP_RUNTIME_APPLICATION_UNCONFIGURED",
            }
        try:
            return applications.get(configuration.key)
        except Exception:
            return {
                "state": "UNREADABLE",
                "key": configuration.key,
                "appliedRevision": None,
                "grantsAuthority": False,
            }

    def accounts_for(request: Request):
        """Registry reader used to prove a linked accountId exists.

        Returns ``None`` when the registry cannot be reached, so the caller can
        distinguish "unknown account" from "cannot verify" instead of treating
        an outage as a valid account.
        """

        selected = getattr(
            getattr(request.app, "state", None),
            PROP_CONFIGURATION_ACCOUNT_SERVICE_ATTRIBUTE,
            None,
        )
        if selected is not None:
            return selected
        if account_service is not None:
            return account_service
        try:
            from backend.api.account_registry import (
                build_default_account_management_service,
            )

            return build_default_account_management_service()
        except Exception:
            return None

    def account_resolution(request: Request, account_id: str) -> dict:
        """Report whether a non-UNLINKED account id exists in the registry.

        Read-only: nothing is created, repaired, or inferred.  An unreadable
        registry reports ``UNAVAILABLE`` rather than claiming the account is
        unknown.
        """

        if account_id == UNLINKED_ACCOUNT_ID:
            return {"state": "UNLINKED", "known": False, "accountId": None}
        accounts = accounts_for(request)
        if accounts is None:
            return {
                "state": "ACCOUNT_REGISTRY_UNAVAILABLE",
                "known": False,
                "accountId": account_id,
            }
        from backend.accounts.account_management_service import AccountManagementError

        try:
            projection = accounts.detail(account_id)
        except AccountManagementError as error:
            # A "not found" answer is a real answer; anything else means the
            # registry could not be consulted, which is not the same as
            # "the account does not exist".
            state = (
                "UNKNOWN_ACCOUNT"
                if error.safe_code == "ACCOUNT_NOT_FOUND"
                else "ACCOUNT_REGISTRY_UNAVAILABLE"
            )
            return {"state": state, "known": False, "accountId": account_id}
        except Exception:
            return {
                "state": "ACCOUNT_REGISTRY_UNAVAILABLE",
                "known": False,
                "accountId": account_id,
            }
        return {
            "state": "RESOLVED",
            "known": True,
            "accountId": projection.get("accountId", account_id),
            "accountType": projection.get("accountType"),
            "executionVenue": projection.get("executionVenue"),
            "lifecycleState": projection.get("lifecycleState"),
            # Read-only identity facts used to bind a contract to the account it
            # actually describes.  ``phase`` is the operator-claimed prop phase
            # ("FREE_TRIAL", "CHALLENGE", "VERIFICATION", "FUNDED", "UNKNOWN").
            "program": projection.get("program"),
            "phase": projection.get("phase"),
        }

    def contract_account_binding_refusal(
        request: Request, *, account_id: str, challenge_id: str
    ) -> JSONResponse | None:
        """Refuse a contract that contradicts the linked account's phase.

        The free trial is a different product from every paid programme: its
        published rules are 5% target / 5% daily / 10% maximum loss, against
        10% / 3% / 5% on Hyro Core.  Filing trial rules under a paid challenge
        id (or paid rules under a trial account) would record terms the account
        does not carry, so the link is checked rather than assumed.

        An unlinked configuration has no account identity to contradict and is
        left to the existing UNLINKED rules.  A registry that cannot be read is
        a 503, because "cannot verify" is not "verified".
        """

        if account_id == UNLINKED_ACCOUNT_ID:
            return None
        resolution = account_resolution(request, account_id)
        if resolution["state"] == "ACCOUNT_REGISTRY_UNAVAILABLE":
            return _safe_error(
                503,
                "ACCOUNT_REGISTRY_UNAVAILABLE",
                "The account registry is unavailable; the contract binding cannot be verified.",
                fields={"accountId": account_id},
            )
        if resolution["state"] != "RESOLVED":
            return _safe_error(
                409,
                "PROP_CONFIGURATION_ACCOUNT_UNKNOWN",
                "accountId does not exist in the account registry.",
                fields={"accountId": account_id},
            )
        account_phase = resolution.get("phase")
        if account_phase is None:
            # No claimed phase: nothing to contradict, and nothing to assert.
            return None
        trial_contract = challenge_id == PropChallenge.FREE_TRIAL.value
        trial_account = account_phase == "FREE_TRIAL"
        if trial_contract != trial_account:
            return _safe_error(
                409,
                "PROP_CONFIGURATION_CHALLENGE_ACCOUNT_MISMATCH",
                "The configuration's challenge does not match the linked account's phase.",
                fields={
                    "challengeId": challenge_id,
                    "accountPhase": account_phase,
                },
            )
        return None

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
        return {
            "ok": True,
            "configuration": configuration.to_dict(
                application_projection(request, configuration)
            ),
            # FIX-R3: the linked account is reported as resolved/unresolved so a
            # client never has to infer existence from an opaque id.
            "accountResolution": account_resolution(
                request, configuration.account_id
            ),
            "runtimeApplication": application_projection(request, configuration),
        }

    def store_runtime_connection(request: Request, snapshot) -> str:
        """FIX-R1: never report a literal ``NOT_CONNECTED`` for the store.

        The store-wide connection state is derived from the durable runtime
        application records: a configuration that was actually applied to the
        runtime reports ``APPLIED``, one whose saved revision moved ahead of
        the applied revision reports ``APPLICATION_STALE``.
        """

        applications = applications_for(request)
        if applications is None:
            return RuntimeConnectionStatus.NOT_CONNECTED.value
        try:
            records, state = applications.read_all()
        except Exception:
            return RuntimeConnectionStatus.NOT_CONNECTED.value
        if state is not ApplicationState.APPLIED or not records:
            return RuntimeConnectionStatus.NOT_CONNECTED.value
        stale = False
        applied = False
        configurations = getattr(snapshot, "configurations", {})
        for key, record in records.items():
            configuration = configurations.get(key)
            if configuration is None:
                continue
            # FIX-U2: a draft with no formal account binding is never adopted,
            # so it cannot make the store report a runtime connection.  An older
            # record of it may still exist and is neither deleted nor obeyed.
            if not getattr(configuration, "is_formally_bound", True):
                continue
            applied = True
            if record.applied_revision != configuration.configuration_revision:
                stale = True
        if stale:
            return RuntimeConnectionStatus.APPLICATION_STALE.value
        if applied:
            return RuntimeConnectionStatus.APPLIED.value
        return RuntimeConnectionStatus.NOT_CONNECTED.value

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
            "runtimeConnection": store_runtime_connection(request, snapshot),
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
        # FIX-R3 (CC01-M3): a saved configuration may only name an account that
        # actually exists in the durable registry.  Before this check the store
        # accepted any well-formed ``acc_`` identifier, so a PROP configuration
        # could point at an account that was never registered and every runtime
        # consumer would have to discover that later.
        normalized_account = normalize_account_id(payload.get("accountId"))
        if normalized_account != UNLINKED_ACCOUNT_ID:
            resolution = account_resolution(request, normalized_account)
            if resolution["state"] == "ACCOUNT_REGISTRY_UNAVAILABLE":
                return _safe_error(
                    503,
                    "ACCOUNT_REGISTRY_UNAVAILABLE",
                    "The account registry is unavailable; the link cannot be verified.",
                    fields={"accountId": normalized_account},
                )
            if resolution["state"] != "RESOLVED":
                return _safe_error(
                    409,
                    "PROP_CONFIGURATION_ACCOUNT_UNKNOWN",
                    "accountId does not exist in the account registry.",
                    fields={"accountId": normalized_account},
                )
        # Validate the profile before the contract/account binding check, so an
        # unknown challenge id is a 400 rather than being misread as a product
        # mismatch.
        try:
            validate_profile(
                payload["providerId"], payload["challengeId"], payload["phaseId"]
            )
        except PropConfigurationError as error:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": error.to_dict()},
            )
        binding_refusal = contract_account_binding_refusal(
            request,
            account_id=normalized_account,
            challenge_id=payload["challengeId"],
        )
        if binding_refusal is not None:
            return binding_refusal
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

    @router.post("/configuration/apply")
    async def apply_configuration(
        request: Request,
        _operator: str = Depends(require_operator_session),
        _csrf: str = Depends(require_csrf),
    ):
        """Mark one saved revision as applied to the runtime boundary.

        FIX-R1: this is what makes ``runtimeEffective`` a real projection.  It
        writes a fact, grants no authority, and refuses while a runtime is live
        or while the contract is unverified -- an unconfirmed contract cannot
        be "in force".
        """

        content_type = request.headers.get("content-type", "")
        if not content_type.lower().startswith("application/json"):
            return _safe_error(
                415,
                "PROP_CONFIGURATION_INVALID",
                "Content-Type must be application/json.",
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
        missing = [
            name
            for name in ("providerId", "challengeId", "phaseId", "expectedRevision")
            if name not in payload
        ]
        if missing:
            return _safe_error(
                400,
                "PROP_CONFIGURATION_INVALID",
                "Request is missing required fields.",
                fields={name: "required" for name in missing},
            )
        try:
            validate_profile(
                payload["providerId"], payload["challengeId"], payload["phaseId"]
            )
            normalized_account = normalize_account_id(payload.get("accountId"))
        except PropConfigurationError as error:
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": error.to_dict()},
            )
        expected_revision = payload["expectedRevision"]
        if (
            not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 1
        ):
            return _safe_error(
                400,
                "PROP_CONFIGURATION_INVALID",
                "expectedRevision must be a positive integer.",
                fields={"expectedRevision": "invalid"},
            )

        def read_configuration():
            """Read the saved document; the caller owns the store error mapping."""

            return store_for(request).get(
                payload["providerId"],
                payload["challengeId"],
                payload["phaseId"],
                normalized_account,
            )

        def configuration_refusal(configuration):
            """Validate the document a caller is about to apply, or return a reply."""

            if configuration is None:
                return _safe_error(
                    404,
                    "PROP_CONFIGURATION_NOT_FOUND",
                    "No saved configuration exists for this key.",
                )
            if configuration.configuration_revision != expected_revision:
                return _safe_error(
                    409,
                    "PROP_CONFIGURATION_REVISION_CONFLICT",
                    "The configuration revision is stale.",
                    fields={
                        "currentRevision": str(configuration.configuration_revision)
                    },
                )
            if configuration.configuration_status != "VALIDATED":
                return _safe_error(
                    409,
                    "PROP_CONFIGURATION_NOT_VALIDATED",
                    "Only a validated configuration may be applied.",
                )
            if not configuration.is_contract_verified:
                return _safe_error(
                    409,
                    "PROP_CONFIGURATION_CONTRACT_UNVERIFIED",
                    "An unverified contract cannot be applied to the runtime.",
                )
            if not configuration.is_formally_bound:
                # FIX-U2: saving and verifying a draft is deliberate and stays
                # allowed.  Adopting it as *the* runtime contract is not: an
                # UNLINKED configuration has no account to govern, so an
                # "applied" record would describe a contract that can never be
                # in force.  Refusing here keeps runtimeEffective honest.
                return _safe_error(
                    409,
                    "PROP_CONFIGURATION_UNLINKED_NOT_ADOPTABLE",
                    "A contract with no formal account binding cannot be adopted as the runtime contract; register the account and file the contract against it.",
                    fields={"accountId": configuration.account_id},
                )
            binding_refusal = contract_account_binding_refusal(
                request,
                account_id=configuration.account_id,
                challenge_id=configuration.challenge_id,
            )
            if binding_refusal is not None:
                return binding_refusal
            if not contract_verification_is_fresh(configuration, now=_now()):
                return _safe_error(
                    409,
                    "PROP_CONFIGURATION_CONTRACT_VERIFICATION_STALE",
                    "The recorded contract verification is too old to apply; re-verify it first.",
                    fields={
                        "verifiedAt": configuration.contract_verified_at or "",
                        "maxAgeDays": str(CONTRACT_VERIFICATION_MAX_AGE_DAYS),
                    },
                )
            return None

        def store_error_reply(error: Exception) -> JSONResponse:
            if isinstance(error, PropConfigurationCorruptError):
                return _safe_error(
                    503,
                    "PROP_CONFIGURATION_CORRUPT",
                    "Persisted PROP configuration is unreadable.",
                )
            return _safe_error(
                503,
                "PROP_CONFIGURATION_UNAVAILABLE",
                "PROP configuration storage is unavailable.",
            )

        try:
            from backend.prop_trading.hyro_automation_service import (
                get_existing_hyro_automation_service,
            )
        except ImportError:
            # DC-PRES excludes the in-process execution service from this
            # release.  The durable lease remains the authority for "a runtime
            # is live"; there is no in-process manager to consult.
            def get_existing_hyro_automation_service():
                return None
        from backend.prop_trading.hyro_runtime_coordination import (
            HyroRuntimeLeaseStore,
            RuntimeLeaseError,
            RuntimeLeaseSnapshot,
            RuntimeLeaseState,
            binding_mutation_block,
            coordination_lock,
            resolve_runtime_lease_path,
        )

        def live_runtime_block(lease) -> str | None:
            """Block code for "a runtime is live", or ``None``.

            The durable lease is authoritative across processes and is consulted
            even when this process holds no service instance; the in-process
            service only adds the window where a manager is bound before its
            lease write lands.  The service projection is read lock-free, because
            taking the service lock here would invert the ``service ->
            coordination`` order that ``start`` uses.
            """

            service = get_existing_hyro_automation_service()
            bound = bool(service is not None and service.runtime_bound)
            if lease is None and not bound:
                # Neither a durable lease nor a locally bound manager: no
                # runtime can be live behind this route.  ``start`` refuses
                # without a durable root, so there is nothing to prove.
                return None
            return binding_mutation_block(lease=lease, in_process_bound=bound)

        def read_lease():
            """The durable lease snapshot and its directory, or ``(None, None)``.

            No resolvable lease path means no runtime can have started: ``start``
            itself refuses without a durable root, so there is nothing to race.
            """

            lease_path = resolve_runtime_lease_path()
            if lease_path is None:
                return None, None
            try:
                return lease_path, HyroRuntimeLeaseStore(lease_path).read()
            except Exception:
                return lease_path, RuntimeLeaseSnapshot(
                    RuntimeLeaseState.UNSAFE, detail="LEASE_READ_FAILED"
                )

        def runtime_active_reply(block: str) -> JSONResponse:
            # The runtime is live: a new revision must not be declared in force
            # under it.  Report the specific reason as a field so the operator sees
            # why, under a code that names this operation.
            return _safe_error(
                409,
                "PROP_RUNTIME_APPLICATION_RUNTIME_ACTIVE",
                "A runtime is live; the applied revision cannot change.",
                fields={"block": block},
            )

        try:
            configuration = read_configuration()
        except (PropConfigurationCorruptError, PropConfigurationStoreError) as error:
            return store_error_reply(error)
        refusal = configuration_refusal(configuration)
        if refusal is not None:
            return refusal
        applications = applications_for(request)
        if applications is None:
            return _safe_error(
                503,
                "PROP_RUNTIME_APPLICATION_UNCONFIGURED",
                "No durable location for the runtime application record.",
            )

        # FIX-R8 (START / apply race): the "is a runtime live" check and the write
        # that declares a new revision in force must be one critical section.  A
        # START acquires its durable lease under this same cross-process lock, so
        # without it a START that landed between the check and the write would have
        # a revision declared in force underneath it.  The lease, the saved
        # document and the gate are all re-read inside the lock, so the revision
        # that is applied is the revision that was verified under that lock.
        lease_path, lease = read_lease()
        block = live_runtime_block(lease)
        if block is not None:
            return runtime_active_reply(block)
        if lease_path is not None:
            lock = coordination_lock(lease_path.parent)
        else:
            lock = _null_lock()
        try:
            with lock:
                # Another process may have started a runtime, cleared an
                # orphaned lease, or advanced the saved revision while this
                # request waited for the lock.  Re-evaluate both, and re-read
                # the document, so the revision applied is the verified one.
                if lease_path is not None:
                    _lease_path, lease = read_lease()
                block = live_runtime_block(lease)
                if block is not None:
                    return runtime_active_reply(block)
                try:
                    configuration = read_configuration()
                except (
                    PropConfigurationCorruptError,
                    PropConfigurationStoreError,
                ) as error:
                    return store_error_reply(error)
                refusal = configuration_refusal(configuration)
                if refusal is not None:
                    return refusal
                try:
                    status, record = applications.apply(
                        configuration_key=configuration.key,
                        expected_revision=configuration.configuration_revision,
                        account_id=configuration.account_id,
                        contract_sha256_value=contract_sha256(
                            configuration.contract_rules
                        ),
                    )
                except PropRuntimeApplicationError as error:
                    return _safe_error(
                        409,
                        error.safe_code,
                        "The runtime application was refused.",
                    )
        except RuntimeLeaseError as error:
            # Cannot prove the runtime is stopped, so the revision is not promoted.
            return _safe_error(
                409,
                error.safe_code,
                "The runtime lease cannot be read, so the revision is not promoted.",
            )
        projection = applications.get(configuration.key)
        return {
            "ok": True,
            "mutation": status.value,
            "applied": record.to_dict(),
            "runtimeApplication": projection,
            "configuration": configuration.to_dict(projection),
        }

    return router


def register_prop_configuration_store(app, store: PropConfigurationStore) -> None:
    state = getattr(app, "state", None)
    if state is None:
        return
    setattr(state, PROP_CONFIGURATION_STATE_ATTRIBUTE, store)


def register_prop_configuration_account_service(app, account_service) -> None:
    state = getattr(app, "state", None)
    if state is None:
        return
    setattr(state, PROP_CONFIGURATION_ACCOUNT_SERVICE_ATTRIBUTE, account_service)
