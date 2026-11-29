import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function valueCell(value, unit) {
    if (value === null || value === undefined || value === "") {
        return <span className="mm-value--unavailable">UNKNOWN</span>;
    }
    return <>{String(value)}{unit && <small>{unit}</small>}</>;
}

const SUMMARY_LABEL_JA = Object.freeze({
    "Viewing Profile": "選択プロファイル",
    "Saved Profile": "保存プロファイル",
    "MM Status": "MM状態",
    "Applied Status": "適用状態",
    "Configuration Revision": "設定リビジョン",
    "Active Rules": "有効ルール",
    "Inactive Rules": "無効ルール",
    "Warnings": "警告",
});

function Summary({ rows }) {
    return (
        <div className="mm-current-summary-grid" aria-label="Compact current MM summary">
            {rows.map((row) => (
                <article className="mm-current-summary" data-tone={row.tone} key={row.label}>
                    <span>{row.label}{SUMMARY_LABEL_JA[row.label] ? "（" + SUMMARY_LABEL_JA[row.label] + "）" : ""}</span>
                    <strong>{row.value}</strong>
                </article>
            ))}
        </div>
    );
}

function EffectiveValues({ fields }) {
    const uniqueFields = Array.from(
        new Map(fields.map((field) => [field.key, field])).values(),
    );
    return (
        <div className="mm-current-config__fields">
            {uniqueFields.map((field) => (
                <article className="mm-current-field" key={field.key}>
                    <h3>{field.label}</h3>
                    <dl>
                        <div><dt>Configured</dt><dd>{valueCell(field.configured, field.unit)}</dd></div>
                        <div><dt>Effective</dt><dd>{valueCell(field.effective, field.unit)}</dd></div>
                        <div><dt>Current</dt><dd>{valueCell(field.current, field.unit)}</dd></div>
                    </dl>
                    <p className="mm-current-field__meta">
                        <span>PROVENANCE {field.provenance}</span>
                        <span>SOURCE {field.source}</span>
                        <span>FRESHNESS {field.freshness}</span>
                    </p>
                    {field.note && <p className="mm-current-field__note">{field.note}</p>}
                </article>
            ))}
        </div>
    );
}

