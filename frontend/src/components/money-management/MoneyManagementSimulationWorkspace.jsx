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
                <strong>ISOLATED SIMULATION — NO RUNTIME / CONFIG / ORDER SIDE EFFECTS</strong>
                <p>
                    POST /api/money-management/simulation を再利用します。
                    SimulationのCompoundingはRuntime設定とは別スコープです。
                </p>
                <MoneyManagementZoneBadge label="READ-ONLY" zone="SAFE_ZONE" />
            </div>
            <Suspense fallback={(
                <MoneyManagementCardShell loading title="Simulation" />
            )}>
                <MoneyManagementSimulationCard configuration={configuration} />
            </Suspense>
            <Suspense fallback={(
                <MoneyManagementCardShell loading title="Scenario Comparison" />
            )}>
                <MoneyManagementScenarioComparison configuration={configuration} />
            </Suspense>
            <MoneyManagementPositionSizingCard viewModel={viewModel} />
        </div>
    );
}
