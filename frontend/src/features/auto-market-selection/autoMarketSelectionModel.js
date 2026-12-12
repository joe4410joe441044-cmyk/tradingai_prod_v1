import {
    AVAILABLE_LABELS,
    bilingualBoolean,
    displayOrDash,
    displayOrUnavailable,
    formatCapital,
    formatCount,
    formatMoney,
    formatPercent,
    formatQuantity,
    formatScore,
    formatSignedDelta,
    isPresent,
    roundDecimalString,
    SUFFICIENT_LABELS,
    YES_NO_LABELS,
} from "./amsFormatting.js";

// Single import surface for the card: the presentation helpers are re-exported
// here so the component has exactly one module dependency.
export {
    AVAILABLE_LABELS,
    bilingualBoolean,
    displayOrDash,
    displayOrUnavailable,
    formatCapital,
    formatCount,
    formatMoney,
    formatPercent,
    formatQuantity,
    formatScore,
    formatSignedDelta,
    isPresent,
    roundDecimalString,
    SUFFICIENT_LABELS,
    YES_NO_LABELS,
};

const present = (value) => value !== null && value !== undefined && value !== "";

export const displayAmsValue = (value) => present(value) ? String(value) : "—";

const EMPTY_AUTO_RUNTIME = {
    mode: "MANUAL", runtimeState: "STOPPED", status: "IDLE",
    reasonCodes: [], lastCycleStatus: null, lastCycleId: null,
};

const EMPTY_EXECUTION_ELIGIBILITY = {
    availability: "UNAVAILABLE", status: "UNAVAILABLE",
    marketStatus: "UNAVAILABLE", marketTopSymbol: null, selectedSymbol: null,
    fallbackApplied: false, marketEligibleCount: null, marketRejectedCount: null,
    executionEligibleCount: null, executionRejectedCount: null,
    capitalEligibleCount: null, capitalRejectedCount: null,
    equity: null, availableCapital: null, riskPercent: null,
    stopLossPercent: null, effectiveLeverage: null, riskBudget: null,
    selectedCandidate: {}, candidates: [], reasonCodes: [],
    orderAuthority: false, readOnly: true,
};

const uniqueReasons = (values) => values.filter((value, index, list) => value && list.indexOf(value) === index);

// ---------------------------------------------------------------------------
// Work FF-03 — explainable selection, comparison, universe, history
// ---------------------------------------------------------------------------

const asObject = (value) => (value && typeof value === "object" && !Array.isArray(value) ? value : null);
const asArray = (value) => (Array.isArray(value) ? value : []);

export const EXPLANATION_SUBJECT_LABELS = Object.freeze({
    ACTIVE_SELECTED_INSTRUMENT: { en: "ACTIVE SELECTED INSTRUMENT", ja: "現在の選定銘柄" },
    TOP_CANDIDATE_PREVIEW: { en: "TOP CANDIDATE PREVIEW", ja: "最有力候補（プレビュー）" },
    CURRENT_EVALUATED_CANDIDATE: { en: "CURRENT EVALUATED CANDIDATE", ja: "評価中の候補" },
    REJECTED_CANDIDATE: { en: "REJECTED CANDIDATE", ja: "除外された候補" },
    PREVIOUS_SELECTED_INSTRUMENT: { en: "PREVIOUS SELECTED INSTRUMENT", ja: "前回の選定銘柄" },
    MARKET_VIEW_INSTRUMENT: { en: "MARKET VIEW INSTRUMENT", ja: "マーケットビュー銘柄" },
    NO_ACTIVE_SELECTION: { en: "NO ACTIVE SELECTION", ja: "有効な選定なし" },
});

export const explanationSubjectLabel = (subject) => {
    const entry = EXPLANATION_SUBJECT_LABELS[String(subject || "").toUpperCase()];
    return entry ? `${entry.en} / ${entry.ja}` : "UNAVAILABLE";
};

