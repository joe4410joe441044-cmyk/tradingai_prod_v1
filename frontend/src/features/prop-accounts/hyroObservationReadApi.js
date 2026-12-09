import { authenticatedControlRequest } from "../auth/operatorAuth.js";

export const HYRO_OBSERVATION_READ_MODEL_PATH =
    "/api/prop-accounts/hyro-trial/observation/read-model";

const SCHEMA_VERSION = "hyro-observation-read-model/v1";
const FRESHNESS = new Set(["FRESH", "STALE"]);
const UNIVERSE_STATUSES = new Set([
    "UNKNOWN_UNIVERSE", "RESTRICTED_REGISTERED_UNIVERSE",
    "PARTIAL_UNIVERSE", "FULL_PROVIDER_SNAPSHOT",
]);
const COMPLETENESS = new Set([
    "COMPLETE", "PARTIAL", "UNCONFIRMED_NOT_CALLED", "UNKNOWN", "FLAT_CONFIRMED",
]);
const FF_CURRENT = new Set([
    "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED", "ABSENT", "UNKNOWN",
]);
const OPAQUE_KEY = /^[a-f0-9]{16,64}$/;
const FORBIDDEN_KEY = /token|secret|credential|authorization|publicid|trialid|accountid|stageid/i;

const isObject = (value) => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const SAFE_CODE = /^[A-Z][A-Z0-9_]{0,63}$/;
const SYMBOL = /^[A-Z0-9]{2,20}$/;

function optionalCode(value) {
    return value == null || (typeof value === "string" && SAFE_CODE.test(value));
}

function validSavedAnalysis(value) {
    return isObject(value)
        && value.notLiveObservation === true
        && value.orderAuthority === false
        && value.strategyEvaluated === false
        && typeof value.analysisStrategyEvaluated === "boolean"
        && optionalCode(value.analysisRankingStatus)
        && (value.analysisTopSymbol == null || SYMBOL.test(value.analysisTopSymbol))
        && optionalCode(value.microEdgeAction)
        && optionalCode(value.microEdgeDecision)
        && optionalCode(value.microEdgeReason)
        && optionalCode(value.executionStatus)
        && optionalCode(value.moneyManagementStatus)
        && Array.isArray(value.executionRootReasons)
        && value.executionRootReasons.every((item) => SAFE_CODE.test(item));
}

export function hasForbiddenObservationKey(value) {
    if (!isObject(value)) return false;
    return Object.entries(value).some(([key, nested]) => (
        FORBIDDEN_KEY.test(key) || hasForbiddenObservationKey(nested)
    ));
}

function validScope(scope) {
    return isObject(scope)
        && UNIVERSE_STATUSES.has(scope.status)
        && typeof scope.complete === "boolean"
        && typeof scope.providerComplete === "boolean"
        && Number.isInteger(scope.pages)
        && Array.isArray(scope.symbols)
        && scope.symbols.every((symbol) => typeof symbol === "string")
        && Array.isArray(scope.instruments);
}

export function validateHyroObservationReadModel(value) {
    if (!isObject(value) || hasForbiddenObservationKey(value)) return null;
    if (value.schemaVersion !== SCHEMA_VERSION) return null;
    if (value.readKind !== "SAVED_SNAPSHOT") return null;
    if (value.notLiveObservation !== true) return null;
    if (typeof value.observedAt !== "string" || !Number.isFinite(Date.parse(value.observedAt))) return null;
    if (!FRESHNESS.has(value.freshness) || typeof value.stale !== "boolean") return null;

    const target = value.target;
    if (!isObject(target) || !OPAQUE_KEY.test(String(target.opaqueKey || ""))) return null;
    if (target.binding !== "BOUND" || typeof target.stagePresent !== "boolean"
        || typeof target.identityVerified !== "boolean") return null;
    if (target.accountScope !== "CURRENT_TRIAL_ONLY") return null;

    const account = value.account;
    if (!isObject(account) || !isObject(account.completeness)) return null;
    const completeness = account.completeness;
    for (const name of ["positions", "openOrders", "conditionalOpenOrders", "flatClaim"]) {
        if (!COMPLETENESS.has(completeness[name])) return null;
    }

    const universe = value.universe;
    if (!isObject(universe) || !validScope(universe.providerScope) || !validScope(universe.registeredScope)) {
        return null;
    }

    const marketData = value.marketData;
    if (!isObject(marketData) || typeof marketData.officialReadOnlyMarketFeedConfirmed !== "boolean") {
        return null;
    }

    const decision = value.decisionOnly;
    if (!isObject(decision) || typeof decision.orderSent !== "boolean") return null;

    const ff = value.ffContract;
    if (!isObject(ff) || !FF_CURRENT.has(ff.current) || ff.orderAuthority !== false) return null;

    const readiness = value.readiness;
    if (!isObject(readiness) || readiness.autopilotReady !== false) return null;

    const safety = value.safety;
    if (!isObject(safety) || safety.mutationCallCount !== 0 || safety.orderCallCount !== 0) return null;

    if (!Array.isArray(value.blockers) || !value.blockers.every((item) => typeof item === "string")) {
        return null;
    }
    if (value.savedAnalysis != null && !validSavedAnalysis(value.savedAnalysis)) return null;
    return Object.freeze({ ...value });
}

export async function readHyroObservationReadModel({
    request = authenticatedControlRequest,
    signal,
} = {}) {
    try {
        const response = await request(HYRO_OBSERVATION_READ_MODEL_PATH, {
            method: "GET",
            headers: { Accept: "application/json" },
            cache: "no-store",
            signal,
        });
        let body = null;
        try {
            body = await response.json();
        } catch {
            body = null;
        }
        if (response.ok && body?.ok === true) {
            const readModel = validateHyroObservationReadModel(body.readModel);
            if (readModel) return { ok: true, status: response.status, readModel };
            return { ok: false, status: response.status, code: "HYRO_OBSERVATION_INVALID_RESPONSE" };
        }
        if (response.status === 401) {
            return { ok: false, status: 401, code: "HYRO_OBSERVATION_UNAUTHORIZED" };
        }
        return {
            ok: false,
            status: response.status,
            code: typeof body?.error?.code === "string"
                ? body.error.code
                : "HYRO_OBSERVATION_READ_FAILED",
        };
    } catch {
        return { ok: false, status: 0, code: "HYRO_OBSERVATION_NETWORK_FAILED" };
    }
}
