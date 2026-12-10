import { authenticatedControlRequest } from "../auth/operatorAuth.js";

export const HYRO_AUTOMATION_STATUS_PATH = "/api/prop-accounts/hyro-automation/status";
export const HYRO_AUTOMATION_START_PATH = "/api/prop-accounts/hyro-automation/start";
export const HYRO_AUTOMATION_STOP_PATH = "/api/prop-accounts/hyro-automation/stop";

const STATES = new Set(["STOPPED", "STARTING", "RUNNING", "STOPPING", "BLOCKED"]);

const REQUIRED_STRINGS = [
    "lastSafeCode",
    "stopPolicy",
    "fillReconciliationStatus",
    "botManagerBinding",
    "botLifecycleState",
    "botLoopState",
    "botExecutionAuthority",
    "trialRulesState",
    "trialRulesCode",
    "core25kReferenceState",
    "core25kReferenceCode",
    "riskSourceFreshness",
    "readWriteSeparation",
    "orderLinkIdSupport",
    "haltedReduceOnlyPolicy",
];

const REQUIRED_COUNTS = ["submittedOrderCount", "unresolvedOrderCount", "stopEpoch"];

const isNonNegativeInteger = (value) => Number.isInteger(value) && value >= 0;

const MANUAL_CHECK_NAMES = new Set([
    "automationRoute",
    "accountIdentity",
    "executionControl",
    "orderProtection",
    "availableMargin",
    "instrumentEligibility",
    "propRules",
    "executionJournal",
]);

/** Manual readiness is display-only and never grants authority. */
export function validateManualEntryReadiness(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (typeof value.available !== "boolean") return null;
    if (!Array.isArray(value.blockers)) return null;
    if (!Array.isArray(value.checks)) return null;
    const checks = value.checks
        .filter((check) => check && typeof check === "object")
        .map((check) => ({
            name: typeof check.name === "string" ? check.name : null,
            state: typeof check.state === "string" ? check.state : "UNKNOWN",
            code: typeof check.code === "string" ? check.code : null,
        }))
        .filter((check) => check.name && MANUAL_CHECK_NAMES.has(check.name));
    return Object.freeze({
        available: value.available === true,
        // The projection is informational. Never forward a claimed grant.
        grantsAuthority: false,
        blockers: Object.freeze(value.blockers.filter((code) => typeof code === "string")),
        checks: Object.freeze(checks),
    });
}

export function validateHyroAutomationStatus(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (
        !STATES.has(value.runtimeState)
        || value.executionVenue !== "HYRO_MCP"
        || value.executionMode !== "EXTERNAL_SIMULATION"
        || typeof value.newOrderAllowed !== "boolean"
        || typeof value.entryAllowed !== "boolean"
        || typeof value.targetIdentityVerified !== "boolean"
        || typeof value.configured !== "boolean"
        || typeof value.automationEnabled !== "boolean"
        || value.browserOrderSubmissionAllowed !== false
        || !REQUIRED_COUNTS.every((name) => isNonNegativeInteger(value[name]))
        || !REQUIRED_STRINGS.every((name) => typeof value[name] === "string")
        || !(value.riskObservedAt === null || typeof value.riskObservedAt === "string")
        || !(value.riskSourceTimestamp === null || typeof value.riskSourceTimestamp === "string")
        || !Array.isArray(value.blockers)
        || !value.blockers.every((item) => typeof item === "string")
    ) return null;
    return Object.freeze({ ...value, blockers: Object.freeze([...value.blockers]) });
}

async function request(path, method) {
    try {
        const response = await authenticatedControlRequest(path, {
            method,
            headers: { Accept: "application/json" },
        });
        let body = null;
        try {
            body = await response.json();
        } catch {
            body = null;
        }
        const automation = response.ok && body?.ok === true
            ? validateHyroAutomationStatus(body.automation)
            : null;
        const manualEntry = response.ok && body?.ok === true
            ? validateManualEntryReadiness(body.manualEntry)
            : null;
        if (automation) return { ok: true, automation, manualEntry };
        return {
            ok: false,
            code: typeof body?.error?.code === "string"
                ? body.error.code
                : "HYRO_AUTOMATION_REQUEST_FAILED",
        };
    } catch {
        return { ok: false, code: "HYRO_AUTOMATION_NETWORK_FAILED" };
    }
}

export const getHyroAutomationStatus = () => request(HYRO_AUTOMATION_STATUS_PATH, "GET");
export const startHyroAutomation = () => request(HYRO_AUTOMATION_START_PATH, "POST");
export const stopHyroAutomation = () => request(HYRO_AUTOMATION_STOP_PATH, "POST");
