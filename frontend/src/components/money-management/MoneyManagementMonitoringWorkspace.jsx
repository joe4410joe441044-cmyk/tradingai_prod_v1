import MoneyManagementCapitalDrawdownSection from "./MoneyManagementCapitalDrawdownSection";
import MoneyManagementMonitoringView from "./MoneyManagementMonitoringView";
import MoneyManagementRiskStateCard from "./MoneyManagementRiskStateCard";
import MoneyManagementRuntimeSummarySection from "./MoneyManagementRuntimeSummarySection";
import MoneyManagementTopSummarySection from "./MoneyManagementTopSummarySection";
import { MM_PROFILE } from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import { createMonitoringViewModel } from "../../features/money-management/view/moneyManagementMonitoringViewModel.js";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function DecisionRow({ label, value, tone = "muted" }) {
    return (
        <div className="mm-decision-row">
            <dt>{label}</dt>
            <dd>
                {tone === "muted"
                    ? <span className="mm-value--unavailable">{value}</span>
                    : <MoneyManagementZoneBadge label={value} zone={tone} />}
            </dd>
        </div>
    );
}

function rowText(rows, label) {
    const value = (rows ?? []).find((row) => row.label === label)?.value;
    if (!value || value.unavailable || value.text == null || value.text === "") return "—";
    return value.unit ? `${value.text} ${value.unit}` : value.text;
}

function PrimaryMetric({ label, state = "neutral", value }) {
    return (
        <article data-state={state}>
            <span>{label}</span>
            <strong>{value}</strong>
        </article>
    );
}

