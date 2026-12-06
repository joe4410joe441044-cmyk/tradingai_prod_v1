export const HYRO_SAVED_SNAPSHOT_SCHEMA_VERSION = "hyro-saved-snapshot-projection/v1";
export const HYRO_SAVED_SNAPSHOT_DATA_SOURCE = "SAVED_SNAPSHOT";
export const HYRO_SAVED_SNAPSHOT_PROVIDER = "HYROTRADER";

const isObject = (value) => Boolean(value) && typeof value === "object" && !Array.isArray(value);
const text = (value, fallback = "UNKNOWN") => (
    typeof value === "string" && value.trim() ? value.trim() : fallback
);
const integerOrNull = (value) => (Number.isInteger(value) ? value : null);
// Immutable account identity contract (WORK_DD/WORK_CC `AccountIdentity`):
// `acc_<32 lowercase hex>`. The saved snapshot MAY carry this sanitized id in
// `accountContext`; it is the only account identity token that may survive
// projection, and it is accepted ONLY when it matches the immutable pattern.
// Credentials, fingerprints, opaque keys and non-pattern ids are dropped.
const ACCOUNT_ID_PATTERN = /^acc_[0-9a-f]{32}$/;
const sanitizedAccountId = (value) => (
    typeof value === "string" && ACCOUNT_ID_PATTERN.test(value) ? value : null
);
const reasonList = (value) => (
    Array.isArray(value) ? value.filter((item) => typeof item === "string" && /^[A-Z][A-Z0-9_]{0,63}$/.test(item)) : []
);
const timestamp = (value) => {
    if (typeof value !== "string") return null;
    const parsed = Date.parse(value);
    return Number.isFinite(parsed) ? new Date(parsed).toISOString() : null;
};

const unavailable = (reason) => Object.freeze({
    availability: "UNAVAILABLE",
    dataSource: HYRO_SAVED_SNAPSHOT_DATA_SOURCE,
    notLiveObservation: true,
    reason,
});

const safeMetric = (value) => {
    if (!isObject(value)) return null;
    const metricValue = text(value.value, null);
    if (metricValue === null) return null;
    return Object.freeze({
        value: metricValue,
        currency: text(value.currency, "UNKNOWN"),
        currencyAuthority: text(value.currencyAuthority, "UNKNOWN"),
    });
};

