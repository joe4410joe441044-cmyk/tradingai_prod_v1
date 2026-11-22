import { useState } from "react";

function StatusGrid({ application }) {
    const rows = [
        ["SELECTED PROFILE", application.profile],
        ["SAVED CONFIGURATION", application.saved],
        ["RUNTIME EFFECTIVE", `${application.effectiveProfile} / ${application.effectiveStatus}`],
        ["PENDING CHANGES", application.pendingChanges],
        ["LAST SAVED", application.lastSaved],
        ["RUNTIME CONFIRMED", application.lastRuntimeConfirmation],
    ];
    return (
        <dl className="mm-application-status-grid">
            {rows.map(([label, value]) => (
                <div key={label}><dt>{label}</dt><dd>{value}</dd></div>
            ))}
        </dl>
    );
}

function SettingsComparison({ settings }) {
    return (
        <div className="mm-application-table-wrap">
            <table className="mm-application-table">
                <thead><tr><th>MM Setting</th><th>State</th><th>Saved</th><th>Effective</th><th>Editing</th><th>Difference</th></tr></thead>
                <tbody>
                    {settings.map((row) => (
                        <tr className={row.changed ? "is-changed" : ""} key={`${row.label}-${row.derived ? "derived" : "base"}`}>
                            <th scope="row"><span>{row.label}</span><small>{row.source} / {row.freshness}</small></th>
                            <td>{row.state}</td>
                            <td>{row.saved}<small>{row.saved !== "UNKNOWN" && row.saved !== "NOT_CONNECTED" ? row.unit : ""}</small></td>
                            <td>{row.effective}<small>{row.effective !== "UNKNOWN" && row.effective !== "NOT_CONNECTED" ? row.unit : ""}</small></td>
                            <td>{row.editing}<small>{row.editing !== "UNKNOWN" && row.editing !== "NOT_CONNECTED" ? row.unit : ""}</small></td>
                            <td>{row.difference}</td>
                        </tr>
                    ))}
                </tbody>
            </table>
        </div>
    );
}

function ProjectionRows({ projection }) {
    return (
        <section aria-label="Projected MM values" className="mm-projection-values">
            <header>
                <div><h3>PROJECTED MM VALUES</h3><p>純粋な数学的試算。保存・Runtime変更・注文は行いません。</p></div>
                <span>CAPITAL {projection.capital} USDT · {projection.capitalSource}</span>
            </header>
            <div className="mm-projection-grid">
                {projection.rows.map((row) => (
                    <article key={row.key}>
                        <h4>{row.label}</h4>
                        <p><span>SAVED</span><strong>{row.saved}{row.unit && row.saved !== "UNKNOWN" ? ` ${row.unit}` : ""}</strong></p>
                        <p><span>EDITING</span><strong>{row.editing}{row.unit && !["UNKNOWN", "NOT PROJECTED"].includes(row.editing) ? ` ${row.unit}` : ""}</strong></p>
                        <p><span>DIFFERENCE</span><strong>{row.difference}{row.unit && !["UNKNOWN", "NOT PROJECTED"].includes(row.difference) ? ` ${row.unit}` : ""}</strong></p>
                        <small>{row.authority}</small>
                    </article>
                ))}
            </div>
        </section>
    );
}

export default function MoneyManagementApplicationProjectionCard({
    model,
    moneyManagement,
}) {
    const [detailsOpen, setDetailsOpen] = useState(false);
    const [feedback, setFeedback] = useState(null);
    const dirty = model.preview.active;
    const isConnected = model.application.effectiveProfile !== "NOT_CONNECTED";
    const isReadOnlyPreview = Boolean(moneyManagement.isReadOnlyPreview);

    const discard = () => {
        moneyManagement.resetConfigurationDraft();
        setFeedback("UNSAVED CHANGES DISCARDED");
    };
    const validate = () => {
        setFeedback(model.validation.valid
            ? "VALIDATION PASS — draft is locally valid; Runtime effectiveness is unchanged."
            : `VALIDATION BLOCKED — ${model.validation.status}`);
        setDetailsOpen(true);
    };
    const save = async () => {
        setFeedback(null);
        const result = await moneyManagement.saveConfiguration();
        setFeedback(result?.ok
            ? "CONFIGURATION SAVED — Runtime effective status remains separately reported."
            : result?.readOnlyPreview
                ? "READ-ONLY PREVIEW — no configuration request was sent."
                : "SAVE NOT COMPLETED — review validation or revision conflict details.");
    };

    return (
        <section aria-label="MM configuration application and effect projection" className="mm-application-projection">
            <header className="mm-application-projection__header">
                <div><h2>{model.title}</h2><p>{model.titleJa}</p></div>
                <div className="mm-current-config__badges">
                    <span className="mm-chip mm-chip--profile">{model.application.profile}</span>
                    {isReadOnlyPreview && <span className="mm-chip mm-chip--caution">READ-ONLY PREVIEW</span>}
                    <span className={`mm-chip ${dirty ? "mm-chip--caution" : "mm-chip--safe"}`}>{model.application.pendingChanges}</span>
                    <span className="mm-chip mm-chip--muted">{model.validation.status}</span>
                </div>
            </header>

            <StatusGrid application={model.application} />

            <div className="mm-application-preview-strip">
                <div><span>APPLIED SETTINGS</span><strong>{model.application.saved}</strong></div>
                <div><span>EDITING PREVIEW</span><strong>{model.application.pendingChanges}</strong></div>
                <div><span>PROJECTED EFFECTS</span><strong>{model.projection.capital === "UNKNOWN" ? "CAPITAL UNKNOWN" : `${model.projection.rows.length} VALUES`}</strong></div>
            </div>

            <details className="mm-application-details" open={dirty || detailsOpen}>
                <summary>DETAILED PROJECTION <span>Configured / Effective / Editing / Consequences</span></summary>
                <div className="mm-application-details__body">
                    <SettingsComparison settings={model.settings} />
                    <ProjectionRows projection={model.projection} />
                    <section className="mm-consequence-panel">
                        <h3>POSSIBLE CONSEQUENCES</h3>
                        <ul>{model.consequences.map((entry, index) => <li key={`${entry.kind}-${index}`}><strong>{entry.kind}</strong><span>{entry.text}</span></li>)}</ul>
                    </section>
                    <p className="mm-provenance-legend">{model.authority.join(" · ")}</p>
                </div>
            </details>

            <div aria-label="Unified configuration actions" className="mm-action-row mm-unified-actions">
                <button disabled={!dirty || !isConnected} onClick={discard} type="button">DISCARD CHANGES</button>
                <button disabled={!isConnected} onClick={() => setDetailsOpen(true)} type="button">PREVIEW CHANGES</button>
                <button disabled={!isConnected} onClick={validate} type="button">VALIDATE</button>
                <button disabled={isReadOnlyPreview || !dirty || !model.validation.valid || !isConnected} onClick={() => void save()} type="button">{isReadOnlyPreview ? "SAVE DISABLED IN PREVIEW" : "SAVE CONFIGURATION"}</button>
            </div>
            {feedback && <p aria-live="polite" className="mm-application-feedback">{feedback}</p>}
        </section>
    );
}
