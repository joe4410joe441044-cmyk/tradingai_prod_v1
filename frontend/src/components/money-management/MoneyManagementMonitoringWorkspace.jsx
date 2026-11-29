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
    return (
        <div className="mm-monitoring-workspace">
            {profile === MM_PROFILE.PROP_CHALLENGE && (
                <div className="mm-operation-notice">
                    <strong>PROP MONITORING AUTHORITY NOT CONNECTED</strong>
                    <p>
                        以下はNORMAL MMのPAPER / LIVE Monitoring参照です。
                        PROP契約に対する監視・判定ではありません。
                    </p>
                </div>
            )}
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
                <dl className="mm-decision-grid">
                    <DecisionRow label="Risk State" value={viewModel.riskState.state.text} />
                    <DecisionRow
                        label="Entry Permission"
                        value={viewModel.riskState.entryPermission.text}
                        tone={
                            viewModel.riskState.entryPermission.variant === "safe"
                                ? "SAFE_ZONE"
                                : viewModel.riskState.entryPermission.variant === "warning"
                                    ? "CAUTION_ZONE"
                                    : "DANGER_ZONE"
                        }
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
                    <DecisionRow label="Effective Rules" value={Array.isArray(provenance?.effectiveRules) ? String(provenance.effectiveRules.length) : "UNKNOWN"} />
                    <DecisionRow label="Executed Authority" value={provenance?.executionAuthority ?? "UNKNOWN"} />
                    <DecisionRow label="Executed Decision" value={provenance?.executionDecision ?? "UNKNOWN"} />
                    <DecisionRow label="Executed At" value={provenance?.executionTimestamp ?? "UNKNOWN"} />
                    <DecisionRow label="Current Runtime" value={monitoring?.currentRuntime ?? "UNKNOWN"} />
                    <DecisionRow label="Current MM Block" value={monitoring?.currentMMBlock ?? "UNKNOWN"} />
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
                viewAuthority={viewAuthority}
            />
            <MoneyManagementTopSummarySection viewModel={monitoringViewModel} />
            <MoneyManagementRuntimeSummarySection viewModel={viewModel} />
            <MoneyManagementRiskStateCard viewModel={viewModel} />
        </div>
    );
}
