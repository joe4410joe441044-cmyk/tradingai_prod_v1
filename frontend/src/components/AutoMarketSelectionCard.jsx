import { useState } from "react";

import {
    buildAutoMarketSelectionModel,
    buildAutoMarketSelectionReasons,
    deriveReselectControl,
    displayAmsValue,
    evaluateEvidenceConsistency,
    executionCandidateListStatus,
    executionCountLabel,
    buildNearbyCandidates,
    anchorRoleLabel,
    formatCapital,
    formatScore,
    formatSignedDelta,
    buildPropUnavailableSummaryJa,
    describeReason,
    reasonSentenceJa,
} from "../features/auto-market-selection/autoMarketSelectionModel.js";

const statusClass = (value) => {
    const status = String(value || "").toUpperCase();
    if (["FAILED", "BLOCKED", "STALE", "INELIGIBLE", "INSUFFICIENT", "NOT_EXECUTABLE"].includes(status)) return "status-danger";
    if (["UNAVAILABLE", "UNKNOWN", "IN_PROGRESS", "NO_ELIGIBLE_MARKET", "NO_RANKABLE_MARKET", "NO_EXECUTABLE_SYMBOL", "NOT_EVALUATED", "NO ACTIVE SYMBOL"].includes(status)) return "status-warning";
    if (["READY", "ELIGIBLE", "COMPLETED", "IDLE", "FRESH", "RANKED_CANDIDATES_AVAILABLE", "EXECUTABLE_CANDIDATE_AVAILABLE", "SUFFICIENT", "ALWAYS ON"].includes(status)) return "status-safe";
    return "";
};

// G6: bilingual fixed UI labels. ENGLISH / 日本語 — dynamic values and machine
// identifiers are never translated.
const bi = (english, japanese) => `${english} / ${japanese}`;

const FRESHNESS_LABELS = Object.freeze({
    universe: bi("UNIVERSE", "対象市場"),
    scanner: bi("SCANNER", "スキャナー"),
    ranking: bi("RANKING", "ランキング"),
    mm: "MM",
});

const present = (value) => value !== null && value !== undefined && value !== "";

// Never substitute zero for unknown capital values. A known zero stays a real
// zero with currency precision (R1-09) — never "0.0000000000000000001" and
// never the string "UNAVAILABLE" when the value is genuinely zero.
const capitalValue = (value) => (present(value) ? formatCapital(value) : "UNAVAILABLE");

// Execution eligibility must distinguish "not evaluated" from "unavailable".
const executionEvaluationLabel = (execution) => {
    const availability = String(execution?.availability || "").toUpperCase();
    const status = String(execution?.status || "").toUpperCase();
    if (status && status !== "UNAVAILABLE") return status;
    if (availability === "UNAVAILABLE") return "UNAVAILABLE";
    return "NOT_EVALUATED";
};

const evidenceMissing = (value) => value === null || value === undefined;

const buildPrimaryWarnings = ({ execution, capital, freshness, selected }) => {
    const warnings = [];
    const add = (tone, label, detail) => warnings.push({ tone, label, detail });
    if (execution.availability !== "AVAILABLE") {
        add("status-warning", bi("EXECUTION EVIDENCE", "実行証跡"), "UNAVAILABLE");
    }
    if (execution.orderAuthority === true) {
        add("status-danger", bi("ORDER AUTHORITY", "注文権限"), bi("UNEXPECTED CLAIM — REVIEW REQUIRED", "想定外の権限主張 — 要確認"));
    }
    // Keep the critical selection block reason visible even when every detail
    // disclosure is collapsed. The execution-eligibility value itself is shown
    // once in the primary grid and is not repeated here.
    const executionStatus = executionEvaluationLabel(execution);
    if (["INELIGIBLE", "NO_EXECUTABLE_SYMBOL", "NOT_EXECUTABLE"].includes(executionStatus)) {
        add("status-warning", bi("SELECTION BLOCK", "選定ブロック"), bi("NOT EXECUTABLE", "実行不可"));
    }
    if (String(capital.status || "").toUpperCase() === "BLOCKED") {
        add("status-danger", bi("GLOBAL MM STATUS", "グローバルMM状態"), bi("CAPITAL BLOCKED", "資金ブロック"));
    }
    const liquidity = String(selected.liquidityStatus || "").toUpperCase();
    if (["INSUFFICIENT", "NOT_EVALUATED"].includes(liquidity)) {
        add(liquidity === "INSUFFICIENT" ? "status-danger" : "status-warning",
            bi("LIQUIDITY STATUS", "流動性状態"), liquidity);
    }
    for (const [key, value] of Object.entries(freshness)) {
        if (String(value || "").toUpperCase() === "STALE") {
            add("status-danger", bi("STALE EVIDENCE", "証跡鮮度"), `${FRESHNESS_LABELS[key] ?? key.toUpperCase()}: STALE`);
        }
    }
    return warnings;
};

const Field = ({ label, value, className = "", wrap = false, title }) => (
    <div className={`ams-field${wrap ? " ams-field--wrap" : ""}`}>
        <span className="ams-field-label">{label}</span>
        <strong className={`ams-field-value ${className}`} title={title}>{displayAmsValue(value)}</strong>
    </div>
);

const PrimaryCard = ({ label, value, className = "", wide = false, testId, hint = null }) => (
    <div className={`ams-primary-card${wide ? " ams-primary-card--wide" : ""}`} data-testid={testId}>
        <span className="ams-primary-label">{label}</span>
        <strong className={`ams-primary-value ${className}`}>{displayAmsValue(value)}</strong>
        {hint && <span className="ams-primary-hint">{hint}</span>}
    </div>
);

// R1-10: one bounded candidate row, shared by the preview list, the "show all"
// disclosure and the nested rejected disclosure. Machine values stay verbatim.
const CandidateRow = ({ candidate }) => (
    <li className="ams-candidate">
        <div className="ams-candidate-head">
            <strong>{candidate.rank ?? "—"}. {displayAmsValue(candidate.symbol)}</strong>
            <span className={statusClass(candidate.executionEligible === true ? "ELIGIBLE" : candidate.executionEligible === false ? "INELIGIBLE" : "UNKNOWN")}>
                {candidate.executionEligible === true ? "EXECUTABLE" : candidate.executionEligible === false ? "NOT EXECUTABLE" : "NOT EVALUATED"}
            </span>
        </div>
        <div className="ams-candidate-meta">
            <span>{bi("MARKET", "市場")}: {candidate.marketEligible === true ? "ELIGIBLE" : candidate.marketEligible === false ? "INELIGIBLE" : "UNKNOWN"}</span>
            <span>{bi("MIN NOTIONAL", "最小取引額")}: {displayAmsValue(candidate.minimumOrderNotional)}</span>
            <span>{bi("REQUIRED MARGIN", "必要証拠金")}: {displayAmsValue(candidate.requiredMargin)}</span>
            <span>{bi("LIQUIDITY", "流動性")}: {displayAmsValue(candidate.liquidityStatus)}</span>
        </div>
        {candidate.rejectionReason && (
            <div className="ams-candidate-reason status-danger">{bi("REJECTED", "除外")}: {candidate.rejectionReason}</div>
        )}
    </li>
);

// The default view never renders hundreds of candidate cards (R1-10).
const CANDIDATE_PREVIEW_LIMIT = 8;

const isRejectedCandidate = (candidate) => present(candidate?.rejectionReason)
    || candidate?.executionEligible === false;

const Accordion = ({ id, label, testId, expanded, onToggle, children }) => (
    <div className={`ams-accordion${expanded ? " ams-accordion--open" : ""}`}>
        <h3 className="ams-accordion-heading">
            <button
                type="button"
                id={`${id}-toggle`}
                className="ams-accordion-toggle"
                aria-expanded={expanded}
                aria-controls={id}
                data-testid={testId}
                onClick={onToggle}
            >
                <span className="ams-disclosure-icon" aria-hidden="true">{expanded ? "▴" : "▾"}</span>
                <span>{label}</span>
            </button>
        </h3>
        {expanded && (
            <div id={id} className="ams-accordion-panel" role="region" aria-labelledby={`${id}-toggle`} data-testid={`${testId}-panel`}>
                {children}
            </div>
        )}
    </div>
);

