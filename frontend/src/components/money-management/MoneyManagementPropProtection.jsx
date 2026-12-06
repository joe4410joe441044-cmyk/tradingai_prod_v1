import {
    formatProtectionPoints,
    PROP_PROTECTION_POLICY,
    PROTECTION_FIELDS,
    PROTECTION_ROWS,
} from "../../features/money-management/view/propProtectionModel.js";

const labels = {
    stop: "Protection STOP",
    warning: "Warning Threshold",
    buffer: "Safety Buffer",
};
const formatRate = (points, field = "stop") => points == null
    ? "UNKNOWN"
    : `${formatProtectionPoints(points)}${field === "buffer" ? " pp" : "%"}`;

function ProtectionField({ field, row, disabled, onChange }) {
    const setting = row.settings[field];
    const name = labels[field];
    const unit = field === "buffer" ? "pp" : "%";
    const auto = row.autoWithSettings?.[field];
    const selected = row.selected[field];
    const validSelected = selected > 0 && selected < row.limit;
    const slider = validSelected ? selected : auto;
    const inputDisabled = disabled || setting.mode !== "CUSTOM";
    return (
        <fieldset className="mm-prop-protection-field">
            <legend>{name} ({unit})</legend>
            <div className="mm-action-row" role="group" aria-label={`${name} mode`}>
                {["AUTO", "CUSTOM"].map((mode) => (
                    <button aria-pressed={setting.mode === mode} disabled={disabled} key={mode} type="button"
                        onClick={() => onChange({ [field]: {
                            mode,
                            custom: setting.custom || (auto == null ? "" : formatProtectionPoints(auto)),
                        } })}>
                        {mode}
                    </button>
                ))}
            </div>
            <p>編集中の値 · {formatRate(selected, field)}</p>
            <input aria-label={name} aria-invalid={Boolean(row.errors[field])} disabled={inputDisabled}
                inputMode="decimal" type="text" value={setting.mode === "CUSTOM" ? setting.custom : auto == null ? "" : formatProtectionPoints(auto)}
                onChange={(event) => onChange({ [field]: { mode: "CUSTOM", custom: event.target.value } })} />
            <input aria-label={`${name} slider`} disabled={inputDisabled} type="range" min="0.01"
                max={Math.max(1, (row.limit ?? 2) - 1) / 100} step="0.01" value={(slider ?? 1) / 100}
                onChange={(event) => onChange({ [field]: { mode: "CUSTOM", custom: Number(event.target.value).toFixed(2) } })} />
            {row.errors[field] && <p role="alert" className="mm-prop-field__error">{row.errors[field]}</p>}
        </fieldset>
    );
}

function ProtectionRow({ id, row, controller, readOnly }) {
    const [title] = PROTECTION_ROWS[id];
    const disabled = readOnly || !row.usable || controller.saving || Boolean(controller.pending);
    const edit = (changes) => controller.edit(id, changes);
    const resetToAuto = () => edit(Object.fromEntries(PROTECTION_FIELDS.map((field) => [field, { mode: "AUTO", custom: "" }])));
    return (
        <section className="mm-prop-tab-status" aria-label={title} data-protection-rule={id}>
            <h3>{title}</h3>
            <dl className="mm-prop-catalog__grid">
                <div><dt>HYROTRADER CONTRACT LIMIT</dt><dd>{formatRate(row.limit)} · {row.status}</dd></div>
                <div><dt>TRADINGAI AUTO RECOMMENDED STOP</dt><dd>{formatRate(row.auto.stop)}</dd></div>
                <div><dt>YOUR PROTECTION STOP · {row.settings.stop.mode}</dt><dd>{formatRate(row.selected.stop)}</dd></div>
                <div><dt>CONTRACT-TO-STOP BUFFER</dt><dd>{formatRate(row.remaining, "buffer")}</dd></div>
                <div><dt>WARNING THRESHOLD · {row.settings.warningEnabled ? "ON" : "OFF"}</dt><dd>{formatRate(row.selected.warning)}</dd></div>
                <div><dt>SAFETY BUFFER · {row.settings.buffer.mode}</dt><dd>{formatRate(row.selected.buffer, "buffer")}</dd></div>
            </dl>
            {!row.usable && <p>保護値の計算を保留しています。</p>}
            {row.narrowBuffer && <p role="status">
                契約上限 {formatRate(row.limit)}、選択したSTOP {formatRate(row.selected.stop)}、余裕 {formatRate(row.remaining, "buffer")}。
                余裕がTradingAIの初期基準 {formatRate(row.auto.buffer, "buffer")} を下回っています。
            </p>}
            {readOnly ? <p>OPTIONAL PROTECTION · {row.settings.enabled ? "ON" : "OFF"}</p> : (
                <>
                    <div className="mm-action-row">
                        <label><input checked={row.settings.enabled} disabled={disabled} type="checkbox"
                            onChange={(event) => edit({ enabled: event.target.checked })} /> OPTIONAL PROTECTION · {row.settings.enabled ? "ON" : "OFF"}</label>
                        <label><input checked={row.settings.warningEnabled} disabled={disabled} type="checkbox"
                            onChange={(event) => edit({ warningEnabled: event.target.checked })} /> WARNING · {row.settings.warningEnabled ? "ON" : "OFF"}</label>
                        <button type="button" disabled={disabled} onClick={resetToAuto}>RESET TO AUTO</button>
                    </div>
                    <div className="mm-prop-catalog__grid">
                        {PROTECTION_FIELDS.map((field) => <ProtectionField key={field} field={field} row={row} disabled={disabled} onChange={edit} />)}
                    </div>
                </>
            )}
        </section>
    );
}

