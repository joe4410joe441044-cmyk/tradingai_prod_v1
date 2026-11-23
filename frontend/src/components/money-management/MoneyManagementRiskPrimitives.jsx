import {
    MM_ZONE,
    MM_ZONE_LABEL,
    MM_ZONE_TONE,
} from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";

const ZONE_SHORT = Object.freeze({
    [MM_ZONE.SAFE]: "SAFE",
    [MM_ZONE.CAUTION]: "CAUTION",
    [MM_ZONE.DANGER]: "DANGER",
    [MM_ZONE.TOO_STRICT]: "TOO STRICT",
    [MM_ZONE.UNKNOWN]: "UNKNOWN",
});

export function MoneyManagementZoneBadge({
    zone,
    label = null,
    showJapanese = false,
}) {
    const tone = MM_ZONE_TONE[zone] ?? "unknown";
    const text = label ?? ZONE_SHORT[zone] ?? "UNKNOWN";
    return (
        <span
            className={`mm-zone-badge mm-zone-badge--${tone}`}
            data-zone={zone ?? MM_ZONE.UNKNOWN}
        >
            {text}
            {showJapanese && (
                <small>{MM_ZONE_LABEL[zone] ?? MM_ZONE_LABEL[MM_ZONE.UNKNOWN]}</small>
            )}
        </span>
    );
}

function valueText(value, unit) {
    if (value === null || value === undefined || value === "") {
        return Object.freeze({ text: "UNKNOWN", unavailable: true, unit: null });
    }
    return Object.freeze({
        text: String(value),
        unavailable: false,
        unit: unit ?? null,
    });
}

function meterPercent(gauge) {
    const current = Number(gauge.current);
    const limit = Number(gauge.limit);
    if (!Number.isFinite(current) || !Number.isFinite(limit) || limit <= 0) {
        return null;
    }
    return Math.min(100, Math.max(0, (current / limit) * 100));
}

export function MoneyManagementRiskGauge({ gauge }) {
    const percent = meterPercent(gauge);
    const tone = MM_ZONE_TONE[gauge.zone] ?? "unknown";
    const rows = [
        ["Configured（設定値）", gauge.configured, gauge.unit, "CONFIGURED"],
        ["Effective（有効値）", gauge.effective, gauge.unit, "EFFECTIVE"],
        ["Current（現在値）", gauge.current, gauge.unit, "CURRENT"],
        ["Limit（上限）", gauge.limit, gauge.unit, "LIMIT"],
        ["Buffer（残余余力）", gauge.buffer, gauge.unit, "BUFFER"],
    ];
    return (
        <article
            className={`mm-gauge mm-gauge--${tone}`}
            data-gauge-id={gauge.id}
        >
            <header className="mm-gauge__header">
                <div>
                    <h3 className="mm-gauge__title">{gauge.label}</h3>
                    <p className="mm-gauge__subtitle">{gauge.labelJa}</p>
                </div>
                <MoneyManagementZoneBadge showJapanese zone={gauge.zone} />
            </header>
            <div
                aria-label={`${gauge.label} utilization ${percent === null ? "unknown" : `${percent.toFixed(0)} percent`}`}
                className="mm-gauge__meter"
                role="img"
            >
                <span
                    className="mm-gauge__meter-fill"
                    style={{
                        "--mm-gauge-angle": `${((percent ?? 0) / 100) * 180}deg`,
                        "--mm-gauge-needle": `${-90 + ((percent ?? 0) / 100) * 180}deg`,
                    }}
                >
                    <span className="mm-gauge__needle" />
                </span>
                <strong>{percent === null ? "UNKNOWN" : `${percent.toFixed(0)}%`}</strong>
                {percent === null && <span className="mm-gauge__meter-unknown">NO METRIC</span>}
            </div>
            <dl className="mm-gauge__values">
                {rows.map(([label, value, unit, kind]) => {
                    const display = valueText(value, unit);
                    return (
                        <div
                            className={`mm-gauge__value mm-gauge__value--${kind.toLowerCase()}`}
                            key={label}
                        >
                            <dt>{label}</dt>
                            <dd className={display.unavailable ? "mm-value--unavailable" : ""}>
                                {display.text}
                                {display.unit && <small>{display.unit}</small>}
                            </dd>
                        </div>
                    );
                })}
            </dl>
            <p className="mm-gauge__reason"><strong>WHY THIS ZONE?（この判定の理由）</strong> {gauge.zoneReason}</p>
            <p className="mm-gauge__meta">
                <span>SOURCE {gauge.source}</span>
                <span>FRESHNESS {gauge.freshness}</span>
                {gauge.evaluatedAt && (
                    <span>EVALUATED {gauge.evaluatedAt}</span>
                )}
            </p>
        </article>
    );
}
