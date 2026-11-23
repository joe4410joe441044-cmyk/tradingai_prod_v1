import MoneyManagementApplicationProjectionCard from "./MoneyManagementApplicationProjectionCard";
import MoneyManagementCurrentConfiguration from "./MoneyManagementCurrentConfiguration";
import MoneyManagementOverviewEffectSummary from "./MoneyManagementOverviewEffectSummary";
import { MoneyManagementOverviewCard, MoneyManagementOverviewSection } from "./MoneyManagementOverviewPrimitives";
import MoneyManagementPropOverview from "./MoneyManagementPropOverview";
import MoneyManagementRiskVisualization from "./MoneyManagementRiskVisualization";

function AuthorityDetails({ current, reconciliation }) {
    const rows = [
        ["Backend Authority（バックエンド権限）", current.decisionAuthority],
        ["Runtime Source（実行時データソース）", current.fields?.[0]?.source ?? "UNKNOWN（不明）"],
        ["Data Freshness（データ鮮度）", current.freshness],
        ["Active Blockers（有効なブロック要因）", reconciliation.blockers.join(" · ") || "NONE REPORTED（報告なし）"],
        ["Warning Reasons（警告理由）", reconciliation.warnings.join(" · ") || "NONE REPORTED（報告なし）"],
        ["Configuration Provenance（設定値の出所）", current.fields?.[0]?.provenance ?? "UNKNOWN（不明）"],
    ];
    return (
        <details className="mm-overview-authority">
            <summary><span>MM AUTHORITY &amp; RUNTIME DETAILS（MM権限・実行時詳細）</span><small>VIEW AUDIT DETAILS（監査詳細を表示）</small></summary>
            <div className="mm-overview-authority__body">
                <dl>{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
                <p>Historical / Current、Saved / Effective、Configuration / RuntimeのAuthorityを統合しません。</p>
            </div>
        </details>
    );
}

function StatusSummary({ applicationProjection, current, moneyManagement, reconciliation }) {
    const isCurrent = current.decisionAuthority === "CURRENT_EVALUATION";
    const runtimeRisk = isCurrent ? moneyManagement.status?.riskState ?? "UNKNOWN" : "UNKNOWN";
    const riskTone = current.statusLabel?.tone ?? "unknown";
    const cards = [
        { label: "Runtime Mode", labelJa: "実行モード", value: moneyManagement.status?.mode ?? "UNKNOWN", tone: isCurrent ? "profile" : "unknown" },
        { label: "MM Status", labelJa: "MM状態", value: current.mmStatus, tone: riskTone },
        { label: "Risk Level", labelJa: "リスク状態", value: runtimeRisk, tone: riskTone },
        { label: "Configuration", labelJa: "保存設定", value: applicationProjection.application.saved, tone: applicationProjection.application.saved === "UNKNOWN" ? "unknown" : "profile" },
        { label: "Runtime Applied", labelJa: "実行時適用", value: `${applicationProjection.application.effectiveProfile} / ${applicationProjection.application.effectiveStatus}`, tone: isCurrent ? "safe" : "unknown" },
        { label: "Data Freshness", labelJa: "データ鮮度", value: current.freshness, tone: current.freshness === "FRESH" ? "safe" : current.freshness === "STALE" ? "caution" : "unknown" },
    ];
    return (
        <MoneyManagementOverviewSection badge={reconciliation.preview.active ? <span className="mm-chip mm-chip--caution">UNSAVED CHANGES（未保存）</span> : null} title="MM STATUS SUMMARY" titleJa="MM状態サマリー">
            {reconciliation.blockers.length > 0 && <div className="mm-overview-blocker" role="alert"><strong>TRADING BLOCKER（取引ブロック）</strong><span>{reconciliation.blockers.join(" · ")}</span></div>}
            <div aria-label="MM status summary cards" className="mm-overview-card-grid">{cards.map((card) => <MoneyManagementOverviewCard key={card.label} {...card} />)}</div>
        </MoneyManagementOverviewSection>
    );
}

export default function MoneyManagementOverviewWorkspace({ applicationProjection, current, gauges, isProp, moneyManagement, onOpenAnalysis, onOpenConfiguration, reconciliation }) {
    const riskDashboard = !isProp && <MoneyManagementRiskVisualization model={gauges} />;
    return (
        <div className="mm-overview-workspace" data-profile={isProp ? "PROP_CHALLENGE" : "NORMAL_TRADING"}>
            <div className="mm-overview-intro">
                <div>
                    <p className="mm-overview-intro__eyebrow">MM OVERVIEW · {isProp ? "PROP CHALLENGE" : "NORMAL TRADING"}</p>
                    <h1>Money Management Overview（MM総合状況）</h1>
                    <p>重要な状態を先に表示し、技術情報と監査情報は必要なときだけ展開します。</p>
                </div>
                {!isProp && <button onClick={onOpenConfiguration} type="button">OPEN CONFIGURATION（設定を開く）</button>}
            </div>

            {!isProp && <>
                <StatusSummary applicationProjection={applicationProjection} current={current} moneyManagement={moneyManagement} reconciliation={reconciliation} />
                <MoneyManagementCurrentConfiguration model={current} onOpenConfiguration={onOpenConfiguration} onReset={moneyManagement.resetConfigurationDraft} onSave={moneyManagement.saveConfiguration} overviewOnly reconciliation={reconciliation} />
                {riskDashboard}
                <MoneyManagementOverviewEffectSummary model={applicationProjection} />
                <MoneyManagementApplicationProjectionCard model={applicationProjection} moneyManagement={moneyManagement} onOpenAnalysis={onOpenAnalysis} overviewOnly />
                <AuthorityDetails current={current} reconciliation={reconciliation} />
            </>}

            {isProp && <MoneyManagementPropOverview current={current} />}
        </div>
    );
}