const COMPONENT_LABELS = Object.freeze({
    ranking_score: { en: "RANKING SCORE", ja: "ランキングスコア" },
    market_score_rank: { en: "MARKET SCORE RANK", ja: "市場スコア順位" },
    rawSpreadPercent: { en: "SPREAD %", ja: "スプレッド%" },
    spreadScore: { en: "SPREAD SCORE", ja: "スプレッドスコア" },
    liquidityScore: { en: "LIQUIDITY SCORE", ja: "流動性スコア" },
    activityScore: { en: "ACTIVITY SCORE", ja: "活動スコア" },
    rawTopBookLiquidity: { en: "TOP-BOOK LIQUIDITY", ja: "板情報流動性" },
    market_eligible: { en: "MARKET ELIGIBLE", ja: "市場適格" },
    execution_eligible: { en: "EXECUTION ELIGIBLE", ja: "実行適格" },
    availableCapital: { en: "AVAILABLE CAPITAL", ja: "利用可能資金" },
    riskBudget: { en: "RISK BUDGET", ja: "リスク予算" },
    remainingPositionCapacity: { en: "POSITION CAPACITY", ja: "建玉余力" },
    prop_entry_allowed: { en: "PROP ENTRY ALLOWED", ja: "PROPエントリー許可" },
});

const componentLabel = (component) => {
    const entry = COMPONENT_LABELS[component?.key];
    if (entry) return `${entry.en} / ${entry.ja}`;
    const declared = component?.label;
    if (declared && typeof declared === "object") {
        const en = declared.en || String(component?.key || "").toUpperCase();
        return declared.ja ? `${en} / ${declared.ja}` : en;
    }
    return String(component?.key || "UNKNOWN").toUpperCase();
};

// A value that was not produced by the engine stays "UNAVAILABLE" — never 0.
const componentValue = (component) => {
    if (!component || component.available === false) return "UNAVAILABLE";
    const value = component.value;
    if (value === null || value === undefined || value === "") return "UNAVAILABLE";
    return String(value);
};

export const normalizeSelectionExplanation = (value) => {
    const source = asObject(value);
    if (!source) return null;
    const structured = asObject(source.structured) || {};
    const diagnostics = asObject(source.diagnostics) || {};
    const levels = asObject(source.levels) || {};
    return {
        subject: String(source.subject || "NO_ACTIVE_SELECTION"),
        subjectLabel: explanationSubjectLabel(source.subject),
        subjectSymbol: present(source.subjectSymbol) ? String(source.subjectSymbol) : null,
        summary: present(source.summary) ? String(source.summary) : "UNAVAILABLE",
        // The Japanese sentence is the primary operator explanation; English is
        // kept as a secondary technical line.
        summaryJa: present(source.summaryJa)
            ? String(source.summaryJa)
            : (present(levels.summaryJa) ? String(levels.summaryJa) : null),
        blockingReasonCodes: asArray(source.blockingReasonCodes).map(String),
        status: present(structured.status) ? String(structured.status) : null,
        components: asArray(source.components).map((component) => ({
            key: String(component?.key || "unknown"),
            label: componentLabel(component),
            value: componentValue(component),
            available: component?.available === true,
            stage: present(component?.stage) ? String(component.stage) : null,
            provenance: present(component?.provenance) ? String(component.provenance) : null,
            reasonCodes: asArray(component?.reasonCodes).map(String),
            unit: present(component?.unit) ? String(component.unit) : null,
        })),
        stages: asArray(source.stages).map((stage) => ({
            stage: String(stage?.stage || "UNKNOWN"),
            outcome: String(stage?.outcome || "UNKNOWN"),
            detail: present(stage?.detail) ? String(stage.detail) : null,
            reasonCodes: asArray(stage?.reasonCodes).map(String),
        })),
        checks: asArray(structured.eligibilityChecks).map((check) => ({
            check: String(check?.check || "UNKNOWN"),
            outcome: String(check?.outcome || "UNKNOWN"),
            detail: present(check?.detail) ? String(check.detail) : null,
        })),
        rejectionReasons: asArray(structured.rejectionReasons).map(String),
        blockingReasons: asArray(structured.blockingReasons).map(String),
        selectedSymbol: present(structured.selectedSymbol) ? String(structured.selectedSymbol) : null,
        rankingScore: present(structured.rankingScore) ? String(structured.rankingScore) : null,
        reasonCodes: asArray(source.reasonCodes).map(String),
        evaluationId: present(source.evaluationId) ? String(source.evaluationId) : null,
        evaluatedAt: present(source.evaluatedAt) ? String(source.evaluatedAt) : null,
        deterministic: source.deterministic === true,
        llmRequired: source.llmRequired === true,
        orderAuthority: source.orderAuthority === true,
        diagnostics: {
            provider: present(diagnostics.provider) ? String(diagnostics.provider) : null,
            accountId: present(diagnostics.accountId) ? String(diagnostics.accountId) : null,
            stage: present(diagnostics.stage) ? String(diagnostics.stage) : null,
            universeRevision: present(diagnostics.universeRevision) ? String(diagnostics.universeRevision) : null,
            marketDataVenue: present(diagnostics.marketDataVenue) ? String(diagnostics.marketDataVenue) : null,
            marketDataStatus: present(diagnostics.marketDataStatus) ? String(diagnostics.marketDataStatus) : null,
            selectionMode: present(diagnostics.selectionMode) ? String(diagnostics.selectionMode) : null,
            microstructureEdge: present(diagnostics.microstructureEdge) ? String(diagnostics.microstructureEdge) : null,
            rankingCycleId: present(diagnostics.rankingProvenance?.cycleId) ? String(diagnostics.rankingProvenance.cycleId) : null,
            scannerCycleId: present(diagnostics.scannerProvenance?.cycleId) ? String(diagnostics.scannerProvenance.cycleId) : null,
        },
    };
};