export function buildHyroSavedSnapshotModel(snapshot) {
    if (!isObject(snapshot)) return unavailable("SNAPSHOT_INVALID");
    if (snapshot.schemaVersion !== HYRO_SAVED_SNAPSHOT_SCHEMA_VERSION) return unavailable("SNAPSHOT_VERSION_UNSUPPORTED");
    if (snapshot.dataSource !== HYRO_SAVED_SNAPSHOT_DATA_SOURCE) return unavailable("SNAPSHOT_SOURCE_REJECTED");
    if (snapshot.notLiveObservation !== true) return unavailable("SNAPSHOT_NOT_LIVE_REJECTED");
    if (snapshot.provider !== HYRO_SAVED_SNAPSHOT_PROVIDER) return unavailable("SNAPSHOT_PROVIDER_MISMATCH");

    const observedAtUtc = timestamp(snapshot.observedAtUtc);
    if (!observedAtUtc) return unavailable("SNAPSHOT_TIMESTAMP_INVALID");

    if (!isObject(snapshot.accountContext) || snapshot.accountContext.identityVerified !== true) {
        return unavailable("SNAPSHOT_TARGET_UNVERIFIED");
    }
    const accountContext = snapshot.accountContext;

    const stageMetrics = isObject(snapshot.stageMetrics) ? snapshot.stageMetrics : null;
    const equity = safeMetric(stageMetrics?.equity);
    const currentLoss = safeMetric(stageMetrics?.currentLoss);
    if (!stageMetrics || stageMetrics.available !== true || !equity || !currentLoss) {
        return unavailable("SNAPSHOT_METRICS_UNAVAILABLE");
    }

    const marketSelection = isObject(snapshot.marketSelection) ? snapshot.marketSelection : null;
    if (
        !marketSelection
        || marketSelection.selectedSymbol !== null
        || marketSelection.orderAuthority !== false
        || marketSelection.executionAuthority !== "NONE"
    ) {
        return unavailable("SNAPSHOT_EXECUTION_AUTHORITY_REJECTED");
    }

    const safety = isObject(snapshot.safety) ? snapshot.safety : null;
    if (!safety || safety.orderAuthority !== false || safety.executionAuthority !== "NONE") {
        return unavailable("SNAPSHOT_EXECUTION_AUTHORITY_REJECTED");
    }

    const freshness = isObject(snapshot.freshness) ? snapshot.freshness : {};
    const completeness = isObject(snapshot.completeness) ? snapshot.completeness : {};
    const reasons = reasonList(marketSelection.reasons);

    return Object.freeze({
        availability: "AVAILABLE",
        schemaVersion: HYRO_SAVED_SNAPSHOT_SCHEMA_VERSION,
        dataSource: HYRO_SAVED_SNAPSHOT_DATA_SOURCE,
        notLiveObservation: true,
        provider: HYRO_SAVED_SNAPSHOT_PROVIDER,
        providerLabel: text(snapshot.providerLabel, "HyroTrader"),
        observedAtUtc,
        snapshotSha256: text(snapshot.snapshotSha256, null),
        accountContext: Object.freeze({
            accountId: sanitizedAccountId(accountContext.accountId),
            accountType: text(accountContext.accountType),
            accountScope: text(accountContext.accountScope),
            propProgram: text(accountContext.propProgram),
            propPhase: text(accountContext.propPhase),
            challengeStatus: text(accountContext.challengeStatus),
            stageType: text(accountContext.stageType),
            stagePresent: accountContext.stagePresent === true,
            executionMode: text(accountContext.executionMode),
            executionVenue: text(accountContext.executionVenue),
            officialReadVenue: text(accountContext.officialReadVenue),
            identityVerified: true,
        }),
        freshness: Object.freeze({
            className: text(freshness.className, "HISTORICAL_SNAPSHOT"),
            status: text(freshness.status, "UNKNOWN"),
            notLiveObservation: true,
            ageSeconds: integerOrNull(freshness.ageSeconds),
            stale: freshness.stale === true,
        }),
        stageMetrics: Object.freeze({
            available: true,
            authority: text(stageMetrics.authority, "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL"),
            equity,
            currentLoss,
            violations: integerOrNull(stageMetrics.violations),
            positionsCount: integerOrNull(stageMetrics.positionsCount),
            openOrdersCount: integerOrNull(stageMetrics.openOrdersCount),
        }),
        completeness: Object.freeze({
            account: completeness.account === true,
            positions: text(completeness.positions),
            positionsPages: integerOrNull(completeness.positionsPages),
            openOrders: text(completeness.openOrders),
            openOrdersPages: integerOrNull(completeness.openOrdersPages),
            conditionalOpenOrders: text(completeness.conditionalOpenOrders),
            conditionalOpenOrdersSource: text(completeness.conditionalOpenOrdersSource),
            flatClaim: text(completeness.flatClaim),
            universe: text(completeness.universe),
            universeStatus: text(completeness.universeStatus),
            universeInstrumentCount: integerOrNull(completeness.universeInstrumentCount),
            universeAccountVerified: completeness.universeAccountVerified === true,
            accountInstrumentAuthority: text(completeness.accountInstrumentAuthority, "UNAVAILABLE"),
            propRuleAuthority: text(completeness.propRuleAuthority, "UNAVAILABLE"),
            marketDataAuthority: text(completeness.marketDataAuthority, "UNAVAILABLE"),
            instrumentMetadataAuthority: text(completeness.instrumentMetadataAuthority, "PARTIAL"),
        }),
        unavailableFields: Object.freeze(
            Array.isArray(snapshot.unavailableFields)
                ? snapshot.unavailableFields.filter((item) => typeof item === "string")
                : [],
        ),
        marketSelection: Object.freeze({
            status: text(marketSelection.status, "UNAVAILABLE"),
            selectionStatus: text(marketSelection.selectionStatus, "UNAVAILABLE"),
            stage: text(marketSelection.stage),
            selectedSymbol: null,
            universeCompleteness: text(marketSelection.universeCompleteness),
            universeStatus: text(marketSelection.universeStatus),
            universeInstrumentCount: integerOrNull(marketSelection.universeInstrumentCount),
            universeCountIsVerifiedEmpty: false,
            accountInstrumentAuthority: text(marketSelection.accountInstrumentAuthority, "UNAVAILABLE"),
            accountInstrumentReasons: Object.freeze(reasonList(marketSelection.accountInstrumentReasons)),
            propRuleAuthority: text(marketSelection.propRuleAuthority, "UNAVAILABLE"),
            propRuleReason: text(marketSelection.propRuleReason, "PROP_RULE_AUTHORITY_UNAVAILABLE"),
            marketDataSource: text(marketSelection.marketDataSource),
            marketDataAvailable: marketSelection.marketDataAvailable === true,
            marketDataAuthority: text(marketSelection.marketDataAuthority, "UNAVAILABLE"),
            marketDataReason: text(marketSelection.marketDataReason, "MARKET_DATA_SOURCE_UNAVAILABLE"),
            marketDataCompatibility: text(marketSelection.marketDataCompatibility),
            liquidityStatus: text(marketSelection.liquidityStatus, "NOT_EVALUATED"),
            mmEntryLocked: marketSelection.mmEntryLocked === true,
            orderAuthority: false,
            executionAuthority: "NONE",
            requiresExecutionTimeRevalidation: true,
            fallbackApplied: marketSelection.fallbackApplied === true,
            microEdgeStatus: text(marketSelection.microEdgeStatus, "UNAVAILABLE"),
            microEdgeOrderSent: false,
            reasons: Object.freeze(reasons),
        }),
        safety: Object.freeze({
            orderAuthority: false,
            executionAuthority: "NONE",
            mutationCallCount: 0,
            orderCallCount: 0,
            productionImpact: "NONE",
            notLiveObservation: true,
        }),
    });
}

