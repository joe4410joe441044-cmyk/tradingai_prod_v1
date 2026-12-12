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
    return {
        subject: String(source.subject || "NO_ACTIVE_SELECTION"),
        subjectLabel: explanationSubjectLabel(source.subject),
        subjectSymbol: present(source.subjectSymbol) ? String(source.subjectSymbol) : null,
        summary: present(source.summary) ? String(source.summary) : "UNAVAILABLE",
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
    score: present(row?.score) ? String(row.score) : "UNAVAILABLE",
    scoreDifference: present(row?.scoreDifference) ? String(row.scoreDifference) : "UNAVAILABLE",
    marketEligible: row?.marketEligible ?? null,
    executionEligible: row?.executionEligible ?? null,
    status: String(row?.selectionStatus || "UNEVALUATED"),
    statusLabel: selectionStatusLabel(row?.selectionStatus),
    reasonCodes: asArray(row?.reasonCodes).map(String),
    isSelected: row?.isSelected === true,
    isMarketTop: row?.isMarketTop === true,
    isFallback: row?.isFallback === true,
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
    };
}