export default function AutoMarketSelectionCard({
    status, requestedSymbol, collapsible = false, accountContextLabel = null,
    onReselect, reselectDisabled = false, reselectBusy = false, reselectReason = null,
}) {
    const [capitalExpanded, setCapitalExpanded] = useState(false);
    const [rankingExpanded, setRankingExpanded] = useState(false);
    const [reasonExpanded, setReasonExpanded] = useState(false);
    const [historyExpanded, setHistoryExpanded] = useState(false);
    const [providerExpanded, setProviderExpanded] = useState(false);
    const [diagnosticsExpanded, setDiagnosticsExpanded] = useState(false);
    const model = buildAutoMarketSelectionModel(status, requestedSymbol);
    const top = model.topCandidate;
    const capital = model.capitalEligibility;
    const execution = model.executionEligibility;
    const selectedExecution = execution.selectedCandidate || {};
    const switching = model.switch;
    const autoRuntime = model.autoRuntime;
    const provider = model.providerSelection;
    const savedSnapshot = provider?.dataSource === "SAVED_SNAPSHOT" && provider?.notLiveObservation === true;
    const providerUniverse = provider?.universeCompleteness ?? provider?.completeness;
    const providerSelected = provider && provider.selectedSymbol === null
        ? "NO_EXECUTABLE_SYMBOL" : provider?.selectedSymbol;
    const providerMarketData = provider
        ? `${displayAmsValue(provider.marketDataSource)}${provider.marketDataAvailable === true ? "" : " / UNAVAILABLE"}`
        : null;
    const { historical: lastCycleReasons, current: currentReasons, rejectedCandidateReasons = [], selectionSubject, reasonScope } = buildAutoMarketSelectionReasons(model);
    const reselect = deriveReselectControl(status, {
        disabled: reselectDisabled,
        reason: reselectReason,
    });
    const reselectBlocked = reselect.disabled || reselectBusy;
    const reselectLabel = reselectBusy ? "↻ RESELECTING…" : "↻ SKIP / RESELECT";
    const reselectJapanese = reselectBusy ? "再選定中…" : "スキップ / 再選定";
    const reselectTitle = reselectBlocked ? (reselect.reason || "RESELECT_UNAVAILABLE") : "SKIP / RESELECT";

    const executionEvaluation = executionEvaluationLabel(execution);
    const statusBadge = model.availability === "AVAILABLE"
        ? (autoRuntime.runtimeState || "UNKNOWN")
        : "UNAVAILABLE";
    const primaryExecution = executionEvaluation === "NOT_EVALUATED" || executionEvaluation === "UNAVAILABLE"
        ? executionEvaluation
        : execution.status;
    const activeSymbolLabel = savedSnapshot
        ? (providerSelected || "NO_EXECUTABLE_SYMBOL")
        : (model.activeSymbol || "NO ACTIVE SYMBOL");
    const symbolLabel = savedSnapshot
        ? bi("SELECTED SYMBOL", "選定銘柄")
        : bi("ACTIVE SYMBOL", "現在銘柄");
    const topCandidateLabel = top.symbol || "UNAVAILABLE";
    // The top candidate is only meaningful when it exists and differs from the
    // active symbol. Do not show an unavailable or duplicate PREVIEW card.
    const showTopCandidate = present(top.symbol) && top.symbol !== activeSymbolLabel && !savedSnapshot;
    const availableCapital = execution.availableCapital ?? capital.availableCapital;
    const riskBudget = execution.riskBudget ?? capital.riskBudget;
    const selectionModeLabel = String(model.selectionMode || autoRuntime.mode || "").toUpperCase();
    // R1-05 / R1-06: "no blocking reason" must not read like missing evidence.
    // When nothing is blocking but no instrument is committed, the reason is the
    // selection mode itself: MANUAL requires an explicit operator commit.
    // R1-05: only the runtime active symbol is committed; a provider-selected
    // preview candidate is not a commitment.
    const hasCommittedSelection = present(model.activeSymbol);
    const awaitingManualCommit = !savedSnapshot
        && model.availability === "AVAILABLE"
        && !hasCommittedSelection
        && selectionModeLabel === "MANUAL";
    const primaryReasonCode = currentReasons[0] || (awaitingManualCommit ? "AWAITING_OPERATOR_COMMIT_MANUAL_MODE" : null);
    const currentReason = primaryReasonCode
        ? describeReason(primaryReasonCode)
        : (savedSnapshot || model.availability !== "AVAILABLE"
            ? bi("REASON EVIDENCE UNAVAILABLE", "理由の証跡がありません")
            : bi("NO BLOCKING REASON RECORDED", "阻害理由の記録なし"));
    const currentReasonSentenceJa = primaryReasonCode
        ? reasonSentenceJa(primaryReasonCode)
        : null;
    // R1-11: a PROP account with no live evidence still gets a deterministic
    // Japanese explanation assembled from its real blocking codes.
    const isPropAccount = String(model.providerSelection?.accountType || model.providerContext?.accountType || "").toUpperCase() === "PROP";
    const propUnavailableJa = (isPropAccount && model.availability !== "AVAILABLE")
        ? buildPropUnavailableSummaryJa(
            model.providerSelection?.blockingReasonCodes || model.reasons || [],
            model.providerSelection?.providerDisplayName || "HyroTrader",
        )
        : null;
    const fallbackSummaryJa = propUnavailableJa
        || (awaitingManualCommit ? currentReasonSentenceJa : null);
    // The blocking codes as reported for this account context, in evidence order.
    const blockingReasonCodes = [...new Set([
        ...(model.providerSelection?.blockingReasonCodes || []),
        ...(model.reasons || []),
        ...(primaryReasonCode ? [primaryReasonCode] : []),
    ].filter(Boolean))];
    const REASON_SCOPE_LABELS = {
        ACCOUNT_PROVIDER: bi("ACCOUNT / PROVIDER", "口座・プロバイダー"),
        SYMBOL_SWITCH: bi("SYMBOL SWITCH", "銘柄切替"),
        SELECTION: bi("SELECTION", "選定"),
        EXECUTION: bi("EXECUTION", "実行"),
    };
    const currentReasonHint = [
        selectionSubject
            ? `${bi("SUBJECT", "対象")}: ${selectionSubject}`
            : `${bi("SUBJECT", "対象")}: ${bi("NO ACTIVE SELECTION", "有効な選定なし")}`,
        reasonScope && reasonScope !== "NONE" ? `${bi("SCOPE", "範囲")}: ${REASON_SCOPE_LABELS[reasonScope] || reasonScope}` : null,
    ].filter(Boolean).join(" · ");
    const warnings = buildPrimaryWarnings({
        execution, capital, freshness: model.freshness || {}, selected: selectedExecution,
    });
    const missingEvidence = [
        ["minimumOrderNotional", selectedExecution.minimumOrderNotional],
        ["requiredMargin", selectedExecution.requiredMargin],
        ["estimatedLoss", selectedExecution.estimatedLoss],
        ["liquidityStatus", selectedExecution.liquidityStatus],
        ["availableCapital", availableCapital],
        ["riskBudget", riskBudget],
    ].filter(([, value]) => evidenceMissing(value)).map(([key]) => key);
    const candidates = Array.isArray(execution.candidates) ? execution.candidates : [];
    const candidateListStatus = executionCandidateListStatus(execution);
    // R1-10: ranked candidates stay visible first, rejected instruments move into
    // a nested disclosure with a count and a reason summary before the details.
    const eligibleCandidates = candidates.filter((candidate) => !isRejectedCandidate(candidate));
    const rejectedCandidates = candidates.filter(isRejectedCandidate);
    const rejectedReasonSummary = [...new Set(rejectedCandidates
        .map((candidate) => candidate.rejectionReason)
        .filter((reason) => present(reason)))].join(" · ");
    const evaluationScope = execution.evaluationScope || model.evaluationScope || {};
    const accountContext = evaluationScope.accountContext
        || capital.inputAuthority || capital.capitalSource || null;
    // R1-05: only the runtime active symbol is a committed instrument.
    // providerSelection.selectedSymbol / executionEligibility.selectedSymbol are
    // engine candidates and must never be promoted to "active".
    const committedSymbol = model.activeSymbol || null;
    const fallbackLabel = execution.fallbackApplied === true
        ? "YES"
        : execution.fallbackApplied === false ? "NO" : "UNAVAILABLE";
    const countLabel = (value) => executionCountLabel(execution, value);

    // Work FF-03 — explainable selection surfaces (all evidence-derived).
    const explanation = model.selectionExplanation;
    const comparison = model.candidateComparison;
    const selectionHistory = model.selectionHistory;
    const universeSummary = model.providerUniverse;
    const explanationSummary = explanation?.summary || null;
    // R1-06: the primary explanatory sentence is Japanese and evidence-derived;
    // the English sentence stays available as the secondary line.
    const explanationSummaryJa = explanation?.summaryJa || null;
    const explanationSummaryEn = explanationSummary && explanationSummary !== explanationSummaryJa
        ? explanationSummary : null;
    const explanationSubject = explanation?.subjectLabel || null;
    // R1-10: the provider name follows the resolved account context supplied by
    // the backend.  It is never assumed from the account type, so a future PROP
    // provider is displayed as itself and not as "HyroTrader".
    const providerDisplayName = present(provider?.providerDisplayName)
        ? String(provider.providerDisplayName)
        : (present(provider?.provider) ? String(provider.provider) : null);
    const providerAccountType = present(provider?.accountType)
        ? String(provider.accountType)
        : (present(model.providerContext?.accountType) ? String(model.providerContext.accountType) : null);
    const providerScope = present(provider?.stage) ? String(provider.stage) : null;
    const providerContextLine = accountContextLabel || (providerDisplayName
        ? [
            `${bi("PROVIDER", "プロバイダー")}: ${providerDisplayName}`,
            providerAccountType ? `${bi("ACCOUNT", "口座")}: ${providerAccountType}` : null,
            providerScope ? `${bi("SCOPE", "範囲")}: ${providerScope}` : null,
        ].filter(Boolean).join(" · ")
        : null);
    const comparisonRows = comparison?.rows || [];
    // R1-07/R1-10: the operator compares the reference candidate with at most
    // four neighbours without expanding anything.  The reference is always
    // included even when it is not rank 1 (higher-ranked and lower-ranked
    // neighbours are kept), and the detailed table with reason codes plus the
    // truncated-count evidence stays in the RANKING section.
    const nearby = buildNearbyCandidates(comparison, 4);
    const compactNearbyRows = nearby.reference
        ? [nearby.reference, ...nearby.neighbours]
        : comparisonRows.slice(0, 5);
    const nearbyAnchorLabel = nearby.reference
        ? anchorRoleLabel(comparison?.anchorRole)
        : null;
    const similarMarkets = comparison?.similarMarkets || null;
    const fallbackCandidates = comparison?.fallbackCandidates || [];
    // R1-12: every presented fact must belong to one evaluation generation. The
    // card reports drift instead of presenting a false coherent result.
    const evidenceConsistency = evaluateEvidenceConsistency(model);
    const consistencyDrift = evidenceConsistency.drift || [];
    const historyEvents = selectionHistory?.events || [];
    const universeCountLabel = (value) => (present(value) ? String(value) : "UNAVAILABLE");

    return (
        <section
            className={`panel-card ams-card${collapsible ? " ams-card--collapsible" : ""}`}
            aria-labelledby="ams-card-title"
            data-testid="auto-market-selection-card"
        >
            <div className="ams-card-header">
                <span className="ams-card-heading">
                    <span id="ams-card-title" className="governance-card-title">{bi("AUTO MARKET SELECTION", "自動市場選定")}</span>
                    {providerContextLine && (
                        <span className="ams-account-context" data-testid="ams-account-context">{providerContextLine}</span>
                    )}
                </span>
                <span className="ams-card-header-status">
                    {savedSnapshot && (
                        <span className="ams-read-status ams-read-status--snapshot" data-testid="ams-saved-snapshot-badge">
                            SAVED_SNAPSHOT · NOT LIVE
                        </span>
                    )}
                    <span className={`ams-read-status ${statusClass(statusBadge)}`} data-testid="auto-market-selection-status-badge">
                        {displayAmsValue(statusBadge)}
                    </span>
                </span>
            </div>

            {/* SELECTION CONTROL — compact read-only authority surface */}
            <div className="ams-control" data-testid="auto-market-selection-control">
                <span className="ams-control-title">{bi("SELECTION CONTROL", "選定コントロール")}</span>
                <div className="ams-control-grid">
                    <div className="ams-control-cell">
                        <span className="ams-control-label">{bi("MARKET MODE", "市場モード")}</span>
                        <strong className={`ams-control-value ${statusClass(model.selectionMode)}`} data-testid="auto-market-selection-mode">
                            {displayAmsValue(model.selectionMode)}
                        </strong>
                        <span className="ams-control-hint">
                            {["UNAVAILABLE", "UNKNOWN", ""].includes(String(model.selectionMode || "").toUpperCase())
                                ? bi("NOT CONFIGURED — UNAVAILABLE", "未設定 — 利用不可")
                                : bi("CONFIGURED IN OPERATION PREPARATION", "運用準備で設定")}
                        </span>
                    </div>
                    <div className="ams-control-cell" data-testid="auto-market-selection-capital-safety">
                        <span className="ams-control-label">{bi("CAPITAL SAFETY", "資金安全")}</span>
                        <strong className="ams-control-value status-safe">{bi("ALWAYS ON", "常時有効")}</strong>
                        <span className="ams-control-hint">{bi("NOT OPERATOR-DISABLEABLE", "運用者による無効化不可")}</span>
                    </div>
                    <div className="ams-control-cell" data-testid="auto-market-selection-order-authority">
                        <span className="ams-control-label">{bi("ORDER AUTHORITY", "注文権限")}</span>
                        <strong className={`ams-control-value ${execution.orderAuthority === true ? "status-danger" : "status-safe"}`}>
                            {execution.orderAuthority === true ? bi("REVIEW REQUIRED", "要確認") : bi("NO", "なし")}
                        </strong>
                        <span className="ams-control-hint">{bi("READ-ONLY — ELIGIBILITY ONLY", "読み取り専用 — 適格評価のみ")}</span>
                    </div>
                </div>
            </div>

            {/* ESSENTIAL OPERATOR VIEW — always visible */}
            <div className="ams-essential" data-testid="auto-market-selection-essential">
                <div className="ams-primary-grid">
                    <PrimaryCard label={symbolLabel} value={activeSymbolLabel} className="ams-active-symbol" />
                    {showTopCandidate && (
                        <PrimaryCard label={bi("TOP CANDIDATE", "最有力候補") + " · PREVIEW"} value={topCandidateLabel} />
                    )}
                    <PrimaryCard label={bi("EXECUTION ELIGIBILITY", "実行適格性")} value={describeReason(primaryExecution) || primaryExecution} className={statusClass(primaryExecution)} testId="auto-market-selection-evaluation" />
                    <PrimaryCard label={bi("AVAILABLE CAPITAL", "利用可能資金")} value={capitalValue(availableCapital)} />
                    <PrimaryCard label={bi("RISK BUDGET", "リスク予算")} value={capitalValue(riskBudget)} />
                    <PrimaryCard
                        label={bi("CURRENT REASON", "現在の理由")}
                        value={currentReason}
                        className="ams-current-reason"
                        wide
                        testId="auto-market-selection-current-reason"
                        hint={currentReasonHint}
                    />
                </div>

                {(explanationSummaryJa || explanationSummary || fallbackSummaryJa) && (
                    <div className="ams-selection-summary" data-testid="ams-selection-summary">
                        <span className="ams-selection-summary-subject">
                            {explanationSubject
                                || (propUnavailableJa ? bi("PROP SELECTION", "PROP選定") : bi("SELECTION SUBJECT", "説明対象"))}
                            {explanation?.subjectSymbol ? ` · ${explanation.subjectSymbol}` : ""}
                        </span>
                        {(explanationSummaryJa || fallbackSummaryJa) ? (
                            <span className="ams-selection-summary-text" data-testid="ams-selection-summary-ja" title={explanationSummaryJa || fallbackSummaryJa}>
                                {explanationSummaryJa || fallbackSummaryJa}
                            </span>
                        ) : null}
                        {explanationSummaryEn ? (
                            <span className="ams-selection-summary-secondary" data-testid="ams-selection-summary-en" title={explanationSummaryEn}>
                                {explanationSummaryEn}
                            </span>
                        ) : null}
                    </div>
                )}

                {/* R1-07: compact ranking neighbours — visible by default so the
                    operator never scrolls a rejected-instrument list to find the
                    next-best candidates. Detail stays in the RANKING section. */}
                <div className="ams-nearby" data-testid="ams-nearby-compact">
                    <div className="ams-nearby-head">
                        <span className="ams-nearby-title">{bi("NEARBY CANDIDATES", "近接候補")}</span>
                        {present(comparison?.anchorSymbol) && (
                            <span className="ams-nearby-anchor" data-testid="ams-nearby-anchor">
                                {`${bi("REFERENCE", "基準")}: ${comparison.anchorSymbol}`}
                                {nearbyAnchorLabel ? ` · ${nearbyAnchorLabel}` : ""}
                                {present(comparison?.totalCandidates)
                                    ? ` · ${displayAmsValue(comparison.returned)} / ${displayAmsValue(comparison.totalCandidates)}`
                                    : ""}
                            </span>
                        )}
                    </div>
                    {compactNearbyRows.length > 0 ? (
                        <table className="ams-nearby-table" data-testid="ams-nearby-table" aria-labelledby="ams-nearby-caption">
                            <caption id="ams-nearby-caption" className="ams-visually-hidden">
                                {bi(
                                    "Reference candidate and up to four nearby ranked candidates",
                                    "基準候補と最大4件の近接ランキング候補",
                                )}
                            </caption>
                            <thead>
                                <tr>
                                    <th scope="col">{bi("RANK", "順位")}</th>
                                    <th scope="col">{bi("SYMBOL", "銘柄")}</th>
                                    <th scope="col">{bi("SCORE", "スコア")}</th>
                                    <th scope="col">{bi("Δ SCORE", "スコア差")}</th>
                                    <th scope="col">{bi("STATUS", "状態")}</th>
                                </tr>
                            </thead>
                            <tbody>
                                {compactNearbyRows.map((row) => (
                                    <tr
                                        key={`nearby-${row.symbol}-${row.rank ?? "x"}`}
                                        className={row.isReference ? "ams-nearby-row ams-nearby-row--reference" : "ams-nearby-row"}
                                    >
                                        <td>{row.rank ?? "—"}</td>
                                        <td>{row.symbol}</td>
                                        <td>{formatScore(row.score)}</td>
                                        <td>{row.isReference ? "—" : formatSignedDelta(row.scoreDifference)}</td>
                                        <td className={statusClass(row.status)} data-title={row.reasonCodes?.join(" · ") || undefined}>
                                            {/* R1-05: the reference row is described by its
                                                authority role (committed vs preview), never by a
                                                bare SELECTED label. */}
                                            {row.isReference
                                                ? (nearbyAnchorLabel || describeReason(row.status))
                                                : describeReason(row.status)}
                                            {!row.isReference && Array.isArray(row.reasonCodes) && row.reasonCodes.length > 0
                                                ? ` · ${row.reasonCodes.join(" · ")}`
                                                : ""}
                                        </td>
                                    </tr>
                                ))}
                            </tbody>
                        </table>
                    ) : (
                        <p className="ams-nearby-empty" data-testid="ams-nearby-empty">
                            {comparison
                                ? (comparison.reasonCodes?.length
                                    ? comparison.reasonCodes.map((code) => describeReason(code)).join(" · ")
                                    : bi("NO COMPARABLE CANDIDATE EVIDENCE", "比較可能な候補証跡なし"))
                                : (blockingReasonCodes.length
                                    ? `${bi("NO NEARBY CANDIDATE", "近接候補なし")} · ${blockingReasonCodes.map((code) => describeReason(code)).join(" · ")}`
                                    : bi("NEARBY COMPARISON UNAVAILABLE", "近接比較は利用不可"))}
                        </p>
                    )}
                </div>

                {consistencyDrift.length > 0 && (
                    <p className="ams-consistency-drift status-warning" data-testid="ams-evidence-consistency-drift">
                        {bi("EVIDENCE GENERATION MISMATCH", "証跡世代の不一致")}
                        {`: ${consistencyDrift.join(" · ")} · `}
                        {bi("DO NOT READ AS ONE EVALUATION", "単一評価として解釈しないでください")}
                    </p>
                )}

                {warnings.length > 0 && (
                    <div className="ams-warnings" data-testid="auto-market-selection-warnings" aria-label="Primary warnings">
                        {warnings.map((warning) => (
                            <span key={`${warning.label}:${warning.detail}`} className={`ams-warning ${warning.tone}`}>
                                <strong>{warning.label}</strong>
                                <span>{warning.detail}</span>
                            </span>
                        ))}
                    </div>
                )}

                <div className="ams-essential-actions">
                    <div className="ams-reselect-cell">
                        <button
                            className={`ams-reselect${reselectBlocked ? " ams-reselect--disabled" : ""}`}
                            type="button"
                            data-testid="auto-market-selection-reselect"
                            title={reselectTitle}
                            aria-label={`SKIP / RESELECT${reselectBlocked ? ` (${reselectTitle})` : ""}`}
                            disabled={reselectBlocked}
                            onClick={() => { if (typeof onReselect === "function") onReselect(); }}
                        >
                            <span className="ams-reselect-label">{reselectLabel}</span>
                            <span className="ams-reselect-label-ja">{reselectJapanese}</span>
                        </button>
                        {/* R1-10: a disabled control must state its reason, not
                            only bury it in a tooltip/aria-label. */}
                        {reselectBlocked && (
                            <span className="ams-reselect-reason" data-testid="auto-market-selection-reselect-reason">
                                {describeReason(reselectTitle)}
                            </span>
                        )}
                    </div>
                </div>
            </div>

            {/* COLLAPSIBLE SECONDARY INFORMATION — collapsed by default */}
            <div className="ams-accordions">
                {/* R1-11: the reason section is never silently removed. A PROP or
                    unavailable account still gets the section with the real
                    blocking evidence instead of an absent panel. */}
                <Accordion
                    id="ams-selection-reason"
                    testId="auto-market-selection-reason-toggle"
                    label={bi("SELECTION REASON", "選定理由")}
                    expanded={reasonExpanded}
                    onToggle={() => setReasonExpanded((value) => !value)}
                >
                    {!explanation ? (
                        <div className="ams-section-grid">
                            <div className="ams-section">
                                <h4>{bi("EXPLANATION SUBJECT", "説明対象")}</h4>
                                <Field label={bi("SUBJECT", "対象区分")} value={bi("NO ACTIVE SELECTION", "有効な選定なし")} wrap />
                                <Field label={bi("SELECTION MODE", "選定モード")} value={model.selectionMode} wrap />
                                <Field
                                    label={bi("BLOCKING REASONS", "阻害理由")}
                                    value={blockingReasonCodes.length
                                        ? blockingReasonCodes.join(" · ")
                                        : bi("REASON EVIDENCE UNAVAILABLE", "理由の証跡がありません")}
                                    wrap
                                />
                                <Field label={bi("ACCOUNT CONTEXT", "口座コンテキスト")} value={providerContextLine || accountContextLabel} wrap />
                                <p className="ams-explanation-summary" data-testid="ams-selection-explanation-summary">
                                    {fallbackSummaryJa || bi("REASON EVIDENCE UNAVAILABLE", "理由の証跡がありません")}
                                </p>
                            </div>
                        </div>
                    ) : (
                        <div className="ams-section-grid">
                            <div className="ams-section">
                                <h4>{bi("EXPLANATION SUBJECT", "説明対象")}</h4>
                                <Field label={bi("SUBJECT", "対象区分")} value={explanation.subjectLabel} wrap />
                                <Field label={bi("SYMBOL", "銘柄")} value={explanation.subjectSymbol} wrap />
                                <Field label={bi("SELECTION MODE", "選定モード")} value={explanation.diagnostics.selectionMode} wrap />
                                <Field label={bi("EVALUATION ID", "評価ID")} value={explanation.evaluationId} title={displayAmsValue(explanation.evaluationId)} wrap />
                                <Field label={bi("EVALUATED AT", "評価時刻")} value={explanation.evaluatedAt} wrap />
                                <p className="ams-explanation-summary" data-testid="ams-selection-explanation-summary">
                                    {explanation.summary}
                                </p>
                                {explanation.rejectionReasons.length > 0 && (
                                    <Field label={bi("REJECTION REASONS", "除外理由")} value={explanation.rejectionReasons.join(" · ")} wrap />
                                )}
                                {explanation.blockingReasons.length > 0 && (
                                    <Field label={bi("SELECTION BLOCKERS", "選定阻害要因")} value={explanation.blockingReasons.join(" · ")} wrap />
                                )}
                            </div>

                            <div className="ams-section">
                                <h4>{bi("EVALUATED COMPONENTS", "評価コンポーネント")}</h4>
                                {explanation.components.length === 0 ? (
                                    <p className="ams-empty">{bi("NO COMPONENT EVIDENCE", "評価証跡なし")}</p>
                                ) : (
                                    <ul className="ams-component-list" data-testid="ams-selection-components">
                                        {explanation.components.map((component) => (
                                            <li key={component.key} className="ams-component">
                                                <span className="ams-component-label">{component.label}</span>
                                                <strong className={`ams-component-value${component.available ? "" : " status-warning"}`}>
                                                    {component.value}
                                                    {component.unit ? ` ${component.unit}` : ""}
                                                </strong>
                                                <span className="ams-component-meta">
                                                    {[component.stage, component.provenance].filter(Boolean).join(" · ") || "—"}
                                                </span>
                                            </li>
                                        ))}
                                    </ul>
                                )}
                            </div>

                            <div className="ams-section ams-section--wide">
                                <h4>{bi("EVALUATION STAGES", "評価ステージ")}</h4>
                                <div className="ams-stage-list" data-testid="ams-selection-stages">
                                    {explanation.stages.map((stage) => (
                                        <span key={stage.stage} className={`ams-stage ${statusClass(stage.outcome)}`}>
                                            <strong>{stage.stage}</strong>
                                            <span>{stage.outcome}</span>
                                        </span>
                                    ))}
                                </div>
                                {explanation.checks.length > 0 && (
                                    <div className="ams-check-grid" data-testid="ams-selection-checks">
                                        {explanation.checks.map((check) => (
                                            <Field
                                                key={check.check}
                                                label={check.check}
                                                value={`${check.outcome}${check.detail ? ` · ${check.detail}` : ""}`}
                                                className={statusClass(check.outcome)}
                                                wrap
                                            />
                                        ))}
                                    </div>
                                )}
                            </div>
                        </div>
                    )}
                </Accordion>

                <Accordion
                    id="ams-capital-details"
                    testId="auto-market-selection-capital-toggle"
                    label={bi("CAPITAL DETAILS", "資金詳細")}
                    expanded={capitalExpanded}
                    onToggle={() => setCapitalExpanded((value) => !value)}
                >
                    <div className="ams-section-grid">
                        <div className="ams-section">
                            <h4>{bi("CAPITAL EVIDENCE", "資金証跡")}</h4>
                            <Field label={bi("AVAILABLE CAPITAL", "利用可能資金")} value={availableCapital} />
                            <Field label={bi("RISK BUDGET", "リスク予算")} value={riskBudget} />
                            <Field label={bi("EQUITY", "純資産")} value={execution.equity ?? capital.equity} />
                            <Field label={bi("REMAINING EXPOSURE", "残り許容エクスポージャー")} value={capital.remainingExposure} />
                            <Field label={bi("POSITION CAPACITY", "建玉余力")} value={capital.remainingPositionCapacity} />
                            <Field label={bi("MM REGIME", "MM運用状態")} value={capital.mmRegime} wrap />
                            <Field label={bi("GLOBAL MM STATUS", "グローバルMM状態")} value={capital.status} className={statusClass(capital.status)} wrap />
                            <Field label={bi("CAPITAL ELIGIBLE / REJECTED", "資金適格 / 除外")} value={`${countLabel(execution.capitalEligibleCount)} / ${countLabel(execution.capitalRejectedCount)}`} wrap />
                        </div>

                        <div className="ams-section">
                            <h4>{bi("CONTRACT CONSTRAINTS", "契約制約")}</h4>
                            <Field label={bi("MIN VALID QUANTITY", "最小有効数量")} value={selectedExecution.minimumQuantity} />
                            <Field label={bi("MINIMUM NOTIONAL", "最小取引額")} value={selectedExecution.minimumOrderNotional} />
                            <Field label={bi("REQUIRED MARGIN", "必要証拠金")} value={selectedExecution.requiredMargin} />
                            <Field label={bi("AVAILABLE MARGIN", "利用可能証拠金")} value={selectedExecution.availableMargin} />
                            <Field label={bi("MARGIN SUFFICIENT", "証拠金十分")} value={selectedExecution.marginSufficient} wrap />
                            <Field label={bi("RISK BUDGET SUFFICIENT", "リスク予算十分")} value={selectedExecution.riskBudgetSufficient} wrap />
                            <Field label={bi("EFFECTIVE LEVERAGE", "実効レバレッジ")} value={execution.effectiveLeverage} />
                            <Field label={bi("RISK %", "リスク率")} value={execution.riskPercent} />
                        </div>

                        <div className="ams-section">
                            <h4>{bi("ESTIMATED RISK & FEES", "想定リスク・手数料")}</h4>
                            <Field label={bi("ESTIMATED LOSS", "想定損失")} value={selectedExecution.estimatedLoss} />
                            <Field label={bi("ESTIMATED STOP LOSS", "想定ストップ")} value={selectedExecution.estimatedStopLoss} />
                            <Field label={bi("ESTIMATED FEES", "想定手数料")} value={selectedExecution.estimatedFees} />
                            <Field label={bi("ESTIMATED SLIPPAGE", "想定スリッページ")} value={selectedExecution.estimatedSlippage} />
                            <Field label={bi("MINIMUM EQUITY", "最小必要純資産")} value={selectedExecution.estimatedMinimumEquity} />
                            <Field label={bi("LIQUIDITY STATUS", "流動性状態")} value={selectedExecution.liquidityStatus} className={statusClass(selectedExecution.liquidityStatus)} wrap />
                        </div>
                    </div>
                </Accordion>

                <Accordion
                    id="ams-ranking"
                    testId="auto-market-selection-ranking-toggle"
                    label={bi("RANKING", "候補ランキング・近接銘柄")}
                    expanded={rankingExpanded}
                    onToggle={() => setRankingExpanded((value) => !value)}
                >
                    <div className="ams-section-grid">
                        <div className="ams-section">
                            <h4>{bi("SELECTION RESULT", "選定結果")}</h4>
                            <Field label={bi("MARKET TOP", "市場最上位")} value={execution.marketTopSymbol ?? top.symbol} wrap />
                            {/* R1-05: a ranked candidate is not an active instrument. */}
                            <Field
                                label={bi("ACTIVE INSTRUMENT", "確定銘柄")}
                                value={committedSymbol || bi("NO ACTIVE SYMBOL", "確定銘柄なし")}
                                wrap
                            />
                            <Field
                                label={bi("SELECTED CANDIDATE", "選定候補")}
                                value={execution.selectedSymbol
                                    ? `${execution.selectedSymbol}${execution.selectedSymbol === committedSymbol
                                        ? ""
                                        : ` · ${bi("PREVIEW — NOT COMMITTED", "プレビュー・未確定")}`}`
                                    : "—"}
                                wrap
                            />
                            <Field label={bi("FALLBACK APPLIED", "次候補採用")} value={fallbackLabel} wrap />
                            <Field label={bi("MARKET ELIGIBLE / REJECTED", "市場適格 / 除外")} value={`${countLabel(execution.marketEligibleCount)} / ${countLabel(execution.marketRejectedCount)}`} wrap />
                            <Field label={bi("EXECUTION ELIGIBLE / REJECTED", "実行適格 / 除外")} value={`${countLabel(execution.executionEligibleCount)} / ${countLabel(execution.executionRejectedCount)}`} wrap />
                            <Field label={bi("RANKING STATUS", "ランキング状態")} value={model.ranking.status} className={statusClass(model.ranking.status)} wrap />
                            <Field label={bi("RANKED CANDIDATES", "ランク対象")} value={model.ranking.rankedCount} />
                            <Field label={bi("TOP SCORE", "最高スコア")} value={formatScore(top.score)} />
                            <Field
                                label={bi("REJECTED CANDIDATE REASONS", "除外候補の理由")}
                                value={rejectedCandidateReasons.length ? rejectedCandidateReasons.join(" · ") : "—"}
                                wrap
                            />
                        </div>

                    </div>

                    {comparison && (
                        <div className="ams-section-grid">
                            <div className="ams-section ams-section--wide">
                                <h4>
                                    {bi("RANKING NEIGHBOURS", "近接銘柄")}
                                    {` · ${displayAmsValue(comparison.anchorSymbol)} (${comparison.anchorRole})`}
                                </h4>
                                {comparisonRows.length === 0 ? (
                                    <p className="ams-empty" data-testid="ams-comparison-empty">
                                        {bi("NO COMPARABLE CANDIDATE EVIDENCE", "比較可能な候補証跡なし")}
                                    </p>
                                ) : (
                                    <table className="ams-comparison-table" data-testid="ams-candidate-comparison">
                                        <thead>
                                            <tr>
                                                <th scope="col">RANK</th>
                                                <th scope="col">SYMBOL</th>
                                                <th scope="col">SCORE</th>
                                                <th scope="col">DIFF</th>
                                                <th scope="col">STATUS</th>
                                            </tr>
                                        </thead>
                                        <tbody>
                                            {comparisonRows.map((row) => (
                                                <tr key={`${row.symbol}-${row.rank ?? "x"}`} className={row.isSelected ? "ams-comparison-row ams-comparison-row--selected" : "ams-comparison-row"}>
                                                    <td>{row.rank ?? "—"}</td>
                                                    <td>{row.symbol}</td>
                                                    <td>{formatScore(row.score)}</td>
                                                    <td>{formatSignedDelta(row.scoreDifference)}</td>
                                                    <td className={statusClass(row.status)}>
                                                        {row.statusLabel}
                                                        {row.reasonCodes.length > 0 && (
                                                            <span className="ams-comparison-reason">{row.reasonCodes.join(" · ")}</span>
                                                        )}
                                                    </td>
                                                </tr>
                                            ))}
                                        </tbody>
                                    </table>
                                )}
                                {comparison.truncated && (
                                    <p className="ams-note">
                                        {bi("SHOWING", "表示")} {comparison.returned} / {comparison.totalCandidates}
                                    </p>
                                )}
                            </div>

                            <div className="ams-section">
                                <h4>{bi("SIMILAR MARKETS", "類似銘柄")}</h4>
                                <Field label={bi("STATUS", "状態")} value={similarMarkets?.status} className={statusClass(similarMarkets?.status)} wrap />
                                <Field label={bi("METHOD", "手法")} value={similarMarkets?.method} wrap />
                                <Field label={bi("OBSERVATIONS", "観測数")} value={`${displayAmsValue(similarMarkets?.observations)} / ${displayAmsValue(similarMarkets?.minimumObservations)}`} wrap />
                                <Field label={bi("EVIDENCE SCOPE", "評価範囲")} value={similarMarkets?.evidenceScope} wrap />
                                {similarMarkets?.featureNames?.length > 0 && (
                                    <Field
                                        label={bi("FEATURE SET", "特徴量セット")}
                                        value={similarMarkets.featureNames.join(" · ")}
                                        wrap
                                    />
                                )}
                                {similarMarkets?.missingFeatures?.length > 0 && (
                                    <Field
                                        label={bi("MISSING FEATURES", "不足特徴量")}
                                        value={similarMarkets.missingFeatures.join(" · ")}
                                        className="status-warning"
                                        wrap
                                    />
                                )}
                                {similarMarkets?.normalization && (
                                    <Field
                                        label={bi("NORMALIZATION", "正規化")}
                                        value={similarMarkets.normalization}
                                        wrap
                                    />
                                )}
                                <Field
                                    label={bi("RETURN CORRELATION", "リターン相関")}
                                    value={similarMarkets?.correlationAvailable
                                        ? bi("AVAILABLE", "利用可能")
                                        : bi("NOT USED — DISTANCE ONLY", "未使用 — 距離のみ")}
                                    wrap
                                />
                                {similarMarkets?.maximumDistance && (
                                    <Field
                                        label={bi("MAX DISTANCE", "最大距離")}
                                        value={`${formatScore(similarMarkets.maximumDistance)} · ${displayAmsValue(similarMarkets.matchedCount)} ${bi("MATCHES", "件一致")}`}
                                        wrap
                                    />
                                )}
                                {similarMarkets?.items?.length > 0 ? (
                                    <ul className="ams-similar-list" data-testid="ams-similar-markets">
                                        {similarMarkets.items.map((item) => (
                                            <li key={`${item.symbol}-${item.distance}`}>
                                                <strong>{item.symbol}</strong>
                                                <span>{bi("DISTANCE", "距離")}: {formatScore(item.distance)}</span>
                                            </li>
                                        ))}
                                    </ul>
                                ) : similarMarkets?.reasonCodes?.includes("NO_SIMILAR_MARKET_WITHIN_THRESHOLD") ? (
                                    // R1-08: a complete result with zero matches is a
                                    // threshold fact, not missing evidence.
                                    <p className="ams-note" data-testid="ams-similar-none-in-threshold">
                                        {bi("NO SIMILAR MARKET WITHIN THRESHOLD", "距離しきい値内に類似銘柄なし")}
                                        {` · ${bi("EVALUATED", "評価")} ${displayAmsValue(similarMarkets.observations)}`}
                                        {similarMarkets.maximumDistance ? ` · ${bi("MAX DISTANCE", "最大距離")} ${formatScore(similarMarkets.maximumDistance)}` : ""}
                                    </p>
                                ) : (
                                    <p className="ams-note">
                                        {similarMarkets?.reasonCodes?.length
                                            ? similarMarkets.reasonCodes.join(" · ")
                                            : bi("SIMILARITY EVIDENCE UNAVAILABLE", "類似証跡なし")}
                                    </p>
                                )}
                            </div>

                            <div className="ams-section">
                                <h4>{bi("FALLBACK CANDIDATES", "次候補")}</h4>
                                {fallbackCandidates.length === 0 ? (
                                    <p className="ams-empty" data-testid="ams-fallback-empty">{bi("NO FALLBACK CANDIDATE", "次候補なし")}</p>
                                ) : (
                                    <ol className="ams-fallback-list" data-testid="ams-fallback-candidates">
                                        {fallbackCandidates.map((row) => (
                                            <li key={row.symbol}>
                                                <strong>{row.rank ?? "—"}. {row.symbol}</strong>
                                                <span>{formatScore(row.score)}</span>
                                                <span>{row.statusLabel}</span>
                                            </li>
                                        ))}
                                    </ol>
                                )}
                            </div>
                        </div>
                    )}

                    <div className="ams-section-grid">
                        <div className="ams-section ams-section--wide">
                            <h4>{bi("RANKED CANDIDATES", "候補ランキング")}</h4>
                            {candidateListStatus === "UNAVAILABLE" ? (
                                <p className="ams-empty" data-testid="auto-market-selection-no-candidates">{bi("CANDIDATE LIST UNAVAILABLE / NOT EVALUATED", "候補リスト利用不可 / 未評価")}</p>
                            ) : eligibleCandidates.length === 0 ? (
                                <p className="ams-empty" data-testid="auto-market-selection-no-candidates">
                                    {String(execution.status || "").toUpperCase() === "NO_EXECUTABLE_SYMBOL"
                                        ? bi("NO EXECUTABLE CANDIDATE", "実行可能な候補なし")
                                        : bi("NO RANKED CANDIDATES", "ランク対象候補なし")}
                                </p>
                            ) : (
                                <>
                                    <ul className="ams-candidate-list" data-testid="auto-market-selection-candidates">
                                        {eligibleCandidates.slice(0, CANDIDATE_PREVIEW_LIMIT).map((candidate, index) => (
                                            <CandidateRow key={`${candidate.symbol ?? "unknown"}-${candidate.rank ?? index}`} candidate={candidate} />
                                        ))}
                                    </ul>
                                    {eligibleCandidates.length > CANDIDATE_PREVIEW_LIMIT && (
                                        <details className="ams-candidate-more" data-testid="ams-candidates-more">
                                            <summary>
                                                {bi("SHOW ALL RANKED CANDIDATES", "全候補を表示")} · {eligibleCandidates.length}
                                            </summary>
                                            <ul className="ams-candidate-list">
                                                {eligibleCandidates.slice(CANDIDATE_PREVIEW_LIMIT).map((candidate, index) => (
                                                    <CandidateRow key={`${candidate.symbol ?? "unknown"}-${candidate.rank ?? index}`} candidate={candidate} />
                                                ))}
                                            </ul>
                                        </details>
                                    )}
                                </>
                            )}
                            {rejectedCandidates.length > 0 && (
                                <details className="ams-rejected" data-testid="ams-rejected-instruments">
                                    <summary>
                                        {bi("REJECTED INSTRUMENTS", "除外銘柄")} · {rejectedCandidates.length}
                                        {rejectedReasonSummary ? ` · ${rejectedReasonSummary}` : ""}
                                    </summary>
                                    <ul className="ams-candidate-list">
                                        {rejectedCandidates.map((candidate, index) => (
                                            <CandidateRow key={`${candidate.symbol ?? "unknown"}-${candidate.rank ?? index}`} candidate={candidate} />
                                        ))}
                                    </ul>
                                </details>
                            )}
                        </div>
                    </div>
                </Accordion>

                {selectionHistory && (
                    <Accordion
                        id="ams-selection-history"
                        testId="auto-market-selection-history-toggle"
                        label={bi("SELECTION HISTORY", "選定履歴")}
                        expanded={historyExpanded}
                        onToggle={() => setHistoryExpanded((value) => !value)}
                    >
                        {historyEvents.length === 0 ? (
                            <p className="ams-empty" data-testid="ams-history-empty">
                                {bi("NO RECORDED SELECTION EVENT", "選定履歴なし")}
                            </p>
                        ) : (
                            <ul className="ams-history-list" data-testid="ams-selection-history">
                                {historyEvents.map((event) => (
                                    <li key={event.eventId || `${event.kind}-${event.evaluatedAt}`} className="ams-history-event">
                                        <div className="ams-history-head">
                                            <strong>{event.kindLabel}</strong>
                                            <span>{displayAmsValue(event.selectedSymbol)}</span>
                                            <span>{displayAmsValue(event.evaluatedAt)}</span>
                                        </div>
                                        <div className="ams-history-meta">
                                            {event.previousSymbol && <span>{bi("PREVIOUS", "前回")}: {event.previousSymbol}</span>}
                                            {event.changeReason && <span>{bi("CHANGE", "変更")}: {event.changeReason}</span>}
                                            {event.fallbackReason && <span>{bi("FALLBACK", "次候補")}: {event.fallbackReason}</span>}
                                            {event.noSelectionReason && <span>{bi("NO SELECTION", "選定なし")}: {event.noSelectionReason}</span>}
                                            {event.selectionMode && <span>{bi("MODE", "モード")}: {event.selectionMode}</span>}
                                        </div>
                                        {event.reasonCodes.length > 0 && (
                                            <div className="ams-history-reasons">{event.reasonCodes.join(" · ")}</div>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        )}
                        <p className="ams-provider-note">
                            {bi("PREVIEW EVALUATIONS ARE NOT SELECTION CHANGES", "プレビュー評価は選定変更ではありません")}
                        </p>
                    </Accordion>
                )}

                {provider && (
                    <Accordion
                        id="ams-provider-details"
                        testId="auto-market-selection-provider-toggle"
                        label={bi("PROVIDER & MARKET DETAILS", "プロバイダー・市場詳細")}
                        expanded={providerExpanded}
                        onToggle={() => setProviderExpanded((value) => !value)}
                    >
                        <div className="ams-section-grid ams-section-grid--provider" data-testid="ams-provider-selection">
                            <div className="ams-section">
                                <h4>{bi("ACCOUNT & VENUE", "口座・会場")}</h4>
                                <Field label={bi("PROVIDER", "プロバイダー")} value={provider.provider} wrap />
                                <Field label={bi("ACCOUNT CONTEXT", "口座コンテキスト")} value={provider.accountScope ? `${displayAmsValue(provider.accountScope)} / ${displayAmsValue(provider.propPhase)}` : null} wrap />
                                <Field label={bi("STAGE TYPE", "ステージ種別")} value={provider.stageType} wrap />
                                <Field label={bi("CHALLENGE STATUS", "チャレンジ状態")} value={provider.challengeStatus} wrap />
                                <Field label={bi("EXECUTION VENUE", "執行会場")} value={provider.executionVenue} wrap />
                                <Field label={bi("OFFICIAL READ VENUE", "公式読取会場")} value={provider.officialReadVenue} wrap />
                                <Field label={bi("DATA SOURCE", "データ取得区分")} value={provider.dataSource} wrap />
                            </div>
                            <div className="ams-section">
                                <h4>{bi("MARKET DATA & UNIVERSE", "市場データ・対象市場")}</h4>
                                <Field label={bi("MARKET DATA SOURCE", "市場データ取得元")} value={providerMarketData} className={provider.marketDataAvailable === true ? "" : statusClass("UNAVAILABLE")} wrap />
                                <Field label={bi("UNIVERSE COMPLETENESS", "対象市場の完全性")} value={providerUniverse} className={statusClass(providerUniverse)} wrap />
                                <Field label={bi("UNIVERSE STATUS", "対象市場状態")} value={provider.universeStatus} className={statusClass(provider.universeStatus)} wrap />
                                <Field label={bi("UNIVERSE INSTRUMENT COUNT", "対象銘柄数")} value={provider.universeInstrumentCount} />
                                <Field label={bi("UNIVERSE VERIFIED EMPTY", "空ユニバース確認")} value={provider.universeCountIsVerifiedEmpty ? "YES" : "NO"} wrap />
                                <Field label={bi("LIQUIDITY STATUS", "流動性状態")} value={provider.liquidityStatus} className={statusClass(provider.liquidityStatus)} wrap />
                            </div>
                            <div className="ams-section" data-testid="ams-provider-universe">
                                <h4>{bi("PROVIDER UNIVERSE", "取扱銘柄")}</h4>
                                <Field label={bi("PROVIDER", "プロバイダー")} value={universeSummary?.provider ?? provider.provider} wrap />
                                <Field label={bi("UNIVERSE SCOPE", "対象範囲")} value={universeSummary?.scope} className={statusClass(universeSummary?.scope)} wrap />
                                <Field label={bi("INSTRUMENTS", "対象銘柄数")} value={universeCountLabel(universeSummary?.instrumentCount)} />
                                <Field label={bi("EVALUATED", "評価済み")} value={universeCountLabel(universeSummary?.evaluatedInstrumentCount)} />
                                <Field label={bi("MARKET ELIGIBLE", "市場適格")} value={universeCountLabel(universeSummary?.marketEligibleCount)} />
                                <Field label={bi("EXECUTION ELIGIBLE", "実行適格")} value={universeCountLabel(universeSummary?.eligibleCandidateCount)} />
                                <Field label={bi("UNIVERSE REVISION", "対象市場リビジョン")} value={universeSummary?.universeRevision} wrap />
                                <Field label={bi("MARKET DATA VENUE", "市場データ会場")} value={universeSummary?.marketDataVenue} wrap />
                                <Field label={bi("MARKET DATA STATUS", "市場データ状態")} value={universeSummary?.marketDataStatus} className={statusClass(universeSummary?.marketDataStatus)} wrap />
                                <Field label={bi("UNIVERSE EVALUATED AT", "対象市場評価時刻")} value={universeSummary?.evaluatedAt} wrap />
                                {universeSummary?.assetClasses?.length > 0 && (
                                    <Field label={bi("ASSET CLASSES", "資産クラス")} value={universeSummary.assetClasses.join(" · ")} wrap />
                                )}
                                <Field
                                    label={bi("PROVIDER RESOLUTION", "プロバイダー解決")}
                                    value={model.providerResolution?.status ?? "UNAVAILABLE"}
                                    className={statusClass(model.providerResolution?.status ?? "UNAVAILABLE")}
                                    wrap
                                />
                            </div>
                            <div className="ams-section">
                                <h4>{bi("CAPABILITY & AUTHORITY", "能力・権限")}</h4>
                                <Field label={bi("SELECTION STATUS", "選定状態")} value={provider.status} className={statusClass(provider.status)} wrap />
                                <Field label={bi("ACCOUNT INSTRUMENT AUTHORITY", "口座別銘柄権威")} value={provider.accountInstrumentAuthority || "UNAVAILABLE"} className={statusClass(provider.accountInstrumentAuthority || "UNAVAILABLE")} wrap />
                                <Field label={bi("PROP RULE AUTHORITY", "PROPルール権威")} value={provider.propRuleAuthority || "UNAVAILABLE"} className={statusClass(provider.propRuleAuthority || "UNAVAILABLE")} wrap />
                                <Field label={bi("MM ENTRY", "MMエントリー")} value={provider.mmEntryLocked ? "LOCKED" : "UNKNOWN"} className={provider.mmEntryLocked ? "status-danger" : "status-warning"} wrap />
                                <Field label={bi("SELECTED SYMBOL", "選定銘柄")} value={providerSelected} className={statusClass(providerSelected)} wrap />
                                <Field label={bi("ORDER AUTHORITY", "注文権限")} value={bi("NO — READ ONLY", "なし — 読み取り専用")} className="status-safe" wrap />
                                <Field label={bi("EXECUTION AUTHORITY", "実行権限")} value="NONE" className="status-safe" wrap />
                            </div>
                        </div>
                        <p className="ams-provider-note">
                            UNIVERSE_COMPLETENESS=UNKNOWN の場合、0銘柄は「完全に空の適格ユニバース」ではありません。
                            他プロバイダーの候補や公開取引所の全銘柄で、公式銘柄ユニバースを代替しません。
                            {" / "}
                            An UNKNOWN universe completeness never means a verified empty eligible
                            universe, and another provider's candidates or a public exchange's full
                            symbol list never substitute for the official instrument universe.
                        </p>
                    </Accordion>
                )}

                <Accordion
                    id="ams-diagnostics"
                    testId="auto-market-selection-diagnostics-toggle"
                    label={bi("DIAGNOSTICS", "詳細診断")}
                    expanded={diagnosticsExpanded}
                    onToggle={() => setDiagnosticsExpanded((value) => !value)}
                >
                    {savedSnapshot && (
                        <div className="ams-section ams-section--provenance" data-testid="ams-snapshot-provenance">
                            <h4>{bi("SNAPSHOT PROVENANCE", "スナップショット来歴")}</h4>
                            <div className="ams-provenance-grid">
                                <Field label={bi("OBSERVED AT (UTC)", "観測時刻")} value={provider.observedAtUtc} wrap />
                                <Field label={bi("FRESHNESS", "鮮度")} value={provider.freshnessStatus} className={statusClass(provider.freshnessStatus)} wrap />
                                <Field label={bi("AGE AT CAPTURE (S)", "取得時経過秒")} value={provider.freshnessAgeSeconds} />
                                <Field label={bi("DATA SOURCE", "データ取得区分")} value={provider.dataSource} wrap />
                                <Field label={bi("SNAPSHOT SHA256", "スナップショットSHA256")} value={provider.snapshotSha256} wrap />
                                <Field label={bi("EXECUTION-TIME REVALIDATION", "実行時再検証")} value={provider.requiresExecutionTimeRevalidation ? "REQUIRED" : "UNKNOWN"} wrap />
                            </div>
                        </div>
                    )}
                    <div className="ams-symbol-grid">
                        <Field label={bi("LAST EVALUATED", "最終評価")} value={autoRuntime.evaluatedAt} wrap />
                        <Field label={bi("SELECTION MODE", "選定モード")} value={model.selectionMode} wrap />
                        <Field label={bi("NEXT REQUESTED SYMBOL", "次回要求銘柄")} value={model.requestedSymbol} wrap />
                        <Field label={bi("AUTO RUNTIME MODE", "自動実行モード")} value={autoRuntime.mode} wrap />
                        <Field label={bi("RUNTIME STATE", "実行状態")} value={autoRuntime.runtimeState} className={statusClass(autoRuntime.runtimeState)} wrap />
                        <Field label={bi("CYCLE STATUS", "サイクル状態")} value={autoRuntime.status} className={statusClass(autoRuntime.status)} wrap />
                        <Field label={bi("CYCLE ID", "サイクルID")} value={autoRuntime.cycleId} title={displayAmsValue(autoRuntime.cycleId)} />
                        <Field label={bi("LAST CYCLE STATUS", "前回サイクル状態")} value={autoRuntime.lastCycleStatus} className={statusClass(autoRuntime.lastCycleStatus)} wrap />
                        <Field label={bi("LAST CYCLE ID", "前回サイクルID")} value={autoRuntime.lastCycleId} title={displayAmsValue(autoRuntime.lastCycleId)} />
                    </div>

                    <div className="ams-section-grid">
                        <div className="ams-section">
                            <h4>{bi("SCANNER", "スキャナー")}</h4>
                            <Field label={bi("STATUS", "状態")} value={model.scanner.status} className={statusClass(model.scanner.status)} />
                            <Field label={bi("UNIVERSE", "対象市場数")} value={model.scanner.universeCount} />
                            <Field label={bi("EVALUATED", "評価済み")} value={model.scanner.evaluatedCount} />
                            <Field label={bi("ELIGIBLE", "適格")} value={model.scanner.eligibleCount} />
                            <Field label={bi("REJECTED", "除外")} value={model.scanner.rejectedCount} />
                            <Field label={bi("EVALUATED AT", "評価時刻")} value={model.scanner.evaluatedAt} />
                        </div>

                        <div className="ams-section">
                            <h4>{bi("FRESHNESS", "鮮度")}</h4>
                            {Object.entries(model.freshness).map(([key, value]) => (
                                <Field key={key} label={FRESHNESS_LABELS[key] ?? key.toUpperCase()} value={value} className={statusClass(value)} wrap />
                            ))}
                            <Field
                                label={bi("EVIDENCE GENERATION", "証跡世代")}
                                value={evidenceConsistency.generationId ?? "UNAVAILABLE"}
                                wrap
                            />
                            <Field
                                label={bi("EVIDENCE CONSISTENCY", "証跡整合性")}
                                value={evidenceConsistency.consistent === true
                                    ? bi("CONSISTENT", "整合")
                                    : evidenceConsistency.consistent === false
                                        ? `${bi("INCONSISTENT", "不整合")} · ${consistencyDrift.join(" · ")}`
                                        : "UNAVAILABLE"}
                                className={evidenceConsistency.consistent === true ? "status-safe" : evidenceConsistency.consistent === false ? "status-danger" : ""}
                                wrap
                            />
                            <Field label={bi("GLOBAL MM STATUS", "グローバルMM状態")} value={capital.status} className={statusClass(capital.status)} wrap />
                            <Field label={bi("ACCOUNT CONTEXT", "口座コンテキスト")} value={accountContext} wrap />
                            <Field label={bi("CAPITAL SOURCE", "資金ソース")} value={capital.capitalSource} wrap />
                            <Field label={bi("CAPITAL EVALUATED AT", "資金評価時刻")} value={capital.evaluatedAt} wrap />
                            <Field label={bi("CAPITAL SOURCE UPDATED AT", "資金ソース更新時刻")} value={capital.sourceUpdatedAt} wrap />
                            <Field label={bi("EXECUTION COUNTS", "実行カウント")} value={execution.countsAvailable === false ? "UNAVAILABLE" : "AVAILABLE"} wrap />
                            <Field label={bi("LIQUIDITY STATUS", "流動性状態")} value={selectedExecution.liquidityStatus} className={statusClass(selectedExecution.liquidityStatus)} wrap />
                            <Field label={bi("MISSING EVIDENCE", "欠落証跡")} value={missingEvidence.length ? missingEvidence.join(", ") : bi("NONE", "なし")} wrap />
                        </div>

                        <div className="ams-section">
                            <h4>{bi("SYMBOL SWITCH", "銘柄切替")}</h4>
                            <Field label={bi("STATE", "状態")} value={switching.state} className={statusClass(switching.state)} wrap />
                            <Field label={bi("PREVIOUS", "前回")} value={switching.previousSymbol} wrap />
                            <Field label={bi("PROPOSED", "候補")} value={switching.proposedSymbol} wrap />
                            <Field label={bi("COMMITTED", "確定")} value={switching.committedSymbol} wrap />
                            <Field label={bi("TRANSACTION", "トランザクション")} value={switching.transactionId} title={displayAmsValue(switching.transactionId)} />
                            <Field label={bi("NEW ENTRIES PAUSED", "新規エントリー停止")} value={switching.entryPaused} className={switching.entryPaused ? "status-danger" : ""} />
                            <Field
                                label={bi("ORDER AUTHORITY", "注文権限")}
                                value={execution.orderAuthority === true
                                    ? "REVIEW REQUIRED — EXPLICIT AUTHORITY CLAIM"
                                    : "NO — ELIGIBILITY ONLY"}
                                className={execution.orderAuthority === true ? "status-danger" : "status-safe"}
                                wrap
                            />
                        </div>

                        <div className="ams-section">
                            <h4>{bi("TECHNICAL REASONS", "技術的理由")}</h4>
                            <Field label={bi("CURRENT REASONS", "現在の理由")} value={currentReasons.length ? currentReasons.join(" · ") : "—"} wrap />
                            <Field label={bi("LAST CYCLE REASONS", "前回サイクルの理由")} value={lastCycleReasons.length ? lastCycleReasons.join(" · ") : "—"} wrap />
                            <Field label={bi("REJECTION REASON", "除外理由")} value={selectedExecution.rejectionReason} wrap />
                            <Field label={bi("EXECUTION REASON CODES", "実行理由コード")} value={execution.reasonCodes?.length ? execution.reasonCodes.join(" · ") : "—"} wrap />
                        </div>

                        <div className="ams-section" data-testid="ams-explanation-provenance">
                            <h4>{bi("EXPLANATION PROVENANCE", "説明の来歴")}</h4>
                            <Field label={bi("SOURCE", "取得元")} value={model.selectionExplanationSource} wrap />
                            <Field label={bi("EXPLANATION SUBJECT", "説明対象")} value={explanation?.subjectLabel} wrap />
                            <Field label={bi("EVALUATION ID", "評価ID")} value={explanation?.evaluationId} wrap />
                            <Field label={bi("EXPLANATION PROVIDER", "説明プロバイダー")} value={explanation?.diagnostics?.provider} wrap />
                            <Field label={bi("EXPLANATION STAGE", "説明ステージ")} value={explanation?.diagnostics?.stage} wrap />
                            <Field label={bi("UNIVERSE REVISION", "対象市場リビジョン")} value={explanation?.diagnostics?.universeRevision} wrap />
                            <Field label={bi("MARKET DATA VENUE", "市場データ会場")} value={explanation?.diagnostics?.marketDataVenue} wrap />
                            <Field label={bi("MARKET DATA STATUS", "市場データ状態")} value={explanation?.diagnostics?.marketDataStatus} className={statusClass(explanation?.diagnostics?.marketDataStatus)} wrap />
                            <Field label={bi("SCANNER CYCLE", "スキャナーサイクル")} value={explanation?.diagnostics?.scannerCycleId} wrap />
                            <Field label={bi("RANKING CYCLE", "ランキングサイクル")} value={explanation?.diagnostics?.rankingCycleId} wrap />
                            <Field label={bi("MICROSTRUCTURE EDGE", "マイクロストラクチャー・エッジ")} value={explanation?.diagnostics?.microstructureEdge} wrap />
                            <Field label={bi("DETERMINISTIC / LLM REQUIRED", "決定論 / LLM必須")} value={`${explanation?.deterministic === true ? "DETERMINISTIC" : "UNAVAILABLE"} / ${explanation?.llmRequired === true ? "YES" : "NO"}`} wrap />
                        </div>
                    </div>
                </Accordion>
            </div>

        </section>
    );
}
