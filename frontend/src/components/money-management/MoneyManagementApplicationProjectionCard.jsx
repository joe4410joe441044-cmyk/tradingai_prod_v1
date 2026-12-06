import { useState } from "react";

function StatusGrid({ application }) {
    const rows = [
        ["SELECTED PROFILE（選択プロファイル）", application.profile],
        ["SAVED CONFIGURATION（保存済み設定）", application.saved],
        ["RUNTIME EFFECTIVE（実行時の有効値）", `${application.effectiveProfile} / ${application.effectiveStatus}`],
        ["PENDING CHANGES（保留中の変更）", application.pendingChanges],
        ["LAST SAVED（最終保存）", application.lastSaved],
        ["RUNTIME CONFIRMED（実行時確認）", application.lastRuntimeConfirmation],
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
                <thead><tr><th>MM Setting（設定）</th><th>State（状態）</th><th>Saved（保存済み）</th><th>Effective（有効値）</th><th>Editing（編集中）</th><th>Difference（差分）</th></tr></thead>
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
                <div><h3>PROJECTED MM VALUES（MM予測値）</h3><p>純粋な数学的試算。保存・Runtime変更・注文は行いません。</p></div>
                <span>CAPITAL（資金） {projection.capital} USDT · {projection.capitalSource}</span>
            </header>
            <div className="mm-projection-grid">
                {projection.rows.map((row) => (
                    <article key={row.key}>
                        <h4>{row.label}</h4>
                        <p><span>SAVED（保存済み）</span><strong>{row.saved}{row.unit && row.saved !== "UNKNOWN" ? ` ${row.unit}` : ""}</strong></p>
                        <p><span>EDITING（編集中）</span><strong>{row.editing}{row.unit && !["UNKNOWN", "NOT PROJECTED"].includes(row.editing) ? ` ${row.unit}` : ""}</strong></p>
                        <p><span>DIFFERENCE（差分）</span><strong>{row.difference}{row.unit && !["UNKNOWN", "NOT PROJECTED"].includes(row.difference) ? ` ${row.unit}` : ""}</strong></p>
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
    onOpenAnalysis = null,
    overviewOnly = false,
}) {
    const [detailsOpen, setDetailsOpen] = useState(false);
    const [feedback, setFeedback] = useState(null);
    const dirty = model.preview.active;
    const isConnected = model.application.effectiveProfile !== "NOT_CONNECTED";
    const isReadOnlyPreview = Boolean(moneyManagement.isReadOnlyPreview);

    const discard = () => {
        moneyManagement.resetConfigurationDraft();
        setFeedback("UNSAVED CHANGES DISCARDED（未保存の変更を破棄しました）");
    };
    const validate = () => {
        setFeedback(model.validation.valid
            ? "VALIDATION PASS（検証成功）— draft is locally valid; Runtime effectiveness is unchanged."
            : `VALIDATION BLOCKED（検証不可）— ${model.validation.status}`);
        setDetailsOpen(true);
    };
    const save = async () => {
        setFeedback(null);
        const result = await moneyManagement.saveConfiguration();
        setFeedback(result?.ok
            ? "CONFIGURATION SAVED（設定保存済み）— Runtime effective status remains separately reported."
            : result?.readOnlyPreview
                ? "READ-ONLY PREVIEW（閲覧専用）— no configuration request was sent."
                : "SAVE NOT COMPLETED（保存未完了）— review validation or revision conflict details.");
    };

    return (
        <section aria-label="MM configuration application and effect projection" className="mm-application-projection">
            <header className="mm-application-projection__header">
                <div><h2>MM CONFIGURATION APPLICATION &amp; EFFECT PROJECTION</h2><p>MM設定の適用状況・効果予測</p></div>
                <div className="mm-current-config__badges">
                    <span className="mm-chip mm-chip--profile">{model.application.profile}</span>
                    {isReadOnlyPreview && <span className="mm-chip mm-chip--caution">READ ONLY（閲覧専用）</span>}
                    <span className={`mm-chip ${dirty ? "mm-chip--caution" : "mm-chip--safe"}`}>{model.application.pendingChanges}</span>
                    <span className="mm-chip mm-chip--muted">{model.validation.status}</span>
                </div>
            </header>

            <StatusGrid application={model.application} />

            <div className="mm-application-preview-strip">
                <div><span>APPLIED SETTINGS（適用設定）</span><strong>{model.application.saved}</strong></div>
                <div><span>EDITING PREVIEW（編集中プレビュー）</span><strong>{model.application.pendingChanges}</strong></div>
                <div><span>PROJECTED EFFECTS（予測効果）</span><strong>{model.projection.capital === "UNKNOWN" ? "INSUFFICIENT DATA（データ不足）" : `${model.projection.rows.length} VALUES`}</strong></div>
            </div>

            <details className="mm-application-details" open={dirty || detailsOpen}>
                <summary>DETAILED PROJECTION（詳細な予測） <span>Configured / Effective / Editing / Consequences</span></summary>
                <div className="mm-application-details__body">
                    <SettingsComparison settings={model.settings} />
                    <ProjectionRows projection={model.projection} />
                    <section className="mm-consequence-panel">
                        <h3>POSSIBLE CONSEQUENCES（考えられる影響）</h3>
                        <ul>{model.consequences.map((entry, index) => <li key={`${entry.kind}-${index}`}><strong>{entry.kind}</strong><span>{entry.text}</span></li>)}</ul>
                    </section>
                    <p className="mm-provenance-legend">{model.authority.join(" · ")}</p>
                </div>
            </details>

            <div className="mm-application-navigation">
                <button onClick={() => setDetailsOpen(true)} type="button">VIEW DETAILED PROJECTION（詳細な予測を見る）</button>
                {onOpenAnalysis && <button onClick={onOpenAnalysis} type="button">OPEN ANALYSIS &amp; PROJECTION（分析・予測を開く）</button>}
            </div>

            {!overviewOnly && (
                <div aria-label="Unified configuration actions" className="mm-action-row mm-unified-actions">
                    <button disabled={!dirty || !isConnected} onClick={discard} type="button">DISCARD CHANGES（変更を破棄）</button>
                    <button disabled={!isConnected} onClick={() => setDetailsOpen(true)} type="button">PREVIEW CHANGES（変更をプレビュー）</button>
                    <button disabled={!isConnected} onClick={validate} type="button">VALIDATE（設定を検証）</button>
                    <button disabled={isReadOnlyPreview || !dirty || !model.validation.valid || !isConnected} onClick={() => void save()} type="button">{isReadOnlyPreview ? "SAVE DISABLED IN PREVIEW" : "SAVE CONFIGURATION（設定を保存）"}</button>
                </div>
            )}
            {feedback && <p aria-live="polite" className="mm-application-feedback">{feedback}</p>}
        </section>
    );
}
