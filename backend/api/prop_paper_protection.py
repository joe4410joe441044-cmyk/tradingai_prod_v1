"""Account-scoped observations and explicit PAPER-only operator controls."""
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr

from backend.auth.dependencies import require_csrf, require_operator_session
from backend.prop_trading.pre_breach import ProtectionBand


class BandRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stop: Decimal
    warning: Decimal
    buffer: Decimal
    enabled: StrictBool
    warningEnabled: StrictBool

    def to_band(self):
        return ProtectionBand(self.stop, self.warning, self.buffer, self.enabled, self.warningEnabled)


class ApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accountId: StrictStr
    contractVersion: StrictStr
    expectedRevision: StrictInt
    configurationStatus: Literal["VALIDATED"]
    daily: BandRequest
    maximum: BandRequest
    perTrade: BandRequest | None = None
    exitOnStop: StrictBool


class RestartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    accountId: StrictStr
    expectedRevision: StrictInt


def create_prop_paper_protection_router():
    router = APIRouter(prefix="/api/prop/paper-protection", tags=["PROP PAPER protection"])

    def runtime(request: Request):
        service = getattr(request.app.state, "prop_paper_protection", None)
        if service is None:
            raise HTTPException(409, detail={"code": "PAPER_PROP_ACCOUNT_NOT_BOUND"})
        return service

    def reject(error):
        code = str(error)
        status = 422 if code == "INVALID_PROTECTION" else 409
        raise HTTPException(status, detail={"code": code}) from error

    @router.get("/status", dependencies=[Depends(require_operator_session)])
    def status(request: Request):
        service = getattr(request.app.state, "prop_paper_protection", None)
        if service is None:
            skeleton = {"runtimeApplicationStatus": "NOT_APPLIED", "evaluationStatus": "NOT_CONFIGURED",
                        "dataFreshness": "UNKNOWN", "accountContext": "UNVERIFIED"}
            manager = getattr(request.app.state, "prop_paper_profile_runtime", None)
            if manager is None:
                return skeleton
            try:
                profile_status = manager.status()
            except Exception:
                return skeleton
            return {
                **skeleton,
                "accountContext": "PROP_CHALLENGE",
                "tradingMode": "PAPER",
                "accountId": "internal-paper",
                "profileStatus": profile_status.get("profileStatus"),
                "profileRevision": profile_status.get("profileRevision"),
                "confirmedRevision": profile_status.get("confirmedRevision"),
                "activatedRevision": profile_status.get("activatedRevision"),
                "activationGeneration": profile_status.get("activationGeneration"),
                "runtimeBindingState": profile_status.get("runtimeBindingState"),
                "runtimeBindingReason": profile_status.get("runtimeBindingReason"),
                "activationEligible": profile_status.get("activationEligible"),
                "profileRuntimeMatch": profile_status.get("profileRuntimeMatch"),
                "externalContract": profile_status.get("externalContract"),
            }
        return service.status()

    @router.post("/apply", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    def apply(payload: ApplyRequest, request: Request):
        service = runtime(request)
        try:
            projection = service.apply(account_id=payload.accountId, contract_version=payload.contractVersion,
                                     expected_revision=payload.expectedRevision, daily=payload.daily.to_band(),
                                     maximum=payload.maximum.to_band(), exit_on_stop=payload.exitOnStop,
                                     per_trade=payload.perTrade.to_band() if payload.perTrade is not None else None)
        except ValueError as error:
            reject(error)
        return {"protectionConfigRevision": projection["protectionConfigRevision"], "runtime": projection}

    @router.post("/restart", dependencies=[Depends(require_operator_session), Depends(require_csrf)])
    def restart(payload: RestartRequest, request: Request):
        try:
            return runtime(request).restart(payload.accountId, payload.expectedRevision)
        except ValueError as error:
            reject(error)

    return router