const selectionStatusLabel = (status) => {
    switch (String(status || "").toUpperCase()) {
        case "SELECTED": return "SELECTED / 選定";
        case "FALLBACK_SELECTED": return "FALLBACK SELECTED / 次候補採用";
        case "MARKET_TOP": return "MARKET TOP / 市場最上位";
        case "EXECUTION_ELIGIBLE": return "EXECUTABLE / 実行適格";
        case "EXECUTION_INELIGIBLE": return "NOT EXECUTABLE / 実行不可";
        case "MARKET_INELIGIBLE": return "MARKET INELIGIBLE / 市場不適格";
        default: return "NOT EVALUATED / 未評価";
    }
};

const normalizeComparisonRow = (row) => ({
    rank: row?.rank ?? null,
    symbol: present(row?.symbol) ? String(row.symbol) : "UNAVAILABLE",
    // The ranking projection has carried both names; neither may be dropped.
    score: present(row?.score)
        ? String(row.score)
        : (present(row?.rankingScore) ? String(row.rankingScore) : "UNAVAILABLE"),
    scoreDifference: present(row?.scoreDifference) ? String(row.scoreDifference) : "UNAVAILABLE",
    marketEligible: row?.marketEligible ?? null,
    executionEligible: row?.executionEligible ?? null,
    status: String(row?.selectionStatus || "UNEVALUATED"),
    statusLabel: selectionStatusLabel(row?.selectionStatus),
    reasonCodes: asArray(row?.reasonCodes).map(String),
    isSelected: row?.isSelected === true,
    isMarketTop: row?.isMarketTop === true,
    isFallback: row?.isFallback === true,
    isReference: row?.isReference === true,
    isCommitted: row?.isCommitted === true,
});

export const normalizeCandidateComparison = (value) => {
    const source = asObject(value);
    if (!source) return null;
    const similar = asObject(source.similarMarkets) || {};
    return {
        anchorSymbol: present(source.anchorSymbol) ? String(source.anchorSymbol) : null,
        anchorRole: present(source.anchorRole) ? String(source.anchorRole) : "NONE",
        rows: asArray(source.rows).map(normalizeComparisonRow),
        fallbackCandidates: asArray(source.fallbackCandidates).map(normalizeComparisonRow),
        totalCandidates: source.totalCandidates ?? null,
        returned: source.returned ?? null,
        truncated: source.truncated === true,
        limit: source.limit ?? null,
        reasonCodes: asArray(source.reasonCodes).map(String),
        similarMarkets: {
            status: String(similar.status || "UNAVAILABLE"),
            method: present(similar.method) ? String(similar.method) : null,
            observations: similar.observations ?? null,
            minimumObservations: similar.minimumObservations ?? null,
            windowSeconds: similar.windowSeconds ?? null,
            evidenceScope: present(similar.evidenceScope) ? String(similar.evidenceScope) : null,
            reasonCodes: asArray(similar.reasonCodes).map(String),
            correlationAvailable: similar.correlationAvailable === true,
            featureNames: asArray(similar.featureNames).map(String),
            missingFeatures: asArray(similar.missingFeatures).map(String),
            normalization: present(similar.normalization) ? String(similar.normalization) : null,
            maximumDistance: present(similar.maximumDistance) ? String(similar.maximumDistance) : null,
            matchedCount: similar.matchedCount ?? null,
            items: asArray(similar.items).map((item) => ({
                symbol: present(item?.symbol) ? String(item.symbol) : "UNAVAILABLE",
                distance: present(item?.distance) ? String(item.distance) : "UNAVAILABLE",
                rank: item?.rank ?? null,
            })),
        },
        readOnly: source.readOnly === true,
        mutatesSelection: source.mutatesSelection === true,
        orderAuthority: source.orderAuthority === true,
    };
};

