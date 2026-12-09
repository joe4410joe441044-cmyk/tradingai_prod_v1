import MoneyManagementNormalVisualOverview from "./MoneyManagementNormalVisualOverview";
import MoneyManagementPropOverview from "./MoneyManagementPropOverview";

export default function MoneyManagementOverviewWorkspace({ applicationProjection, authority, current, gauges, isProp, moneyManagement, monitoring, onOpenAnalysis, onOpenConfiguration, propContract, reconciliation, viewAuthority }) {
    return (
        <div className="mm-overview-workspace" data-profile={isProp ? "PROP_CHALLENGE" : "NORMAL_TRADING"} data-prop-screen={isProp ? "OVERVIEW" : undefined}>
            <div className="mm-overview-intro">
                <div>
                    <p className="mm-overview-intro__eyebrow">MM OVERVIEW · {isProp ? "PROP CHALLENGE" : "NORMAL TRADING"}</p>
                    <h1>Money Management Overview（総合概要）</h1>
                    <p>口座・グラフ・有効ルールを優先して表示します。実行判断はBackend Authorityが行います。</p>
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

            {isProp && <MoneyManagementPropOverview authority={authority} contract={propContract} current={current} />}
        </div>
    );
}
