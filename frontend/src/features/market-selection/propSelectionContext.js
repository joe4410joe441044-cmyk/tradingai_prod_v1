// Work FF-03-R1 — PROP selection context.
//
// The PROP card is the SAME component as the NORMAL card. Provider-specific
// differences arrive as data: account context, provider capabilities, universe
// scope and blocking reasons. When evidence is unavailable the section stays
// present and explains why, instead of disappearing or reporting "NONE
// REPORTED".
//
// Nothing here fabricates market evidence. Every blocking reason is derived
// from a declared provider capability or from a real read failure.

import { primaryReasonSentenceJa } from "./selectionReasonLabels.js";

export const PROP_PROVIDER_ID = "HYROTRADER";
export const PROP_ACCOUNT_TYPE = "PROP";

const REASON = Object.freeze({
    SNAPSHOT_MISSING: "HYRO_SNAPSHOT_UNAVAILABLE",
    UNIVERSE: "OFFICIAL_UNIVERSE_UNAVAILABLE",
    MARKET_DATA: "MARKET_DATA_UNAVAILABLE",
    CAPITAL: "CAPITAL_AUTHORITY_UNAVAILABLE",
    ACCOUNT: "ACCOUNT_CONTEXT_UNAVAILABLE",
    PROVIDER: "PROVIDER_REGISTRATION_INVALID",
    PROVIDER_UNKNOWN: "PROVIDER_RESOLUTION_UNAVAILABLE",
});

const capabilityOf = (registration, key) => {
    const capabilities = registration?.capabilities;
    if (!capabilities || typeof capabilities !== "object") return "UNKNOWN";
    const value = capabilities[key];
    return typeof value === "string" ? value.toUpperCase() : "UNKNOWN";
};

const isAvailable = (status) => status === "AVAILABLE";

/**
 * Blocking reasons implied by the provider's declared capabilities.
 *
 * A capability that is `UNKNOWN` or `UNAVAILABLE` cannot support a selection, so
 * that stage is reported as blocked by name rather than silently omitted.
 */
export function derivePropBlockingReasons(registration, { snapshotAvailable = false } = {}) {
    const reasons = [];
    // Capability blockers come first: they are the real gate the operator must
    // clear.  Missing registry evidence is reported last and never as an
    // assertion that the provider registration itself is invalid.
    if (!isAvailable(capabilityOf(registration, "instrumentUniverse"))) {
        reasons.push(REASON.UNIVERSE);
    }
    if (!isAvailable(capabilityOf(registration, "observation"))) {
        reasons.push(REASON.MARKET_DATA);
    }
    if (!isAvailable(capabilityOf(registration, "capitalAuthority"))) {
        reasons.push(REASON.CAPITAL);
    }
    if (!snapshotAvailable) {
        reasons.push(REASON.SNAPSHOT_MISSING);
    }
    if (!registration) {
        reasons.push(REASON.PROVIDER_UNKNOWN);
    }
    return [...new Set(reasons)];
}

const EMPTY_RANKING = Object.freeze({
    status: "UNAVAILABLE", rankedCount: null, evaluatedAt: null,
});
const EMPTY_SCANNER = Object.freeze({
    status: "UNAVAILABLE", universeCount: null, evaluatedCount: null,
    eligibleCount: null, rejectedCount: null, evaluatedAt: null,
});

/**
 * Minimal, honest AMS status for a PROP account with no live selection evidence.
 *
 * Capital stays `null` (never `0`): an unavailable PROP balance must not look
 * like an empty account, and NORMAL balances are never copied into it.
 */
