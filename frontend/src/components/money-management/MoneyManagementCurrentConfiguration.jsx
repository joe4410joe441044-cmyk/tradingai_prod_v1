import {
    MM_FRESHNESS,
} from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function valueCell(value, unit) {
    if (value === null || value === undefined || value === "") {
        return <span className="mm-value--unavailable">UNKNOWN</span>;
    }
    return (
        <>
            {String(value)}
            {unit && <small>{unit}</small>}
        </>
    );
}

export default function MoneyManagementCurrentConfiguration({ model }) {
    return (
        <section
            aria-label="Current Money Management configuration"
            className="mm-current-config"
        >
            <header className="mm-current-config__header">
                <div>
                    <h2>CURRENT MM CONFIGURATION</h2>
                    <p>現在の設定・実効・Runtimeの区別</p>
                </div>
                <div className="mm-current-config__badges">
                    <span className="mm-chip mm-chip--profile">
                        {model.profileLabel}
                    </span>
                    <span className={`mm-chip mm-chip--${model.statusLabel.tone}`}>
                        {model.statusLabel.text}
                    </span>
                    <span className="mm-chip mm-chip--muted">
                        DECISION {model.decisionAuthority}
                    </span>
                    <span className="mm-chip mm-chip--muted">
                        FRESHNESS {model.freshness}
                    </span>
                </div>
            </header>

            <div className="mm-revision-grid">
                {model.revisions.map((revision) => (
                    <article className="mm-revision" key={revision.label}>
                        <h3>{revision.label}</h3>
                        <strong>{revision.value}</strong>
                        <p>{revision.note}</p>
                    </article>
                ))}
            </div>

            <div className="mm-current-config__body">
                <div className="mm-current-config__fields">
                    {model.fields.map((field) => (
                        <article
                            className="mm-current-field"
                            key={field.key}
                        >
                            <h3>{field.label}</h3>
                            <dl>
                                <div>
                                    <dt>Configured</dt>
                                    <dd>{valueCell(field.configured, field.unit)}</dd>
                                </div>
                                <div>
                                    <dt>Effective</dt>
                                    <dd>{valueCell(field.effective, field.unit)}</dd>
                                </div>
                                <div>
                                    <dt>Current</dt>
                                    <dd>{valueCell(field.current, field.unit)}</dd>
                                </div>
                            </dl>
                            <p className="mm-current-field__meta">
                                <span>PROVENANCE {field.provenance}</span>
                                <span>SOURCE {field.source}</span>
                                <span>FRESHNESS {field.freshness}</span>
                            </p>
                            {field.note && (
                                <p className="mm-current-field__note">
                                    {field.note}
                                </p>
                            )}
                        </article>
                    ))}
                </div>

                <aside className="mm-current-config__side">
                    {model.editingPreview?.active && (
                        <section className="mm-current-side-block mm-editing-preview">
                            <h3>EDITING_PREVIEW（未保存）</h3>
                            <ul className="mm-edit-preview-list">
                                {model.editingPreview.fields.map((entry) => (
                                    <li key={entry.key}>
                                        <strong>{entry.label}</strong>
                                        <span>
                                            {String(entry.configured ?? "—")}
                                            {" → "}
                                            {String(entry.preview ?? "—")}
                                        </span>
                                    </li>
                                ))}
                            </ul>
                            <p className="mm-current-field__note">
                                まだSAVED / EFFECTIVEではありません。Save Configurationで確定します。
                            </p>
                        </section>
                    )}
                    <section className="mm-current-side-block">
                        <h3>ACTIVE MM RULES</h3>
                        {model.activeRules.length === 0 ? (
                            <p className="mm-value--unavailable">UNKNOWN</p>
                        ) : (
                            <ul className="mm-rule-chips">
                                {model.activeRules.map((rule) => (
                                    <li className="mm-chip" key={rule}>
                                        {rule}
                                    </li>
                                ))}
                            </ul>
                        )}
                    </section>
                    <section className="mm-current-side-block">
                        <h3>ROOT BLOCKER</h3>
                        <p
                            className={
                                model.rootBlocker === "NONE"
                                    ? "mm-value--unavailable"
                                    : "mm-value--danger"
                            }
                        >
                            {model.rootBlocker}
                        </p>
                        {model.freshness !== MM_FRESHNESS.FRESH && (
                            <p className="mm-current-field__note">
                                CURRENT評価ではありません。LAST_RECORDED情報です。
                            </p>
                        )}
                    </section>
                    <section className="mm-current-side-block">
                        <h3>ENTRY PERMISSION</h3>
                        <MoneyManagementZoneBadge
                            label={model.entryPermission}
                            zone={
                                model.entryPermission === "ALLOW"
                                    ? "SAFE_ZONE"
                                    : model.entryPermission === "BLOCK"
                                        ? "DANGER_ZONE"
                                        : "UNKNOWN"
                            }
                        />
                    </section>
                </aside>
            </div>
            <p className="mm-provenance-legend">
                PROVENANCE: DEFAULT / CONFIGURED / SAVED / EFFECTIVE /
                CURRENT_RUNTIME / PERSISTED_LAST_DECISION / EDITING_PREVIEW。
                別Revision・別Authorityを統合しません。
            </p>
        </section>
    );
}
