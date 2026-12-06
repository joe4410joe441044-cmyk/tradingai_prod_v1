import {
    formatProtectionPoints,
    formatProtectionRate as formatRate,
    PROP_PROTECTION_POLICY,
    PROTECTION_FIELDS,
    PROTECTION_ROWS,
} from "../../features/money-management/view/propProtectionModel.js";
import MoneyManagementPropProtectionGuide, { PropProtectionValidation } from "./MoneyManagementPropProtectionGuide.jsx";

const labels = {
    stop: "Protection STOP",
    warning: "Warning Threshold",
    buffer: "Safety Buffer",
};
function ProtectionField({ field, row, disabled, onChange }) {
    const setting = row.settings[field];
    const name = labels[field];
    const unit = field === "buffer" ? "pp" : "%";
    const auto = row.autoWithSettings?.[field];
    const selected = row.selected[field];
    const minimum = field === "warning" ? 0 : 1;
    const validSelected = selected != null && selected >= minimum && selected < row.limit;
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
            <input aria-label={`${name} slider`} disabled={inputDisabled || !row.usable} type="range" min={minimum / 100}
                max={Math.max(1, (row.limit ?? 2) - 1) / 100} step="0.01" value={(slider ?? minimum) / 100}
                onChange={(event) => onChange({ [field]: { mode: "CUSTOM", custom: Number(event.target.value).toFixed(2) } })} />
            {row.errors[field] && <p role="alert" className="mm-prop-field__error">{row.errors[field]}</p>}
        </fieldset>
    );
}

function ProtectionRow({ id, row, controller, readOnly }) {
    const [title] = PROTECTION_ROWS[id];
    const disabled = readOnly || controller.saving || Boolean(controller.pending);
    const edit = (changes) => controller.edit(id, changes);
    const resetToAuto = () => edit(Object.fromEntries(PROTECTION_FIELDS.map((field) => [field, { mode: "AUTO", custom: "" }])));
    return (
        <section className="mm-prop-tab-status" aria-label={title} data-protection-rule={id}>
            <h3>{title} · {row.validation}</h3>
            <div className={readOnly ? undefined : "mm-prop-protection-columns"}>
                <div className="mm-prop-protection-controls">
                    <dl className="mm-prop-catalog__grid">
                        <div><dt>HYROTRADER CONTRACT LIMIT</dt><dd>{formatRate(row.limit)} · {row.status}</dd></div>
                        <div><dt>TRADINGAI AUTO RECOMMENDED STOP</dt><dd>{formatRate(row.auto.stop)}</dd></div>
                        <div><dt>YOUR PROTECTION STOP · {row.settings.stop.mode}</dt><dd>{formatRate(row.selected.stop)}</dd></div>
                        <div><dt>CONTRACT-TO-STOP BUFFER</dt><dd>{formatRate(row.remaining, "buffer")}</dd></div>
                        <div><dt>WARNING THRESHOLD · {row.settings.warningEnabled ? "ON" : "OFF"}</dt><dd>{formatRate(row.selected.warning)}</dd></div>
                        <div><dt>SAFETY BUFFER · {row.settings.buffer.mode}</dt><dd>{formatRate(row.selected.buffer, "buffer")}</dd></div>
                    </dl>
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
                </div>
                {!readOnly && <MoneyManagementPropProtectionGuide id={id} row={row} contract={controller.contract} />}
            </div>
        </section>
    );
}

export function PendingSelection({ controller }) {
    if (!controller.pending) return null;
    const { protection } = controller;
    return (
        <div className="mm-operation-notice" role="group" aria-label="Unsaved protection changes">
            <strong>未保存の保護設定があります</strong>
            <div className="mm-action-row">
                <button type="button" disabled={controller.saving || (!protection.valid && !protection.draftOnly)}
                    onClick={() => controller.save(controller.pending)}>{protection.draftOnly ? "SAVE DRAFT AND SWITCH" : "SAVE AND SWITCH"}</button>
                <button type="button" disabled={controller.saving} onClick={controller.discardAndSelect}>DISCARD AND SWITCH</button>
                <button type="button" disabled={controller.saving} onClick={controller.cancelSelect}>CANCEL SWITCH</button>
            </div>
        </div>
    );
}

export default function MoneyManagementPropProtection({ controller, readOnly = false }) {
    const { protection, contract, saved, savedDraft, dirty, rulesChanged, pending, saving, message } = controller;
    return (
        <section className="mm-prop-tab-status mm-prop-protection" aria-label={readOnly ? "Local protection preview" : "TradingAI protection setup"}>
            <h2>{readOnly ? "LOCAL CONFIGURATION PREVIEW" : "TRADINGAI PROTECTION"}</h2>
            <p>適用状態 · NOT RUNTIME APPLIED ／ 個別契約 · {contract.contractStatus}</p>
            <details className="mm-prop-detail-disclosure">
                <summary>推奨値の計算方法</summary>
                <p>TradingAI参考ポリシー {PROP_PROTECTION_POLICY.version}。初期余裕は契約率の10%を0.01ポイント単位で切り上げ、STOPは契約率から余裕を引きます。自動警告はSTOPの10%を同じ精度で切り上げて引きます。公式値と同じ計算基準で比較するためのローカル候補です。</p>
                <p>任意保護と警告の初期状態はOFFです。1取引上限のカードは公開ルール上の該当項目を表示し、既存のPersonal MMの1取引リスク予算は手動プレビュー設定にあります。</p>
            </details>
            {readOnly && <PropProtectionValidation controller={controller} />}
            <div className="mm-prop-protection__rows">
                {Object.entries(protection.rows).map(([id, row]) => <ProtectionRow key={id} id={id} row={row} controller={controller} readOnly={readOnly} />)}
            </div>
            <p role="status">
                DRAFT CONFIGURATION
                {" · "}{saved ? `SAVED LOCALLY · REV ${saved.revision} · ${rulesChanged ? "REVIEW REQUIRED" : "VALIDATED"}` : "NO SAVED CONFIGURATION"}
                {savedDraft && ` · DRAFT SAVED LOCALLY · REV ${savedDraft.revision}`}
                {" · NOT BACKEND SAVED"}
            </p>
            {saved && <details className="mm-prop-detail-disclosure">
                <summary>保存済みの契約版とポリシー</summary>
                <p>保存版 {saved.selection.versionId} · 現在版 {contract.version?.id ?? "UNKNOWN"} · 保存時ポリシー {saved.policyVersion} · 保存日時 {saved.savedAt}</p>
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
                <button type="button" disabled={saving || Boolean(pending) || (!protection.valid && !protection.draftOnly)}
                    onClick={() => controller.save()}>{protection.draftOnly ? "SAVE PROTECTION AS DRAFT" : "SAVE PROTECTION LOCALLY"}</button>
                <button type="button" disabled={saving || Boolean(pending) || (!protection.scope && !savedDraft)}
                    onClick={controller.reset}>RESET TO SAVED</button>
                <button type="button" disabled={saving || Boolean(pending) || !dirty}
                    onClick={controller.discard}>DISCARD UNSAVED CHANGES</button>
            </div>}
            {message && message !== "SAVED LOCALLY" && <p role="alert">{message}</p>}
        </section>
    );
}