export function formatSnapshotValue(metric) {
    if (!metric || typeof metric !== "object" || typeof metric.value !== "string") return "未確認";
    const currency = metric.currency && metric.currency !== "UNKNOWN" ? metric.currency : null;
    // Never invent a currency: the source contract must provide it. When the
    // currency is unknown, omit the unit and state that explicitly.
    return currency ? `${metric.value} ${currency}` : `${metric.value} (CURRENCY UNKNOWN)`;
}

export function snapshotToAmsStatus(model) {
    if (!model || model.availability !== "AVAILABLE") return null;
    const selection = model.marketSelection;
    return {
        availability: HYRO_SAVED_SNAPSHOT_DATA_SOURCE,
        selectionMode: "UNAVAILABLE",
        activeSymbol: null,
        requestedSymbol: null,
        autoRuntime: {
            mode: "MANUAL",
            runtimeState: selection.status,
            status: selection.status,
            reasonCodes: [...selection.reasons],
        },
        providerSelection: {
            provider: model.provider,
            dataSource: model.dataSource,
            notLiveObservation: true,
            observedAtUtc: model.observedAtUtc,
            stage: selection.stage,
            status: selection.status,
            selectedSymbol: null,
            completeness: selection.universeCompleteness,
            orderAuthority: false,
            executionAuthority: "NONE",
            reasonCodes: [...selection.reasons],
            universeCompleteness: selection.universeCompleteness,
            universeStatus: selection.universeStatus,
            universeInstrumentCount: selection.universeInstrumentCount,
            universeCountIsVerifiedEmpty: selection.universeCountIsVerifiedEmpty === true,
            accountScope: model.accountContext.accountScope,
            propPhase: model.accountContext.propPhase,
            stageType: model.accountContext.stageType,
            challengeStatus: model.accountContext.challengeStatus,
            executionVenue: model.accountContext.executionVenue,
            officialReadVenue: model.accountContext.officialReadVenue,
            snapshotSha256: model.snapshotSha256,
            freshnessStatus: model.freshness.status,
            freshnessAgeSeconds: model.freshness.ageSeconds,
            accountInstrumentAuthority: selection.accountInstrumentAuthority,
            propRuleAuthority: selection.propRuleAuthority,
            marketDataSource: selection.marketDataSource,
            marketDataAvailable: selection.marketDataAvailable,
            marketDataAuthority: selection.marketDataAuthority,
            liquidityStatus: selection.liquidityStatus,
            mmEntryLocked: selection.mmEntryLocked,
            requiresExecutionTimeRevalidation: true,
        },
        scanner: { status: "UNAVAILABLE" },
        ranking: { status: "UNAVAILABLE" },
        topCandidate: {},
        capitalEligibility: { status: "UNAVAILABLE" },
        executionEligibility: {
            availability: "UNAVAILABLE",
            status: selection.status,
            marketStatus: "UNAVAILABLE",
            selectedSymbol: null,
            orderAuthority: false,
            reasonCodes: [...selection.reasons],
            candidates: [],
            selectedCandidate: {},
        },
        switch: { state: "UNAVAILABLE", reasonCodes: [...selection.reasons] },
        reasons: [...selection.reasons],
        freshness: { universe: "UNKNOWN", scanner: "UNKNOWN", ranking: "UNKNOWN", mm: "UNKNOWN" },
    };
}