const HISTORY_KIND_LABELS = Object.freeze({
    SELECTION: "SELECTION / 選定",
    SELECTION_CHANGE: "SELECTION CHANGE / 選定変更",
    NO_SELECTION: "NO SELECTION / 選定なし",
    PREVIEW: "PREVIEW / プレビュー",
});

export const normalizeSelectionHistory = (value) => {
    const source = asObject(value);
    if (!source) return null;
    return {
        events: asArray(source.events).map((event) => ({
            eventId: present(event?.eventId) ? String(event.eventId) : null,
            kind: String(event?.kind || "UNKNOWN"),
            kindLabel: HISTORY_KIND_LABELS[String(event?.kind || "").toUpperCase()] || "UNKNOWN",
            evaluatedAt: present(event?.evaluatedAt) ? String(event.evaluatedAt) : null,
            recordedAt: present(event?.recordedAt) ? String(event.recordedAt) : null,
            selectedSymbol: present(event?.selectedSymbol) ? String(event.selectedSymbol) : null,
            previousSymbol: present(event?.previousSymbol) ? String(event.previousSymbol) : null,
            changeReason: present(event?.changeReason) ? String(event.changeReason) : null,
            fallbackReason: present(event?.fallbackReason) ? String(event.fallbackReason) : null,
            noSelectionReason: present(event?.noSelectionReason) ? String(event.noSelectionReason) : null,
            selectionMode: present(event?.selectionMode) ? String(event.selectionMode) : null,
            reasonCodes: asArray(event?.reasonCodes).map(String),
        })),
        retention: asObject(source.retention),
        readOnly: source.readOnly === true,
    };
};

export const normalizeProviderUniverse = (value) => {
    const source = asObject(value);
    if (!source) return null;
    return {
        provider: present(source.provider) ? String(source.provider) : null,
        scope: present(source.scope) ? String(source.scope) : (present(source.completeness) ? String(source.completeness) : "UNKNOWN"),
        universeRevision: present(source.universeRevision) ? String(source.universeRevision) : null,
        instrumentCount: source.instrumentCount ?? null,
        evaluatedInstrumentCount: source.evaluatedInstrumentCount ?? null,
        marketEligibleCount: source.marketEligibleCount ?? null,
        eligibleCandidateCount: source.eligibleCandidateCount ?? null,
        marketDataVenue: present(source.marketDataVenue) ? String(source.marketDataVenue) : null,
        marketDataStatus: present(source.marketDataStatus) ? String(source.marketDataStatus) : null,
        evaluatedAt: present(source.evaluatedAt) ? String(source.evaluatedAt) : null,
        assetClasses: asArray(source.assetClasses).map(String),
        source: present(source.source) ? String(source.source) : null,
    };
};

export const executionCountsAvailable = (execution) => {
    const availability = String(execution?.availability || "").toUpperCase();
    return availability === "AVAILABLE" && execution?.countsAvailable !== false;
};

export const executionCountLabel = (execution, value) => (
    executionCountsAvailable(execution) ? displayAmsValue(value) : "UNAVAILABLE"
);

export const executionCandidateListStatus = (execution) => {
    const availability = String(execution?.availability || "").toUpperCase();
    if (availability !== "AVAILABLE") return "UNAVAILABLE";
    const declared = String(execution?.candidateListStatus || "").toUpperCase();
    if (declared) return declared;
    return Array.isArray(execution?.candidates) && execution.candidates.length
        ? "AVAILABLE" : "EMPTY";
};

const normalizeExecutionEligibility = (execution) => {
    const source = execution && typeof execution === "object" ? execution : {};
    const availability = String(source.availability || "UNAVAILABLE").toUpperCase();
    const available = availability === "AVAILABLE";
    const countsAvailable = available && source.countsAvailable !== false;
    const candidates = Array.isArray(source.candidates) ? source.candidates : [];
    const count = (value) => countsAvailable ? (value ?? null) : null;
    return {
        ...EMPTY_EXECUTION_ELIGIBILITY,
        ...source,
        availability,
        countsAvailable,
        fallbackApplied: available ? (source.fallbackApplied ?? false) : null,
        evaluatedCount: count(source.evaluatedCount),
        zeroEvaluated: countsAvailable ? source.zeroEvaluated === true : false,
        marketEligibleCount: count(source.marketEligibleCount),
        marketRejectedCount: count(source.marketRejectedCount),
        executionEligibleCount: count(source.executionEligibleCount),
        executionRejectedCount: count(source.executionRejectedCount),
        capitalEligibleCount: count(source.capitalEligibleCount),
        capitalRejectedCount: count(source.capitalRejectedCount),
        candidateListStatus: executionCandidateListStatus({ ...source, candidates }),
        selectedCandidate: {
            ...(source.selectedCandidate || {}),
        },
        candidates,
    };
};

