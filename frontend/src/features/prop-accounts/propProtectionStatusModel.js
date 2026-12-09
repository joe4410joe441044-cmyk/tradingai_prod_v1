/**
 * PROP PROTECTION STATUS — read-only consumer boundary.
 *
 * Projects a WORK_DD Runtime protection status read model into a display view
 * for the ACCOUNT STATUS PROP page. The authoritative producer is the WORK_DD
 * `GET /api/prop/paper-protection/status` contract (bound to the isolated
 * exchange-free PAPER composition). That runtime read API is NOT deployed in
 * the FF02/production baseline, so this module is a verified-compatible
 * consumer boundary only: it never invokes the producer and never fabricates
 * a live protection state.
 *
 * Four authority classes are kept separate:
 *   A. OFFICIAL_CONTRACT_RULE      — contract limit / trusted bands
 *   B. USER_CONFIGURED_PROTECTION  — user STOP/warning/buffer preferences
 *   C. RUNTIME_EFFECTIVE_PROTECTION — applied bands + revision + timestamp
 *   D. ACCOUNT_RUNTIME_STATE       — warning / entry-block / position / stop
 *
 * Unknown and unavailable values are projected as UNKNOWN / NOT_APPLIED.
 * Nothing here grants, changes, or removes protection authority.
 */

const UNKNOWN = "UNKNOWN";
const NOT_APPLIED = "NOT_APPLIED";

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);
const num = (value) => {
    if (typeof value === "number" && Number.isFinite(value)) return value;
    if (typeof value === "string" && value.trim() !== "" && Number.isFinite(Number(value))) {
        return Number(value);
    }
    return null;
};
const bool = (value) => (typeof value === "boolean" ? value : null);

const RUNTIME_APPLICATION_STATUSES = new Set(["APPLIED", "NOT_APPLIED", "UNKNOWN"]);
const EVALUATION_STATUSES = new Set(["CONFIGURED", "NOT_CONFIGURED", "UNKNOWN"]);
const FRESHNESS_STATUSES = new Set(["FRESH", "STALE", "UNKNOWN"]);
const BAND_STATES = new Set(["SAFE", "WARNING", "ENTRY_BLOCKED", "STOPPED", "NOT_APPLIED", "UNKNOWN"]);
const EXPOSURE_STATES = new Set(["OPEN", "FLAT", "UNKNOWN"]);
const EXIT_STATES = new Set(["IDLE", "PROTECTIVE_CLOSE_SUCCEEDED", "PROTECTIVE_CLOSE_FAILED", "RECONCILIATION_REQUIRED", "NOT_APPLIED", "UNKNOWN"]);

function enumText(value, allowed, fallback = UNKNOWN) {
    const t = text(value);
    return t && allowed.has(t) ? t : fallback;
}

function band(value) {
    const source = value && typeof value === "object" ? value : {};
    const stop = num(source.stop);
    const warning = num(source.warning);
    const buffer = num(source.buffer);
    const enabled = bool(source.enabled);
    const warningEnabled = bool(source.warningEnabled);
    const state = enumText(source.state, BAND_STATES, enabled === false ? NOT_APPLIED : UNKNOWN);
    return Object.freeze({
        stop,
        warning,
        buffer,
        enabled,
        warningEnabled,
        state,
        present: stop !== null || warning !== null || buffer !== null,
    });
}

/**
 * Project a protection status read model. Accepts the unbound WORK_DD shape
 * (`{ runtimeApplicationStatus, evaluationStatus, dataFreshness,
 * accountContext }`) as well as the bound shape. Returns a normalized,
 * authority-separated view. A null/undefined input yields the NOT_APPLIED /
 * UNKNOWN baseline.
 */