export default function MoneyManagementCurrentConfiguration({
    model,
    reconciliation,
    onOpenConfiguration,
    onReset,
    onSave,
    overviewOnly = false,
}) {
    const preview = reconciliation.preview;
    const uniquePreviewRows = Array.from(
        new Map(preview.rows.map((row) => [row.key, row])).values(),
    );
    return (
        <section aria-label="Current Money Management configuration" className="mm-current-config">
            <header className="mm-current-config__header">
                <div>
                    <h2>CURRENT MM CONFIGURATION（現在のMM設定）</h2>
                    <p>Compact authority summary / 詳細はアコーディオンで確認</p>
                </div>
                <div className="mm-current-config__badges">
                    <span className="mm-chip mm-chip--profile">{model.profileLabel}</span>
                    <span className={`mm-chip mm-chip--${model.statusLabel.tone}`}>{model.statusLabel.text}</span>
                    <span className="mm-chip mm-chip--muted">DECISION {model.decisionAuthority}</span>
                    <span className="mm-chip mm-chip--muted">FRESHNESS {model.freshness}</span>
                </div>
            </header>

            <Summary rows={reconciliation.summary} />

            <div className="mm-current-detail-stack">
                <details className="mm-current-detail" data-panel="effective-values">
                    <summary>EFFECTIVE MM VALUES（有効なMM値） <span>Configured / Effective / Current</span></summary>
                    <div className="mm-current-detail__body"><EffectiveValues fields={model.fields} /></div>
                </details>

                <details className="mm-current-detail" data-panel="effect-explanation">
                    <summary>MM EFFECT EXPLANATION（MM効果説明） <span>決定論的な設定効果</span></summary>
                    <div className="mm-current-detail__body mm-effect-grid">
                        {reconciliation.effects.map((effect) => (
                            <article className="mm-effect-card" key={effect.id}>
                                <h3>{effect.label}</h3>
                                <dl>
                                    <div><dt>Current Saved</dt><dd>{effect.configured}</dd></div>
                                    <div><dt>Editing Preview</dt><dd>{effect.preview}</dd></div>
                                </dl>
                                <p>{effect.effect}</p>
                                <small>{effect.authority}</small>
                            </article>
                        ))}
                    </div>
                </details>

                <details className="mm-current-detail" data-panel="rule-interaction">
                    <summary>RULE INTERACTION（ルール間の関係） <span>Backend Authority優先</span></summary>
                    <div className="mm-current-detail__body">
                        <dl className="mm-rule-interaction-grid">
                            {reconciliation.ruleInteraction.map((row) => (
                                <div key={row.label}><dt>{row.label}</dt><dd>{row.value}{row.unit && <small>{row.unit}</small>}</dd></div>
                            ))}
                        </dl>
                        <p className="mm-current-field__note">最も厳しい制約の最終判定はBackend Runtime Authorityを優先します。</p>
                    </div>
                </details>

                <details className="mm-current-detail" data-panel="preview-changes" open={preview.active}>
                    <summary>PREVIEW CHANGES（変更プレビュー） <span>{preview.active ? "UNSAVED CHANGES" : preview.status}</span></summary>
                    <div className="mm-current-detail__body">
                        {uniquePreviewRows.length ? (
                            <div className="mm-preview-comparison">
                                {uniquePreviewRows.map((row) => (
                                    <article key={row.key}>
                                        <h3>{row.label}</h3>
                                        <p><span>CURRENT EFFECTIVE</span><strong>{String(row.current ?? "UNKNOWN")}</strong></p>
                                        <p><span>EDITING PREVIEW</span><strong>{String(row.preview ?? "UNKNOWN")}</strong></p>
                                        <small>{row.authority}</small>
                                    </article>
                                ))}
                            </div>
                        ) : <p className="mm-value--unavailable">NO UNSAVED CHANGES</p>}
                        {overviewOnly ? (
                            <div className="mm-action-row mm-preview-actions">
                                <button onClick={onOpenConfiguration} type="button">OPEN CONFIGURATION（設定を開く）</button>
                            </div>
                        ) : (
                            <div className="mm-action-row mm-preview-actions">
                                <button onClick={onOpenConfiguration} type="button">PREVIEW CHANGES（変更をプレビュー）</button>
                                <button disabled={!preview.active} onClick={onReset} type="button">RESET（保存値へ戻す）</button>
                                <button disabled={!preview.active} onClick={onReset} type="button">DISCARD CHANGES（変更を破棄）</button>
                                <button disabled={!preview.active || Boolean(preview.saveDisabledReason)} onClick={() => void onSave?.()} type="button">SAVE CONFIGURATION（設定を保存）</button>
                            </div>
                        )}
                        {preview.saveDisabledReason && preview.active && <p className="mm-disabled-reason">{preview.saveDisabledReason}</p>}
                    </div>
                </details>

                <details className="mm-current-detail" data-panel="provenance">
                    <summary>CONFIGURATION PROVENANCE（設定値の出所） <span>Revision / Source</span></summary>
                    <div className="mm-current-detail__body">
                        <div className="mm-revision-grid">
                            {model.revisions.map((revision) => (
                                <article className="mm-revision" key={revision.label}>
                                    <h3>{revision.label}</h3><strong>{revision.value}</strong><p>{revision.note}</p>
                                </article>
                            ))}
                        </div>
                        <p className="mm-provenance-legend">PROVENANCE: DEFAULT / CONFIGURED / SAVED / EFFECTIVE / CURRENT_RUNTIME / PERSISTED_LAST_DECISION / EDITING_PREVIEW。別Revision・別Authorityを統合しません。</p>
                    </div>
                </details>

                <details className="mm-current-detail" data-panel="runtime-details">
                    <summary>RUNTIME DETAILS（実行時詳細） <span>Block / Warning / Permission</span></summary>
                    <div className="mm-current-detail__body mm-runtime-detail-grid">
                        <section className="mm-current-side-block"><h3>ROOT BLOCKER</h3><p className={model.rootBlocker === "NONE" ? "mm-value--unavailable" : "mm-value--danger"}>{model.rootBlocker}</p></section>
                        <section className="mm-current-side-block"><h3>ENTRY PERMISSION</h3><MoneyManagementZoneBadge label={model.entryPermission} zone={model.entryPermission === "ALLOW" ? "SAFE_ZONE" : model.entryPermission === "BLOCK" ? "DANGER_ZONE" : "UNKNOWN"} /></section>
                        <section className="mm-current-side-block"><h3>ACTIVE RULES</h3><p>{reconciliation.activeRules.join(" · ") || "UNKNOWN"}</p></section>
                        <section className="mm-current-side-block"><h3>INACTIVE RULES</h3><p>{reconciliation.inactiveRules.join(" · ") || "NONE"}</p></section>
                        <section className="mm-current-side-block"><h3>WARNINGS</h3><p>{reconciliation.warnings.join(" · ") || "NONE REPORTED"}</p></section>
                        <section className="mm-current-side-block"><h3>BLOCK DIAGNOSTICS</h3><p>{reconciliation.blockers.join(" · ") || "NONE REPORTED"}</p></section>
                    </div>
                </details>
            </div>
            <p className="mm-provenance-legend">{reconciliation.note}</p>
        </section>
    );
}
