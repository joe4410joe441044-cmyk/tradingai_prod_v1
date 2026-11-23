import { MoneyManagementRiskGauge } from "./MoneyManagementRiskPrimitives.jsx";

export default function MoneyManagementRiskVisualization({ model }) {
    return (
        <section
            aria-label="MM Risk Visualization"
            className="mm-risk-visualization"
        >
            <header className="mm-section-header">
                <div>
                    <h2>MM RISK VISUALIZATION（MMリスク可視化）</h2>
                    <p>
                        SETTING_SAFETY / LIMIT_UTILIZATION / SURVIVAL_BUFFER。
                        UNKNOWNはSAFEへ変換しません。
                    </p>
                </div>
                <span className="mm-chip mm-chip--muted">
                    FRESHNESS {model.freshness}
                </span>
            </header>

            <div className="mm-gauge-grid">
                {model.main.map((gauge) => (
                    <MoneyManagementRiskGauge gauge={gauge} key={gauge.id} />
                ))}
            </div>

            <details className="mm-disclosure mm-expanded-gauges">
                <summary>
                    ALL RISK GAUGES（全リスクゲージ詳細）
                </summary>
                <div className="mm-disclosure__content">
                    <div className="mm-gauge-grid mm-gauge-grid--compact">
                        {model.expanded.map((gauge) => (
                            <MoneyManagementRiskGauge
                                gauge={gauge}
                                key={gauge.id}
                            />
                        ))}
                    </div>
                </div>
            </details>
        </section>
    );
}
