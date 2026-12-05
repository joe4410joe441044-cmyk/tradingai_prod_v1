import { MM_ZONE_TONE } from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function valueText(value, unit) {
    if (value === null || value === undefined || value === "") return { text: "UNKNOWN", unit: null, unavailable: true };
    return { text: String(value), unit: unit ?? null, unavailable: false };
}

function utilization(gauge) {
    const current = Number(gauge.current);
    const limit = Number(gauge.limit);
    if (gauge.current === null || gauge.current === undefined || gauge.current === "" || !Number.isFinite(current) || !Number.isFinite(limit) || limit <= 0) return null;
    return Math.min(100, Math.max(0, (current / limit) * 100));
}

function primaryLabel(gauge) {
    return ["risk-per-trade", "exposure"].includes(gauge.id)
        ? "UTILIZATION（使用率）"
        : "CURRENT（現在値）";
}

function CompactRiskCard({ gauge }) {
    const percent = utilization(gauge);
    const current = valueText(gauge.current, gauge.unit);
    const limit = valueText(gauge.limit, gauge.unit);
    const buffer = valueText(gauge.buffer, gauge.unit);
    const tone = MM_ZONE_TONE[gauge.zone] ?? "unknown";
    const rows = [
        ["Configured（設定値）", gauge.configured, gauge.unit],
        ["Effective（有効値）", gauge.effective, gauge.unit],
        ["Current（現在値）", gauge.current, gauge.unit],
        ["Limit（上限）", gauge.limit, gauge.unit],
        ["Buffer（残余余力）", gauge.buffer, gauge.unit],
    ];
    return (
        <article className={`mm-compact-risk mm-compact-risk--${tone}`} data-gauge-id={gauge.id}>
            <header>
                <div><h3>{gauge.label}</h3><p>{gauge.labelJa}</p></div>
                <MoneyManagementZoneBadge zone={gauge.zone} />
            </header>
            <div className="mm-compact-risk__primary">
                <span>{primaryLabel(gauge)}</span>
                <strong className={current.unavailable ? "mm-value--unavailable" : ""}>{current.text}{current.unit && <small>{current.unit}</small>}</strong>
            </div>
            <div aria-label={`${gauge.label} limit utilization ${percent === null ? "unknown" : `${percent.toFixed(0)} percent`}`} className="mm-compact-risk__meter" data-available={percent !== null} role="img">
                <span className="mm-compact-risk__track">{percent !== null && <i style={{ width: `${percent}%` }} />}</span>
                <b>{percent === null ? "UNKNOWN" : `${percent.toFixed(0)}%`}</b>
            </div>
            <p className="mm-compact-risk__limit">LIMIT（上限） <strong className={limit.unavailable ? "mm-value--unavailable" : ""}>{limit.text}{limit.unit && <small>{limit.unit}</small>}</strong></p>
            <details>
                <summary>ⓘ DETAILS（詳細）</summary>
                <div className="mm-compact-risk__details">
                    <dl>{rows.map(([label, value, unit]) => {
                        const item = valueText(value, unit);
                        return <div key={label}><dt>{label}</dt><dd className={item.unavailable ? "mm-value--unavailable" : ""}>{item.text}{item.unit && <small>{item.unit}</small>}</dd></div>;
                    })}</dl>
                    <p><strong>BUFFER</strong> {buffer.text}{buffer.unit}</p>
                    <p>{gauge.zoneReason}</p>
                    <small>SOURCE {gauge.source} · FRESHNESS {gauge.freshness}</small>
                </div>
            </details>
        </article>
    );
}

export default function MoneyManagementCompactRiskVisualization({ model }) {
    const priorityIds = ["daily-loss", "maximum-drawdown", "risk-per-trade", "exposure"];
    const priority = priorityIds.map((id) => model.main.find((gauge) => gauge.id === id)).filter(Boolean);
    const secondary = model.main.filter((gauge) => !priorityIds.includes(gauge.id));
    return (
        <section aria-label="Compact MM Risk Dashboard" className="mm-compact-risk-dashboard">
            <header className="mm-compact-risk-dashboard__header">
                <div><h3>RISK GAUGES（リスク指標）</h3><p>CurrentとLimit utilizationを分離。UNKNOWNは0%として描画しません。</p></div>
                <span>FRESHNESS {model.freshness}</span>
            </header>
            <div className="mm-compact-risk-grid mm-compact-risk-grid--priority">{priority.map((gauge) => <CompactRiskCard gauge={gauge} key={gauge.id} />)}</div>
            {secondary.length > 0 && <details className="mm-visual-details"><summary>OTHER RISK INDICATORS（その他の指標）</summary><div className="mm-compact-risk-grid">{secondary.map((gauge) => <CompactRiskCard gauge={gauge} key={gauge.id} />)}</div></details>}
        </section>
    );
}
