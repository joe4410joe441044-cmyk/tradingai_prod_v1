import MoneyManagementApplicationProjectionCard from "./MoneyManagementApplicationProjectionCard";
import MoneyManagementCurrentConfiguration from "./MoneyManagementCurrentConfiguration";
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
            <summary>
                <span>MM AUTHORITY &amp; RUNTIME DETAILS（MM権限・実行時詳細）</span>
                <small>監査情報を表示</small>
            </summary>
            <div className="mm-overview-authority__body">
                <dl>
                    {rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
                </dl>
                <p>Rule Interaction（ルール間の関係）とRuntime Details（実行時詳細）は、上のCurrent MM Configuration内のDETAILSから確認できます。</p>
            </div>
        </details>
    );
}

export default function MoneyManagementOverviewWorkspace({
    applicationProjection,
    current,
    gauges,
    isProp,
    moneyManagement,
    onOpenAnalysis,
    onOpenConfiguration,
    reconciliation,
}) {
    return (
        <div className="mm-overview-workspace">
            <div className="mm-overview-intro">
                <div>
                    <p className="mm-overview-intro__eyebrow">MM OVERVIEW</p>
                    <h1>Money Management Overview（MM総合状況）</h1>
                    <p>保存済み設定、Runtime適用状況、編集中の差分、リスク状態を一画面で確認します。</p>
                </div>
                <button onClick={onOpenConfiguration} type="button">OPEN CONFIGURATION（設定を開く）</button>
            </div>

            <MoneyManagementCurrentConfiguration
                model={current}
                onOpenConfiguration={onOpenConfiguration}
                onReset={moneyManagement.resetConfigurationDraft}
                onSave={moneyManagement.saveConfiguration}
                overviewOnly
                reconciliation={reconciliation}
            />

            <MoneyManagementApplicationProjectionCard
                model={applicationProjection}
                moneyManagement={moneyManagement}
                onOpenAnalysis={onOpenAnalysis}
                overviewOnly
            />

            {!isProp && <MoneyManagementRiskVisualization model={gauges} />}
            {isProp && (
                <div className="mm-prop-visualization-unavailable">
                    <h2>MM RISK VISUALIZATION（MMリスク可視化）</h2>
                    <p>PROP Contract AuthorityはMM/Executionへ未接続です。NORMAL MMのGaugeをPROPの実行状態として表示しません。</p>
                </div>
            )}

            <AuthorityDetails current={current} reconciliation={reconciliation} />
        </div>
    );
}