export function buildAutoMarketSelectionReasons(model) {
    // Work FF-03: an execution rejection code belongs to the candidate that was
    // rejected, not to a candidate that is execution eligible.  When the engine
    // has actually selected an executable symbol, the aggregated rejection
    // codes must not be presented as the selected instrument's current reason.
    const execution = model?.executionEligibility || {};
    const selectedSymbol = present(execution.selectedSymbol) ? String(execution.selectedSymbol) : null;
    const executionStatus = String(execution.status || "").toUpperCase();
    const hasSelectedCandidate = Boolean(selectedSymbol)
        && !["NO_EXECUTABLE_SYMBOL", "NO_ELIGIBLE_MARKET", "NO_RANKABLE_MARKET", "UNAVAILABLE"].includes(executionStatus);
    const executionReasons = uniqueReasons([...(execution.reasonCodes || [])]);
    const switchReasons = uniqueReasons([...(model?.switch?.reasonCodes || [])]);
    const providerReasons = uniqueReasons([...(model?.providerSelection?.reasonCodes || [])]);
    const snapshotReasons = uniqueReasons([...(model?.reasons || [])]);
    const current = uniqueReasons([
        ...switchReasons,
        ...(hasSelectedCandidate ? [] : executionReasons),
        ...providerReasons,
        ...snapshotReasons,
    ]).slice(0, 3);
    // Which domain the first current reason belongs to.  The card shows this so
    // an account/provider condition is never read as the selected market's
    // rejection reason.
    const firstReason = current[0] || null;
    const reasonScope = firstReason === null
        ? "NONE"
        : switchReasons.includes(firstReason)
            ? "SYMBOL_SWITCH"
            : providerReasons.includes(firstReason)
                ? "ACCOUNT_PROVIDER"
                : snapshotReasons.includes(firstReason)
                    ? "SELECTION"
                    : "EXECUTION";
    return {
        historical: uniqueReasons([...(model?.autoRuntime?.reasonCodes || [])]).slice(0, 3),
        current,
        reasonScope,
        // Explicitly scoped to rejected candidates; never mixed into `current`.
        rejectedCandidateReasons: hasSelectedCandidate ? executionReasons.slice(0, 5) : [],
        selectionSubject: hasSelectedCandidate ? selectedSymbol : null,
    };
}

const RESELECT_BLOCKED_SWITCH_STATES = new Set([
    "PREPARING", "SUBSCRIBING", "VALIDATING", "COMMITTING", "CLEANUP", "IN_PROGRESS",
]);

export function deriveReselectControl(status, overrides = {}) {
    const model = buildAutoMarketSelectionModel(status);
    // A read-only historical account cannot re-select for a structural reason
    // that the availability check would otherwise mask as a generic
    // SELECTION_UNAVAILABLE (R1-10: the control states its real reason).
    if (overrides.disabled && overrides.reason === "PROP_HISTORICAL_READ_ONLY") {
        return { disabled: true, reason: "PROP_HISTORICAL_READ_ONLY" };
    }
    if (model.availability !== "AVAILABLE") {
        return { disabled: true, reason: "SELECTION_UNAVAILABLE" };
    }
    if (model.selectionMode !== "AUTO") {
        return { disabled: true, reason: "NOT_AUTO_MODE" };
    }
    if (!model.activeSymbol) {
        return { disabled: true, reason: "NO_ACTIVE_SYMBOL" };
    }
    const switchState = String(model.switch?.state || "").toUpperCase();
    if (RESELECT_BLOCKED_SWITCH_STATES.has(switchState)) {
        return { disabled: true, reason: "RESELECT_IN_PROGRESS" };
    }
    if (overrides.disabled) {
        return { disabled: true, reason: overrides.reason || "RESELECT_UNAVAILABLE" };
    }
    return { disabled: false, reason: null };
}

