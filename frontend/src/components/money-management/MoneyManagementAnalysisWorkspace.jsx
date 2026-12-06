import { lazy, Suspense } from "react";

import MoneyManagementCardShell from "./MoneyManagementCardShell";
import { ProjectionCard, StatisticsCard } from "./MoneyManagementMetricsCards";

const MoneyManagementRuntimeHistoryCard = lazy(
    () => import("./MoneyManagementRuntimeHistoryCard"),
);
const MoneyManagementAnalyticsSection = lazy(
    () => import("./MoneyManagementAnalyticsSection"),
);

export default function MoneyManagementAnalysisWorkspace({
    viewAuthority,
    viewModel,
}) {
    return (
        <div className="mm-analysis-workspace">
            <section className="mm-analysis-cards">
                <StatisticsCard viewModel={viewModel} />
                <ProjectionCard viewModel={viewModel} />
            </section>
            <Suspense fallback={(
                <MoneyManagementCardShell loading title="Runtime History" />
            )}>
                <MoneyManagementRuntimeHistoryCard />
            </Suspense>
            <details className="mm-disclosure" open>
                <summary>Profit / Loss Analysis（損益分析）</summary>
                <div className="mm-disclosure__content">
                    <Suspense fallback={(
                        <MoneyManagementCardShell loading title="Analytics" />
                    )}>
                        <MoneyManagementAnalyticsSection viewAuthority={viewAuthority} />
                    </Suspense>
                </div>
            </details>
        </div>
    );
}
