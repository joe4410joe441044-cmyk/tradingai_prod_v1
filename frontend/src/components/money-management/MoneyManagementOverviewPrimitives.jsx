export function MoneyManagementOverviewCard({
    label,
    labelJa,
    value,
    tone = "unknown",
    note = null,
}) {
    const displayValue = value === null || value === undefined || value === ""
        ? "UNKNOWN"
        : String(value);
    return (
        <article className="mm-overview-card" data-tone={tone}>
            <span className="mm-overview-card__label">{label}</span>
            {labelJa && <span className="mm-overview-card__label-ja">（{labelJa}）</span>}
            <strong>{displayValue}</strong>
            {note && <small>{note}</small>}
        </article>
    );
}

export function MoneyManagementOverviewSection({
    title,
    titleJa,
    description = null,
    badge = null,
    children,
    className = "",
}) {
    return (
        <section className={`mm-overview-section ${className}`.trim()}>
            <header className="mm-overview-section__header">
                <div>
                    <h2>{title}<span>（{titleJa}）</span></h2>
                    {description && <p>{description}</p>}
                </div>
                {badge}
            </header>
            {children}
        </section>
    );
}