export function deriveReselectBlocker(botStatus) {
    const positionOpen = botStatus?.position_active === true || Boolean(botStatus?.position);
    if (positionOpen) return { disabled: true, reason: "POSITION_OPEN" };
    if (botStatus?.pendingOrder === true) return { disabled: true, reason: "PENDING_ORDER" };
    const emergencyActive = botStatus?.emergencyStop === true
        || botStatus?.emergencyLocked === true
        || String(botStatus?.emergencyState || "").toUpperCase() === "LOCKED";
    if (emergencyActive) return { disabled: true, reason: "EMERGENCY_ACTIVE" };
    return { disabled: false, reason: null };
}

export function buildAutoMarketSelectionModel(status, requestedSymbol) {
    if (!status || typeof status !== "object") {
        return {
            availability: "UNAVAILABLE", selectionMode: "UNAVAILABLE",
            activeSymbol: null, requestedSymbol: requestedSymbol || null,
            autoRuntime: { ...EMPTY_AUTO_RUNTIME },
            scanner: { status: "UNAVAILABLE" }, ranking: { status: "UNAVAILABLE" },
            topCandidate: {}, capitalEligibility: { status: "UNAVAILABLE" },
            executionEligibility: normalizeExecutionEligibility(null),
            evaluationScope: {},
            switch: { state: "UNAVAILABLE", reasonCodes: [] }, reasons: [],
            providerSelection: null,
            selectionExplanation: null, candidateComparison: null,
            selectionHistory: null, providerUniverse: null,
            providerResolution: null, selectionExplanationSource: null,
            freshness: { universe: "UNKNOWN", scanner: "UNKNOWN", ranking: "UNKNOWN", mm: "UNKNOWN" },
            providerContext: null, evaluation: null,
        };
    }
    return {
        availability: status.availability || "AVAILABLE",
        selectionMode: status.selectionMode || "UNAVAILABLE",
        // Never fall back to requestedSymbol or topCandidate.
        activeSymbol: status.activeSymbol || null,
        requestedSymbol: requestedSymbol || status.requestedSymbol || null,
        autoRuntime: status.autoRuntime || { ...EMPTY_AUTO_RUNTIME },
        scanner: status.scanner || { status: "UNAVAILABLE" },
        ranking: status.ranking || { status: "UNAVAILABLE" },
        topCandidate: status.topCandidate || {},
        capitalEligibility: status.capitalEligibility || { status: "UNAVAILABLE" },
        executionEligibility: normalizeExecutionEligibility(
            status.executionEligibility,
        ),
        evaluationScope: status.evaluationScope
            || status.executionEligibility?.evaluationScope || {},
        switch: status.switch || { state: "UNAVAILABLE", reasonCodes: [] },
        reasons: Array.isArray(status.reasons) ? status.reasons : [],
        providerSelection: asObject(status.providerSelection),
        selectionExplanation: normalizeSelectionExplanation(status.selectionExplanation),
        candidateComparison: normalizeCandidateComparison(status.candidateComparison),
        selectionHistory: normalizeSelectionHistory(status.selectionHistory),
        providerUniverse: normalizeProviderUniverse(
            status.providerUniverse || status.providerSelection?.universe,
        ),
        providerResolution: asObject(
            status.providerResolution || status.providerSelection?.providerResolution,
        ),
        selectionExplanationSource: present(status.selectionExplanationSource)
            ? String(status.selectionExplanationSource) : null,
        freshness: status.freshness || {},
        providerContext: asObject(
            status.providerContext
            || status.providerSelection?.accountContext
            || (status.providerResolution && {
                ...status.providerResolution,
                accountContextKey: status.providerResolution.accountContextKey,
            })
        ),
        evaluation: asObject(status.evaluation),
    };
}

// ---------------------------------------------------------------------------
// Work FF-03-R1 — presentation selectors
//
// Ranking *proximity* (score order), *market similarity* (normalized feature
// distance) and *fallback candidacy* are three different concepts and are never
// merged into one list.
// ---------------------------------------------------------------------------

// Backend DEFAULT_NEIGHBOUR_LIMIT = 5 returns the reference plus four
// neighbours; this limit counts *neighbours*, so 4 keeps the two contracts
// aligned rather than off by one.
export const NEARBY_CANDIDATE_LIMIT = 4;