export function buildPropProtectionStatusView(readModel) {
    const source = readModel && typeof readModel === "object" ? readModel : {};

    const runtimeApplicationStatus = enumText(
        source.runtimeApplicationStatus, RUNTIME_APPLICATION_STATUSES,
        source.runtimeApplicationStatus === undefined ? NOT_APPLIED : UNKNOWN,
    );
    const evaluationStatus = enumText(source.evaluationStatus, EVALUATION_STATUSES, UNKNOWN);
    const dataFreshness = enumText(source.dataFreshness, FRESHNESS_STATUSES, UNKNOWN);
    const accountContext = enumText(
        source.accountContext, new Set(["VERIFIED", "UNVERIFIED", "UNKNOWN"]), UNKNOWN,
    );

    const protectionEnabled = runtimeApplicationStatus === "APPLIED"
        ? (source.protectionEnabled === true)
        : null;
    const applied = runtimeApplicationStatus === "APPLIED";

    return Object.freeze({
        // Authority C: runtime-effective protection.
        runtime: Object.freeze({
            runtimeApplicationStatus,
            applied,
            protectionEnabled,
            protectionId: text(source.protectionId) ?? (applied ? UNKNOWN : null),
            protectionConfigRevision: Number.isInteger(source.protectionConfigRevision)
                ? source.protectionConfigRevision
                : null,
            appliedAt: text(source.appliedAt) ?? null,
            evaluationStatus,
            evaluationTimestamp: text(source.evaluationTimestamp) ?? null,
            changeTimestamp: text(source.changeTimestamp) ?? null,
            accountContext,
            contractVersion: text(source.contractVersion) ?? null,
        }),
        // Authority B: user-configured protection bands.
        userConfigured: Object.freeze({
            daily: band(source.daily),
            maximum: band(source.maximum),
            exitOnStop: bool(source.exitOnStop),
        }),
        // Authority A: official contract rule (trusted limits).
        officialContractRule: Object.freeze({
            trustedDailyLimit: num(source.trustedDailyLimit),
            trustedMaximumLimit: num(source.trustedMaximumLimit),
            contractVersion: text(source.contractVersion) ?? null,
            source: text(source.contractSource) ?? "WORK_DD_PUBLIC_CATALOG",
        }),
        // Authority D: account runtime state.
        accountRuntimeState: Object.freeze({
            warningStatus: enumText(source.warningStatus, new Set(["NONE", "WARNING", "UNKNOWN"]), UNKNOWN),
            entryBlockStatus: enumText(
                source.entryBlockStatus, new Set(["ALLOWED", "BLOCKED", "UNKNOWN"]), UNKNOWN,
            ),
            positionProtectionStatus: enumText(
                source.positionProtectionStatus,
                new Set(["INACTIVE", "ACTIVE", "UNKNOWN"]),
                UNKNOWN,
            ),
            exposure: enumText(source.exposure, EXPOSURE_STATES, UNKNOWN),
            protectiveExitState: enumText(source.protectiveExitState, EXIT_STATES, UNKNOWN),
            stopReason: text(source.stopReason) ?? null,
            stopTriggeredAt: text(source.stopTriggeredAt) ?? null,
            releaseCondition: text(source.releaseCondition) ?? null,
            restartEligible: bool(source.restartEligible),
        }),
        freshness: Object.freeze({
            dataFreshness,
        }),
        // Fail-closed summary: never claim SAFE/PROTECTED from absence.
        summary: Object.freeze({
            status: runtimeApplicationStatus === "APPLIED"
                ? (protectionEnabled === true ? "PROTECTION_APPLIED" : "PROTECTION_DISABLED")
                : (runtimeApplicationStatus === NOT_APPLIED ? "NOT_APPLIED" : "UNKNOWN"),
            label: runtimeApplicationStatus === "APPLIED"
                ? (protectionEnabled === true ? "PROTECTION APPLIED" : "PROTECTION DISABLED")
                : (runtimeApplicationStatus === NOT_APPLIED ? "NOT APPLIED" : "UNKNOWN"),
            failClosed: true,
        }),
    });
}

export const PROP_PROTECTION_UNKNOWN = Object.freeze({ status: UNKNOWN, label: "UNKNOWN" });
export { NOT_APPLIED as PROP_PROTECTION_NOT_APPLIED, UNKNOWN as PROP_PROTECTION_UNKNOWN_LABEL };