export function PendingSelection({ controller }) {
    if (!controller.pending) return null;
    return (
        <div className="mm-operation-notice" role="group" aria-label="Unsaved protection changes">
            <strong>未保存の保護設定があります</strong>
            <div className="mm-action-row">
                <button type="button" disabled={controller.saving || !controller.protection.valid}
                    onClick={() => controller.save(controller.pending)}>SAVE AND SWITCH</button>
                <button type="button" disabled={controller.saving} onClick={controller.discardAndSelect}>DISCARD AND SWITCH</button>
                <button type="button" disabled={controller.saving} onClick={controller.cancelSelect}>CANCEL SWITCH</button>
            </div>
        </div>
    );
}

export default function MoneyManagementPropProtection({ controller, readOnly = false }) {
    const { protection, contract, saved, dirty, rulesChanged, pending, saving, message } = controller;
    return (
        <section className="mm-prop-tab-status mm-prop-protection" aria-label={readOnly ? "Local protection preview" : "TradingAI protection setup"}>
            <h2>{readOnly ? "LOCAL CONFIGURATION PREVIEW" : "TRADINGAI PROTECTION"}</h2>
            <p>適用状態 · NOT RUNTIME APPLIED ／ 個別契約 · {contract.contractStatus}</p>
            <p>任意保護をOFFにすると、この設定による早期保護がなくなるため、契約違反リスクが高まる可能性があります。契約上限と必須の取引安全制御は引き続き別の権限で管理されます。</p>
            <details className="mm-prop-detail-disclosure">
                <summary>推奨値の計算方法</summary>
                <p>TradingAI参考ポリシー {PROP_PROTECTION_POLICY.version}。初期余裕は契約率の10%を0.01ポイント単位で切り上げ、STOPは契約率から余裕を引きます。自動警告はSTOPの10%を同じ精度で切り上げて引きます。公式値と同じ計算基準で比較するためのローカル候補です。</p>
                <p>任意保護と警告の初期状態はOFFです。1取引上限のカードは公開ルール上の該当項目を表示し、既存のPersonal MMの1取引リスク予算は手動プレビュー設定にあります。</p>
            </details>
            {protection.blocked && <p role="status">{protection.blocked}</p>}
            {rulesChanged && <p role="alert">RULES CHANGED · RECALCULATION REQUIRED · CUSTOM SETTINGS NEED REVIEW</p>}
            <div className="mm-prop-protection__rows">
                {Object.entries(protection.rows).map(([id, row]) => <ProtectionRow key={id} id={id} row={row} controller={controller} readOnly={readOnly} />)}
            </div>
            <p role="status">
                {dirty ? "DRAFT CONFIGURATION · UNSAVED CHANGES" : "DRAFT CONFIGURATION"}
                {" · "}{saved ? `SAVED LOCALLY · REV ${saved.revision} · ${saved.savedAt}` : "NO SAVED CONFIGURATION"}
                {" · NOT BACKEND SAVED"}
            </p>
            {saved && <details className="mm-prop-detail-disclosure">
                <summary>保存済みの契約版とポリシー</summary>
                <p>保存版 {saved.selection.versionId} · 現在版 {contract.version?.id ?? "UNKNOWN"} · 保存時ポリシー {saved.policyVersion}</p>
                <ul>
                    {Object.entries(protection.rows).map(([id]) => {
                        const settings = saved.draft[id];
                        return <li key={id}>
                            {PROTECTION_ROWS[id][0]} · {settings.enabled ? "ON" : "OFF"} · {PROTECTION_FIELDS.map((field) =>
                                `${labels[field]} ${settings[field].mode === "AUTO" ? "AUTO" : settings[field].custom}`
                            ).join(" / ")}
                        </li>;
                    })}
                </ul>
            </details>}
            {!readOnly && <div className="mm-action-row">
                <button type="button" disabled={saving || Boolean(pending) || !protection.valid}
                    onClick={() => controller.save()}>SAVE PROTECTION LOCALLY</button>
                <button type="button" disabled={saving || Boolean(pending) || !protection.scope}
                    onClick={controller.reset}>RESET TO SAVED</button>
                <button type="button" disabled={saving || Boolean(pending) || !dirty}
                    onClick={controller.discard}>DISCARD UNSAVED CHANGES</button>
            </div>}
            {message && message !== "SAVED LOCALLY" && <p role="alert">{message}</p>}
        </section>
    );
}