// Two evidence blocks produced by one evaluation can differ by ordinary stage
// latency.  Only a larger gap means the card would mix generations.
export const EVIDENCE_TIMESTAMP_TOLERANCE_MS = 2000;

export const ANCHOR_ROLE_LABELS = Object.freeze({
    COMMITTED_INSTRUMENT: { en: "COMMITTED INSTRUMENT", ja: "確定銘柄" },
    PREVIEW_CANDIDATE: { en: "PREVIEW CANDIDATE — NOT COMMITTED", ja: "プレビュー候補 — 未確定" },
    SELECTED: { en: "COMMITTED INSTRUMENT", ja: "確定銘柄" },
    FALLBACK_SELECTED: { en: "FALLBACK INSTRUMENT", ja: "次候補として確定" },
    MARKET_TOP: { en: "MARKET TOP — NOT COMMITTED", ja: "市場最上位 — 未確定" },
    NONE: { en: "NO REFERENCE", ja: "参照なし" },
});

export const anchorRoleLabel = (role) => {
    const entry = ANCHOR_ROLE_LABELS[String(role || "NONE").toUpperCase()];
    return entry ? `${entry.en} / ${entry.ja}` : "NO REFERENCE / 参照なし";
};

export const isCommittedAnchor = (role) => (
    ["COMMITTED_INSTRUMENT", "SELECTED", "FALLBACK_SELECTED"].includes(String(role || "").toUpperCase())
);

/**
 * Reference candidate plus neighbouring ranks, bounded to 4 neighbours.
 *
 * Rank 1 is the preferred reference. When the reference is not rank 1 the
 * comparison keeps up to two higher-ranked and two lower-ranked neighbours so
 * the operator always sees what beat it and what is closest behind it.
 */
export function buildNearbyCandidates(comparison, limit = NEARBY_CANDIDATE_LIMIT) {
    if (!comparison) return { reference: null, neighbours: [], total: 0, truncated: false };
    const rows = Array.isArray(comparison.rows) ? comparison.rows : [];
    const reference = rows.find((row) => row.isReference)
        || rows.find((row) => row.symbol === comparison.anchorSymbol)
        || rows.find((row) => row.rank === 1)
        || null;
    if (!reference) return { reference: null, neighbours: [], total: rows.length, truncated: false };
    const index = rows.indexOf(reference);
    const others = rows.filter((row) => row !== reference);
    const othersIndex = Math.max(0, Math.min(index, others.length));
    const before = others.slice(Math.max(0, othersIndex - 2), othersIndex);
    const after = others.slice(othersIndex, othersIndex + Math.max(0, limit - before.length));
    const neighbours = [...before, ...after].slice(0, limit);
    return {
        reference,
        neighbours,
        total: rows.length,
        truncated: Boolean(comparison.truncated),
    };
}

/**
 * Rejected-instrument summary.
 *
 * Hundreds of rejected instruments are never rendered as cards: the operator
 * gets the count plus an aggregated reason summary, and the individual list is
 * only materialised inside a nested collapsed section.
 */
export function summarizeRejections(model) {
    const comparison = model?.candidateComparison;
    const execution = model?.executionEligibility || {};
    const explanation = model?.selectionExplanation;
    const rows = Array.isArray(comparison?.rows) ? comparison.rows : [];
    const rejectedRows = rows.filter((row) => (
        row.marketEligible === false
        || row.executionEligible === false
        || row.status === "MARKET_INELIGIBLE"
        || row.status === "EXECUTION_INELIGIBLE"
    ));
    const counts = new Map();
    for (const row of rejectedRows) {
        for (const code of row.reasonCodes || []) {
            counts.set(code, (counts.get(code) || 0) + 1);
        }
    }
    const reasonSummary = [...counts.entries()]
        .sort((left, right) => right[1] - left[1] || left[0].localeCompare(right[0]))
        .map(([code, count]) => ({ code, count }));
    const declaredRejected = typeof execution.marketRejectedCount === "number"
        ? execution.marketRejectedCount
        : null;
    return {
        // The comparison is bounded, so the declared scanner total is the
        // authoritative count when it exists; otherwise the visible count.
        total: declaredRejected ?? rejectedRows.length,
        visible: rejectedRows.length,
        reasonSummary,
        reasonCodes: asArray(explanation?.rejectionReasons).map(String),
        items: rejectedRows,
        listTruncated: Boolean(comparison?.truncated),
    };
}