export default function MoneyManagementMonitoringWorkspace({
    current,
    gauges,
    monitoring,
    onSelect,
    profile,
    runtime,
    viewAuthority,
    viewModel,
}) {
    // Capital / Risk / Exposure / Performance on the Monitoring tab must come
    // from the selected PAPER or LIVE monitoring snapshot, never from the
    // other authority's runtime status.
    const monitoringViewModel = createMonitoringViewModel(monitoring);
    const provenance = monitoring?.provenance ?? null;
    const savedGlobal = provenance
        ? provenance.savedGlobalEnabled === true
            ? "ON"
            : provenance.savedGlobalEnabled === false
                ? "OFF"
                : "UNKNOWN"
        : "UNKNOWN";
    const blocker = current?.rootBlocker ?? "UNKNOWN";
    const mmBlock = monitoring?.currentMMBlock ?? "UNKNOWN";
    const activeRules = Array.isArray(provenance?.effectiveRules)
        ? String(provenance.effectiveRules.length)
        : "未取得";
    const realized = monitoringViewModel.performance[0];
    const realizedText = realized?.value?.unavailable || realized?.value?.text == null
        ? "—"
        : realized.value.unit
            ? `${realized.value.text} ${realized.value.unit}`
            : realized.value.text;
    const blockState = blocker !== "NONE" && blocker !== "UNKNOWN" && blocker !== "—"
        ? "danger"
        : "neutral";
    const decisionIsCurrent = current?.freshness === "FRESH"
        && current?.decisionAuthority !== "LAST_RECORDED";
    return (
        <div className="mm-monitoring-workspace">
            <p className="mm-operation-notice" role="status">監視値は選択中のAuthorityだけを使います。未取得は — です。</p>
            {profile === MM_PROFILE.PROP_CHALLENGE && (
                <div className="mm-operation-notice">
                    <strong>PROP MONITORING AUTHORITY NOT CONNECTED</strong>
                    <p>
                        以下はNORMAL MMのPAPER / LIVE Monitoring参照です。
                        PROP契約に対する監視・判定ではありません。
                    </p>
                </div>
            )}
            <section aria-label="Monitoring primary values" className="mm-monitor-primary">
                <PrimaryMetric label="Account / Capital" value={rowText(monitoringViewModel.capital, "Equity")} />
                <PrimaryMetric label="Profit & Loss" value={realizedText} />
                <PrimaryMetric label="Drawdown" value={rowText(monitoringViewModel.performance, "Drawdown")} />
                <PrimaryMetric label="Active Rules" value={activeRules} />
                <PrimaryMetric label="Risk / Exposure" value={rowText(monitoringViewModel.exposure, "Exposure Utilization")} />
                <PrimaryMetric label="BLOCK / WARNING" state={blockState} value={`${blocker} / ${mmBlock}`} />
                <PrimaryMetric label="Remaining Risk Capacity" value={rowText(monitoringViewModel.riskSummary.rows, "Risk Budget Remaining")} />
            </section>
            <section aria-label="Stop and restart" className="mm-monitor-stop">
                <h2>STOP / RESTART</h2>
                <p>停止理由: {blocker}</p>
                <p>解除条件: このMonitoring応答に解除条件はありません。推測しません。</p>
                <p>再開方法: このMonitoring応答に再開手順はありません。推測しません。</p>
            </section>
            <section className="mm-decision-panel" aria-label="Runtime decision authority">
                <header className="mm-section-header">
                    <div>
                        <h2>RUNTIME DECISION AUTHORITY</h2>
                        <p>Monitoring Viewは取引Authorityではありません。</p>
                    </div>
                    <span className="mm-chip mm-chip--muted">
                        {current.decisionAuthority} / {current.freshness}
                    </span>
                </header>
                {!decisionIsCurrent && (
                    <p className="mm-current-field__note">
                        このEntry Permissionは現在の取引可否ではありません。FreshnessがFRESHでない、またはDecision AuthorityがLAST_RECORDEDの値は過去または未確認です。Root Blockerは推測しません。
                    </p>
                )}
                <dl className="mm-decision-grid">
                    <DecisionRow label="Risk State" value={viewModel.riskState.state.text} />
                    <DecisionRow
                        label={decisionIsCurrent ? "Entry Permission" : "Entry Permission（LAST RECORDED）"}
                        value={viewModel.riskState.entryPermission.text}
                        tone={decisionIsCurrent
                            ? (viewModel.riskState.entryPermission.variant === "safe"
                                ? "SAFE_ZONE"
                                : viewModel.riskState.entryPermission.variant === "warning"
                                    ? "CAUTION_ZONE"
                                    : "DANGER_ZONE")
                            : "muted"}
                    />
                    <DecisionRow label="Root Blocker" value={current.rootBlocker} />
                    <DecisionRow label="Decision Authority" value={current.decisionAuthority} />
                    <DecisionRow label="Decision Evaluated At" value={gauges.evaluatedAt ?? "UNKNOWN"} />
                    <DecisionRow label="Freshness" value={current.freshness} />
                    <DecisionRow label="Recovery State" value={runtime?.recoveryRequired === true
                        ? "RECOVERY_REQUIRED"
                        : runtime?.recoveryRequired === false ? "NOT_REQUIRED" : "UNKNOWN"} />
                    <DecisionRow label="Account Survival Buffer" value={gauges.zones.accountSurvival} />
                </dl>
            </section>

            <MoneyManagementMonitoringView
                data={monitoring}
                onSelect={onSelect}
                runtime={runtime}
                viewAuthority={viewAuthority}
            />
            <MoneyManagementCapitalDrawdownSection
                history={monitoring}
                riskPrimary
                viewAuthority={viewAuthority}
            />
            <details className="mm-monitor-secondary">
                <summary>詳細サマリー（重複する内訳）</summary>
                <section
                    aria-label="Authority provenance"
                    className="mm-decision-panel"
                    data-testid="mm-authority-provenance"
                >
                    <header className="mm-section-header">
                        <div>
                            <h2>AUTHORITY PROVENANCE</h2>
                            <p>SAVED / EFFECTIVE / EXECUTED は別Authorityです。LAST_KNOWNをCURRENTとして表示しません。</p>
                        </div>
                    </header>
                    <dl className="mm-decision-grid">
                        <DecisionRow label="Saved Revision" value={provenance?.savedRevision ?? "UNKNOWN"} />
                        <DecisionRow label="Saved Global MM" value={savedGlobal} />
                        <DecisionRow label="Runtime Mode" value={provenance?.runtimeMode ?? "UNKNOWN"} />
                        <DecisionRow label="Runtime Available" value={provenance ? (provenance.runtimeAvailable ? "YES" : "NO") : "UNKNOWN"} />
                        <DecisionRow label="Effective Revision" value={provenance?.effectiveRevision ?? "UNKNOWN"} />
                        <DecisionRow label="Effective Rules" value={activeRules === "未取得" ? "UNKNOWN" : activeRules} />
                        <DecisionRow label="Executed Authority" value={provenance?.executionAuthority ?? "UNKNOWN"} />
                        <DecisionRow label="Executed Decision" value={provenance?.executionDecision ?? "UNKNOWN"} />
                        <DecisionRow label="Executed At" value={provenance?.executionTimestamp ?? "UNKNOWN"} />
                        <DecisionRow label="Current Runtime" value={monitoring?.currentRuntime ?? "UNKNOWN"} />
                        <DecisionRow label="Current MM Block" value={mmBlock} />
                    </dl>
                </section>
                <MoneyManagementTopSummarySection viewModel={monitoringViewModel} />
                <MoneyManagementRuntimeSummarySection viewModel={viewModel} />
                <MoneyManagementRiskStateCard viewModel={viewModel} />
            </details>
        </div>
    );
}