export function buildPropUnavailableStatus({
    registration = null,
    accountContext = null,
    providerLabel = "HyroTrader",
    reasonCodes = [],
    snapshotReason = null,
} = {}) {
    // R1-10: the provider identity follows the supplied account context when it
    // carries one.  The static constant is only the last-resort default, so a
    // future PROP provider never inherits HyroTrader's identity.
    const providerId = String(accountContext?.providerId || PROP_PROVIDER_ID).trim().toUpperCase();
    const blocking = [...new Set([...reasonCodes.filter(Boolean), ...derivePropBlockingReasons(registration)])];
    const providerBlocking = [...new Set([
        ...blocking,
        ...(snapshotReason ? [snapshotReason] : []),
    ])];
    return {
        availability: "UNAVAILABLE",
        selectionMode: "UNAVAILABLE",
        activeSymbol: null,
        requestedSymbol: null,
        autoRuntime: {
            mode: "MANUAL", runtimeState: "UNAVAILABLE", status: "UNAVAILABLE",
            reasonCodes: providerBlocking, lastCycleStatus: null, lastCycleId: null,
        },
        scanner: { ...EMPTY_SCANNER },
        ranking: { ...EMPTY_RANKING },
        topCandidate: {},
        capitalEligibility: {
            status: "UNAVAILABLE",
            reasonCodes: providerBlocking.filter((code) => code === REASON.CAPITAL),
            availableCapital: null,
            riskBudget: null,
            equity: null,
        },
        executionEligibility: {
            availability: "UNAVAILABLE",
            status: "UNAVAILABLE",
            marketStatus: "UNAVAILABLE",
            marketTopSymbol: null,
            // Never the NORMAL execution candidate: PROP has its own authority.
            selectedSymbol: null,
            selectedSymbolRole: "NONE",
            fallbackApplied: null,
            countsAvailable: false,
            marketEligibleCount: null,
            marketRejectedCount: null,
            executionEligibleCount: null,
            executionRejectedCount: null,
            capitalEligibleCount: null,
            capitalRejectedCount: null,
            availableCapital: null,
            riskBudget: null,
            selectedCandidate: {},
            candidates: [],
            candidateListStatus: "UNAVAILABLE",
            reasonCodes: providerBlocking,
            orderAuthority: false,
            readOnly: true,
        },
        switch: { state: "UNAVAILABLE", reasonCodes: [], committedSymbol: null },
        reasons: providerBlocking,
        providerSelection: {
            provider: providerId,
            providerDisplayName: providerLabel,
            stage: "PROP",
            accountType: PROP_ACCOUNT_TYPE,
            dataSource: "PROVIDER_CONTEXT_UNAVAILABLE",
            notLiveObservation: true,
            status: "UNAVAILABLE",
            selectedSymbol: null,
            completeness: registration?.universeScope || "UNKNOWN",
            universeStatus: "UNAVAILABLE",
            universeInstrumentCount: null,
            universeCountIsVerifiedEmpty: false,
            marketDataSource: (registration?.marketDataVenues || []).join(" · ") || null,
            compatibleMarketDataVenues: registration?.compatibleMarketDataVenues || [],
            marketDataAvailable: false,
            marketDataAuthority: "UNVERIFIED_OFFICIAL_UNIVERSE",
            liquidityStatus: "UNAVAILABLE",
            orderAuthority: false,
            executionAuthority: "DISABLED",
            reasonCodes: providerBlocking,
            blockingReasonCodes: providerBlocking,
            accountContext: accountContext || null,
            accountContextLabel: providerLabel,
            registryDeclared: Boolean(registration),
            capabilityStatus: {
                observation: capabilityOf(registration, "observation"),
                instrumentUniverse: capabilityOf(registration, "instrumentUniverse"),
                capitalAuthority: capabilityOf(registration, "capitalAuthority"),
                propRule: capabilityOf(registration, "propRule"),
                execution: capabilityOf(registration, "execution"),
            },
        },
        selectionExplanation: null,
        candidateComparison: null,
        selectionHistory: null,
        providerUniverse: {
            provider: providerId,
            scope: registration?.universeScope || "UNKNOWN",
            instrumentCount: null,
            marketDataVenue: (registration?.marketDataVenues || [])[0] || null,
            compatibleMarketDataVenues: registration?.compatibleMarketDataVenues || [],
            marketDataStatus: "UNAVAILABLE",
        },
        providerResolution: {
            status: registration ? "RESOLVED" : "UNREGISTERED",
            reasonCodes: registration ? [] : [REASON.PROVIDER],
            providerId,
            accountType: PROP_ACCOUNT_TYPE,
            identitySource: accountContext?.identitySource || "UNAVAILABLE",
        },
        providerContext: accountContext || null,
        selectionExplanationSource: "PROP_PROVIDER_CONTEXT",
        freshness: { universe: "UNKNOWN", scanner: "UNKNOWN", ranking: "UNKNOWN", mm: "UNKNOWN" },
    };
}

/** Find one provider registration inside the backend capability matrix. */
export function findProviderRegistration(registry, providerId = PROP_PROVIDER_ID) {
    const providers = Array.isArray(registry?.providers) ? registry.providers : [];
    const target = String(providerId || "").toUpperCase();
    return providers.find((item) => String(item?.providerId || "").toUpperCase() === target) || null;
}

const UNIVERSE_CODES = new Set([REASON.UNIVERSE, REASON.MARKET_DATA]);

/**
 * Deterministic Japanese explanation for a PROP account with no live selection.
 *
 * It is assembled only from codes the engine or the capability matrix really
 * produced, plus the documented next step for the missing official universe. No
 * market evidence is implied.
 */
export function buildPropUnavailableSummaryJa(reasonCodes = [], providerLabel = "HyroTrader") {
    const codes = Array.isArray(reasonCodes) ? reasonCodes.filter(Boolean) : [];
    const sentence = primaryReasonSentenceJa(codes)
        || "選定に必要な証跡が揃っていないため、PROPの市場選定はまだ実行できません。";
    const head = `${providerLabel}のPROP口座では、まだ市場選定を実行できません。`;
    // R1-10: the next step names the *resolved* provider, never a hardcoded
    // venue.  A future PROP provider gets its own sentence from its own label.
    const next = codes.some((code) => UNIVERSE_CODES.has(code))
        ? `${providerLabel}接続で公式銘柄ユニバースを取得すると、選定対象が表示されます。`
        : "証跡が揃うと選定対象が表示されます。";
    return `${head}${sentence}${next}`;
}
