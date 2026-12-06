import { lazy, Suspense } from "react";

import MoneyManagementCardShell from "./MoneyManagementCardShell";
import MoneyManagementPositionSizingCard from "./MoneyManagementPositionSizingCard";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

const MoneyManagementSimulationCard = lazy(
    () => import("./MoneyManagementSimulationCard"),
);
const MoneyManagementScenarioComparison = lazy(
    () => import("./MoneyManagementScenarioComparison"),
);

export default function MoneyManagementSimulationWorkspace({
    configuration,
    viewModel,
}) {
    return (
        <div className="mm-simulation-workspace">
            <div className="mm-operation-notice">
                <strong>SIMULATION ONLY · NOT RUNTIME APPLIED（シミュレーション専用・取引には未適用）</strong>
                <p>
                    NO RUNTIME / CONFIG / ORDER SIDE EFFECTS。NO RUNTIME / CONFIG / ORDER SIDE EFFECTS。POST /api/money-management/simulation を再利用します。
                    SimulationのCompoundingはRuntime設定とは別スコープです。
                </p>
                <MoneyManagementZoneBadge label="READ-ONLY" zone="SAFE_ZONE" />
            </div>
            <section aria-label="Before / After Risk">
                <h2>Before / After Risk</h2>
                <p className="mm-phase-note">NOT IMPLEMENTED。保存値と変更後のリスクを並べる専用比較はありません。下の結果はSimulationであり、Runtime実績ではありません。</p>
            </section>
            <section aria-label="Capital Impact">
                <h2>Capital Impact</h2>
                <h2>Drawdown Projection</h2>
                <p className="mm-phase-note">Capital Curve と Drawdown Curve はSimulation結果です。取得済みの実績曲線とは別です。</p>
                <Suspense fallback={(
                    <MoneyManagementCardShell loading title="Simulation" />
                )}>
                    <MoneyManagementSimulationCard configuration={configuration} />
                </Suspense>
            </section>
            <section aria-label="Scenario Comparison">
                <h2>Scenario Comparison</h2>
                <Suspense fallback={(
                    <MoneyManagementCardShell loading title="Scenario Comparison" />
                )}>
                    <MoneyManagementScenarioComparison configuration={configuration} />
                </Suspense>
            </section>
            <section aria-label="Risk Reduction">
                <h2>Risk Reduction</h2>
                <p className="mm-phase-note">NOT IMPLEMENTED。削減後のリスクを算出する機能はありません。架空の削減結果は表示しません。</p>
                <MoneyManagementPositionSizingCard viewModel={viewModel} />
            </section>
        </div>
    );
}
