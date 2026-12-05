import MoneyManagementNormalVisualOverview from "./MoneyManagementNormalVisualOverview";
import MoneyManagementPropOverview from "./MoneyManagementPropOverview";

export default function MoneyManagementOverviewWorkspace({ applicationProjection, current, gauges, isProp, moneyManagement, monitoring, onOpenAnalysis, onOpenConfiguration, reconciliation, viewAuthority }) {
    return (
        <div className="mm-overview-workspace" data-profile={isProp ? "PROP_CHALLENGE" : "NORMAL_TRADING"}>
            <div className="mm-overview-intro">
                <div>
                    <p className="mm-overview-intro__eyebrow">MM OVERVIEW · {isProp ? "PROP CHALLENGE" : "NORMAL TRADING"}</p>
                    <h1>Money Management Overview（MM総合状況）</h1>
                    <p>保存設定とその効果を確認します。実行時の最終判断はBackend Authorityを優先します。</p>
                </div>
                {!isProp && <button onClick={onOpenConfiguration} type="button">OPEN CONFIGURATION（設定を開く）</button>}
            </div>

            {!isProp && <MoneyManagementNormalVisualOverview
                applicationProjection={applicationProjection}
                current={current}
                gauges={gauges}
                moneyManagement={moneyManagement}
                monitoring={monitoring}
                onOpenAnalysis={onOpenAnalysis}
                onOpenConfiguration={onOpenConfiguration}
                reconciliation={reconciliation}
                viewAuthority={viewAuthority}
            />}

            {isProp && <MoneyManagementPropOverview current={current} />}
        </div>
    );
}
