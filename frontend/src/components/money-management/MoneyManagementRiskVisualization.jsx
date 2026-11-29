import { MoneyManagementRiskGauge } from "./MoneyManagementRiskPrimitives.jsx";

export default function MoneyManagementRiskVisualization({ model }) {
    return (
        <section aria-label="MM Risk Dashboard" className="mm-risk-visualization">
            <header className="mm-section-header">
                <div><h2>MM RISK DASHBOARD（MMリスク状況）</h2><p>Current、Limit、Bufferを分離表示。UNKNOWNはゼロまたはSAFEへ変換しません。</p></div>
                <span className="mm-chip mm-chip--muted">FRESHNESS {model.freshness}</span>
            </header>
            <div className="mm-gauge-grid mm-gauge-grid--primary">{model.main.map((gauge) => <MoneyManagementRiskGauge gauge={gauge} key={gauge.id} />)}</div>
            <details className="mm-disclosure mm-expanded-gauges">
                <summary>ALL RISK GAUGES（全リスクゲージ） · ADDITIONAL METRICS（追加指標）</summary>
                <div className="mm-disclosure__content"><div className="mm-gauge-grid mm-gauge-grid--compact">{model.expanded.map((gauge) => <MoneyManagementRiskGauge gauge={gauge} key={gauge.id} />)}</div></div>
            </details>
        </section>
    );
}
