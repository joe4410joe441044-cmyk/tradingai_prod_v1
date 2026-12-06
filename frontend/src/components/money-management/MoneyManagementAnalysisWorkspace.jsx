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
            <header className="mm-section-header"><div><h2>Profit / Loss Analysis（損益分析）</h2><p>取得できる統計だけを表示します。Simulation結果は混ぜません。</p></div></header>
            <section className="mm-analysis-cards">
                <StatisticsCard viewModel={viewModel} />
                <ProjectionCard viewModel={viewModel} />
            </section>
            <section aria-label="Historical Performance">
                <h2>Historical Performance</h2>
                <p className="mm-phase-note">Runtime履歴です。データが無い場合は既存の空状態を表示します。</p>
                <Suspense fallback={(
                    <MoneyManagementCardShell loading title="Runtime History" />
                )}>
                    <MoneyManagementRuntimeHistoryCard />
                </Suspense>
            </section>
            <section aria-label="Drawdown Analysis">
                <h2>Drawdown Analysis</h2>
                <h2>Period Comparison</h2>
                <p className="mm-phase-note">期間比較は取得済み履歴のAnalyticsです。履歴が無い場合は空状態です。Simulationデータは使いません。</p>
                <details className="mm-disclosure" open>
                    <summary>Profit / Loss Analysis（資産・ドローダウン）</summary>
                    <div className="mm-disclosure__content">
                        <Suspense fallback={(
                            <MoneyManagementCardShell loading title="Analytics" />
                        )}>
                            <MoneyManagementAnalyticsSection viewAuthority={viewAuthority} />
                        </Suspense>
                    </div>
                </details>
            </section>
            <section aria-label="Risk Efficiency">
                <h2>Risk Efficiency</h2>
                <p className="mm-phase-note">NOT IMPLEMENTED。リスク効率の算出はありません。</p>
            </section>
        </div>
    );
}