/**
 * Evidence generation consistency.
 *
 * Every fact on the card must belong to one evaluation. When the sources
 * disagree the card says so instead of presenting a false coherent result.
 */
export function evaluateEvidenceConsistency(model) {
    if (!model || model.availability !== "AVAILABLE") {
        return { consistent: null, generationId: null, evaluatedAt: null, sources: [], drift: [] };
    }
    const scope = model.evaluationScope || {};
    const explanation = model.selectionExplanation;
    const comparison = model.candidateComparison;
    const provider = model.providerSelection;
    const providerContext = model.providerContext;
    const sources = [
        { key: "SCANNER", evaluatedAt: scope.scannerEvaluatedAt ?? model.scanner?.evaluatedAt ?? null, cycleId: scope.scannerCycleId ?? null },
        { key: "RANKING", evaluatedAt: scope.rankingEvaluatedAt ?? model.ranking?.evaluatedAt ?? null, cycleId: scope.rankingCycleId ?? null },
        { key: "SELECTION", evaluatedAt: scope.evaluatedAt ?? provider?.evaluatedAt ?? null, cycleId: null },
        { key: "EXPLANATION", evaluatedAt: explanation?.evaluatedAt ?? null, cycleId: explanation?.evaluationId ?? null },
        { key: "COMPARISON", evaluatedAt: comparison?.evaluatedAt ?? null, cycleId: null },
        { key: "CAPITAL", evaluatedAt: model.capitalEligibility?.evaluatedAt ?? null, cycleId: null },
    ].filter((item) => present(item.evaluatedAt) || present(item.cycleId));
    const accountKeys = [
        providerContext?.accountContextKey,
        scope.accountContextKey,
        provider?.accountContext?.accountContextKey,
    ].filter((value) => present(value));
    const uniqueAccountKeys = [...new Set(accountKeys)];
    const timestamps = [...new Set(sources.map((item) => item.evaluatedAt).filter((value) => present(value)))];
    // R1-12: the sources are produced by separate stages of one evaluation, so
    // their timestamps never match to the microsecond.  Drift means a real
    // generation gap, not ordinary sub-second stage latency.
    const parsedTimes = timestamps.map((value) => Date.parse(value)).filter((value) => Number.isFinite(value));
    const drift = [];
    if (timestamps.length > 1) {
        if (parsedTimes.length === timestamps.length) {
            const span = Math.max(...parsedTimes) - Math.min(...parsedTimes);
            if (span > EVIDENCE_TIMESTAMP_TOLERANCE_MS) drift.push("EVALUATION_TIMESTAMP_DRIFT");
        } else {
            const cycleIds = [...new Set(sources.map((item) => item.cycleId).filter((value) => present(value)))];
            if (cycleIds.length > 1) drift.push("EVALUATION_TIMESTAMP_DRIFT");
        }
    }
    if (uniqueAccountKeys.length > 1) drift.push("ACCOUNT_CONTEXT_DRIFT");
    const generationId = explanation?.evaluationId
        || scope.auditEventId
        || (timestamps.length === 1 ? `GEN:${timestamps[0]}` : null);
    return {
        consistent: drift.length === 0 ? true : (sources.length <= 1 ? null : false),
        generationId: present(generationId) ? String(generationId) : null,
        evaluatedAt: timestamps.length === 1 ? timestamps[0] : (timestamps[0] || null),
        accountContextKey: uniqueAccountKeys.length === 1 ? uniqueAccountKeys[0] : null,
        sources,
        drift,
    };
}

// Japanese/English labels for account-context identity sources.
export const IDENTITY_SOURCE_LABELS = Object.freeze({
    REGISTRY: "REGISTERED ACCOUNT / 登録済み口座",
    PAPER_RUNTIME_CONTEXT: "PAPER RUNTIME ACCOUNT / ペーパー実行口座",
    RUNTIME_ACCOUNT_CONTEXT: "RUNTIME ACCOUNT / 実行中口座",
    UNAVAILABLE: "UNRESOLVED / 未解決",
});

// Work FF-03-R1 — bilingual selection-reason labels and the PROP unavailable
// explanation are re-exported here so the card keeps a single presentation
// import surface (the card test harness rewrites exactly this module path).
export {
    SELECTION_REASON_LABELS,
    describeReason,
    primaryReasonSentenceJa,
    reasonLabel,
    reasonSentenceJa,
} from "../market-selection/selectionReasonLabels.js";
export { buildPropUnavailableSummaryJa } from "../market-selection/propSelectionContext.js";
