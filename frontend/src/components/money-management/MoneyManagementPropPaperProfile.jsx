import { useEffect, useMemo, useState } from "react";

import { usePropPaperProfile } from "../../features/money-management/hooks/usePropPaperProfile.js";
import {
    createPaperProfileForm,
    describePaperProfile,
    PAPER_PROFILE_LIMIT_ROWS,
    PAPER_PROFILE_PHASES,
    PAPER_PROFILE_STOP_RESTART,
    paperProfileActions,
    paperProfileFieldErrors,
    paperProfileMethodChoices,
    paperProfileStatusRows,
} from "../../features/money-management/view/moneyManagementPropPaperProfileModel.js";

const TIMEZONE_SUGGESTIONS = ["UTC", "Asia/Tokyo", "Asia/Singapore", "Europe/London", "America/New_York"];
const EMPTY = Object.freeze({});

function Field({ children, error = null, hint = null, label, labelJa }) {
    return (
        <label className="mm-configuration-field" data-paper-profile-field={label}>
            <span>{label}<small>{labelJa}</small></span>
            {children}
            {hint && <small className="mm-current-field__note">{hint}</small>}
            {error && <small className="mm-prop-field__error" role="alert">{error}</small>}
        </label>
    );
}

function StatusValue({ row }) {
    return (
        <div className="mm-prop-status-summary__row" data-state={row.state ?? undefined}>
            <span>{row.label}<small>{row.labelJa}</small></span>
            <strong>{row.value}</strong>
        </div>
    );
}

function LimitRow({ row, form, methods, disabled, onChange, error }) {
    return (
        <fieldset className="mm-prop-protection-field" data-paper-limit={row.id}>
            <legend>{row.label} <small>{row.labelJa}</small></legend>
            <label className="mm-action-row">
                <input
                    checked={form[row.enabledKey] === true}
                    disabled={disabled}
                    onChange={(event) => onChange(row.enabledKey, event.target.checked)}
                    type="checkbox"
                />
                {row.enabledKey ? `ENABLED · ${form[row.enabledKey] ? "ON" : "OFF"}` : "ENABLED"}
            </label>
            <Field
                error={error}
                hint={form[row.enabledKey] ? `値は % で指定します（0は無効）` : "OFF の項目は保護判定に使用しません"}
                label={`${row.label} (${row.unit})`}
                labelJa={row.labelJa}
            >
                <input
                    disabled={disabled || form[row.enabledKey] !== true}
                    inputMode="decimal"
                    onChange={(event) => onChange(row.valueKey, event.target.value)}
                    placeholder="NOT SET"
                    type="text"
                    value={form[row.valueKey]}
                />
            </Field>
            {row.methodKey && (
                <Field label="CALCULATION METHOD" labelJa="計算方式">
                    <select
                        disabled={disabled}
                        onChange={(event) => onChange(row.methodKey, event.target.value)}
                        value={form[row.methodKey]}
                    >
                        {methods.map((method) => (
                            <option
                                disabled={method.supported !== true}
                                key={method.id}
                                value={method.id}
                            >
                                {method.supported === true
                                    ? `${method.label} · ${method.id}`
                                    : `${method.id} · UNSUPPORTED`}
                            </option>
                        ))}
                    </select>
                </Field>
            )}
        </fieldset>
    );
}

export default function MoneyManagementPropPaperProfile() {
    const profile = usePropPaperProfile();
    const { status, capabilities, loading, busy, error, feedback } = profile;
    const view = useMemo(() => describePaperProfile(status), [status]);
    const defaults = useMemo(() => createPaperProfileForm(status), [status]);
    const [form, setForm] = useState(defaults);
    const [fieldErrors, setFieldErrors] = useState(EMPTY);

    const syncKey = `${status?.profileConfigured ? "SAVED" : "UNSAVED"}:${status?.profileRevision ?? 0}:${status?.profileStatus ?? ""}`;
    useEffect(() => {
        setForm(createPaperProfileForm(status));
        setFieldErrors(EMPTY);
        // The server revision is the only authority that resets the editor.
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [syncKey]);

    useEffect(() => {
        const fields = paperProfileFieldErrors(error);
        if (Object.keys(fields).length > 0) setFieldErrors(fields);
    }, [error]);

    const dirty = useMemo(
        () => JSON.stringify(form) !== JSON.stringify(defaults),
        [form, defaults],
    );
    const blockers = Array.isArray(status?.validation?.blockers) ? status.validation.blockers : [];
    const revision = status?.profileRevision ?? 0;
    const actions = paperProfileActions(status);
    const dailyMethods = paperProfileMethodChoices(capabilities, "daily");
    const maximumMethods = paperProfileMethodChoices(capabilities, "maximum");
    const isCapabilityMissing = dailyMethods.length === 0 || maximumMethods.length === 0;
    const disabled = busy || loading;

    const change = (key, value) => {
        setForm((current) => ({ ...current, [key]: value }));
        setFieldErrors((current) => {
            const next = { ...current };
            delete next[key];
            return next;
        });
    };

    const run = (action) => async () => {
        const result = await action(form);
        if (result) setFieldErrors(EMPTY);
    };

    return (
        <section
            aria-label="INTERNAL PROP PAPER PROFILE"
            className="mm-prop-tab-status mm-prop-paper-profile"
            data-paper-profile-status={view.profileStatus}
            data-paper-profile-binding={view.binding}
        >
            <h2>INTERNAL PROP PAPER PROFILE</h2>
            <p>
                内部PAPERシミュレーション専用のPROP設定です。外部PROP契約の検証状態とは独立しており、
                外部契約が未確認でも保存できます。この画面の保存だけではRuntimeへ適用されません。
            </p>

            <div className="mm-prop-status-summary" role="status" aria-label="INTERNAL PROP PAPER runtime status">
                {paperProfileStatusRows(status).map((row) => <StatusValue key={row.label} row={row} />)}
            </div>

            <details className="mm-prop-detail-disclosure" data-paper-profile-detail>
                <summary>RUNTIME DETAIL（適用状態の詳細）</summary>
                <div className="mm-prop-status-summary">
                    <StatusValue row={{ label: "SIMULATION CAPITAL", labelJa: "シミュレーション基準資金", value: view.simulationCapital ?? "NOT SET" }} />
                    <StatusValue row={{ label: "PAPER ACCOUNT CAPITAL", labelJa: "内部PAPER口座の基準資金", value: view.paperAvailable ? (view.paperCapital ?? "UNKNOWN") : "PAPER ENGINE UNAVAILABLE" }} />
                    <StatusValue row={{ label: "PROFILE↔RUNTIME MATCH", labelJa: "設定とRuntimeの一致", value: view.profileRuntimeMatch ? "MATCH" : "NOT MATCHED", state: view.profileRuntimeMatch ? "MATCH" : "MISMATCH" }} />
                    <StatusValue row={{ label: "DAILY LOSS PROTECTION", labelJa: "日次損失保護", value: view.daily, state: view.daily }} />
                    <StatusValue row={{ label: "MAXIMUM LOSS PROTECTION", labelJa: "最大損失保護", value: view.maximum, state: view.maximum }} />
                    <StatusValue row={{ label: "MAX LOSS PER TRADE", labelJa: "1取引あたり最大損失", value: view.perTrade, state: view.perTrade }} />
                    <StatusValue row={{ label: "DAILY LOSS", labelJa: "日次損失率", value: view.dailyLossPercent ?? "UNKNOWN" }} />
                    <StatusValue row={{ label: "MAXIMUM LOSS", labelJa: "最大損失率", value: view.maximumLossPercent ?? "UNKNOWN" }} />
                    <StatusValue row={{ label: "STOP RULES", labelJa: "発動中の停止ルール", value: view.stopRules.length > 0 ? view.stopRules.join(" / ") : "NONE" }} />
                    <StatusValue row={{ label: "RELEASE CONDITION", labelJa: "解除条件", value: view.releaseCondition ?? "NONE" }} />
                    <StatusValue row={{ label: "RESTART ELIGIBILITY", labelJa: "再開可否", value: view.restartEligibility }} />
                    <StatusValue row={{ label: "DATA FRESHNESS", labelJa: "データ鮮度", value: view.dataFreshness }} />
                </div>
                <p className="mm-current-field__meta">
                    SAVED ≠ RUNTIME APPLIED · CONFIRMED ≠ ACTIVE · ACTIVE は Runtime BINDING と一致した場合のみ表示します。
                </p>
            </details>

            {loading && <p role="status">LOADING SAVED PROFILE…</p>}
            {!loading && status && (
                <p className="mm-current-field__meta" data-paper-profile-revision>
                    PROFILE REVISION {revision} · VALIDATED {status?.validatedRevision ?? "NONE"}
                    {" · "}CONFIRMED {status?.confirmedRevision ?? "NONE"}
                    {" · "}ACTIVATED {status?.activatedRevision ?? "NONE"}
                    {dirty ? " · UNSAVED CHANGES" : " · NO UNSAVED CHANGES"}
                </p>
            )}

            <div className="mm-prop-controls">
                <Field label="PROFILE NAME" labelJa="プロフィール名">
                    <input disabled={disabled} onChange={(event) => change("profileName", event.target.value)} type="text" value={form.profileName} />
                </Field>
                <Field hint="任意。外部契約の認証情報としては使用しません。" label="PROVIDER REFERENCE" labelJa="プロバイダー参照">
                    <input disabled={disabled} onChange={(event) => change("providerReference", event.target.value)} placeholder="OPTIONAL" type="text" value={form.providerReference} />
                </Field>
                <Field hint="任意。シミュレーション上の参照情報です。" label="CHALLENGE REFERENCE" labelJa="チャレンジ参照">
                    <input disabled={disabled} onChange={(event) => change("challengeReference", event.target.value)} placeholder="OPTIONAL" type="text" value={form.challengeReference} />
                </Field>
                <Field label="PHASE" labelJa="フェーズ">
                    <input
                        aria-label="Phase"
                        disabled={disabled}
                        list="mm-paper-profile-phases"
                        onChange={(event) => change("phase", event.target.value)}
                        type="text"
                        value={form.phase}
                    />
                    <datalist id="mm-paper-profile-phases">
                        {PAPER_PROFILE_PHASES.map((phase) => <option key={phase} value={phase} />)}
                    </datalist>
                </Field>
                <Field
                    error={fieldErrors.simulationCapital ?? null}
                    hint={view.paperAvailable
                        ? `内部PAPER口座の基準資金: ${view.paperCapital ?? "UNKNOWN"}（一致必須）`
                        : "内部PAPERエンジンが未起動のため、この値はまだ照合できません。"}
                    label="SIMULATION CAPITAL (USDT)"
                    labelJa="シミュレーション基準資金"
                >
                    <input
                        disabled={disabled}
                        inputMode="decimal"
                        onChange={(event) => change("simulationCapital", event.target.value)}
                        placeholder="NOT SET"
                        type="text"
                        value={form.simulationCapital}
                    />
                </Field>
                <Field error={fieldErrors.dailyResetTime ?? null} hint="HH:MM" label="DAILY RESET TIME" labelJa="日次リセット時刻">
                    <input disabled={disabled} onChange={(event) => change("dailyResetTime", event.target.value)} placeholder="00:00" type="text" value={form.dailyResetTime} />
                </Field>
                <Field error={fieldErrors.timezone ?? null} hint="IANA timezone" label="TIMEZONE" labelJa="タイムゾーン">
                    <input
                        aria-label="Timezone"
                        disabled={disabled}
                        list="mm-paper-profile-timezones"
                        onChange={(event) => change("timezone", event.target.value)}
                        type="text"
                        value={form.timezone}
                    />
                    <datalist id="mm-paper-profile-timezones">
                        {TIMEZONE_SUGGESTIONS.map((zone) => <option key={zone} value={zone} />)}
                    </datalist>
                </Field>
                <div className="mm-configuration-field" data-paper-profile-field="PROTECTION ENABLED">
                    <span>PROTECTION ENABLED<small>保護の有効/無効</small></span>
                    <label className="mm-action-row">
                        <input
                            checked={form.protectionEnabled === true}
                            disabled={disabled}
                            onChange={(event) => change("protectionEnabled", event.target.checked)}
                            type="checkbox"
                        />
                        {form.protectionEnabled ? "ON" : "OFF · 全ルールを判定しません"}
                    </label>
                </div>
                <Field label="STOP / RESTART CONDITIONS" labelJa="停止・再開条件">
                    <select
                        disabled={disabled}
                        onChange={(event) => change("stopRestartConditions", event.target.value)}
                        value={form.stopRestartConditions}
                    >
                        {PAPER_PROFILE_STOP_RESTART.map((option) => (
                            <option key={option.id} value={option.id}>{option.label}</option>
                        ))}
                    </select>
                </Field>
            </div>

            {isCapabilityMissing ? (
                <p className="mm-current-field__note" data-state="error" role="alert">
                    CALCULATION CATALOG UNAVAILABLE（計算方式カタログを読み込めません）。保存・確定は行えません。
                </p>
            ) : (
                <div className="mm-prop-protection__rows">
                    {PAPER_PROFILE_LIMIT_ROWS.map((row) => (
                        <LimitRow
                            key={row.id}
                            disabled={disabled}
                            error={fieldErrors[row.valueKey] ?? null}
                            form={form}
                            methods={row.methodKey === "dailyLossMethod" ? dailyMethods : maximumMethods}
                            onChange={change}
                            row={row}
                        />
                    ))}
                </div>
            )}

            {blockers.length > 0 && (
                <div className="mm-operation-notice" role="status" data-paper-profile-blockers>
                    <strong>ACTIVATION BLOCKERS（有効化の前提条件）</strong>
                    <ul>{blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}</ul>
                </div>
            )}
            {!view.paperAvailable && (
                <p className="mm-current-field__note" data-state="error" role="alert">
                    PAPER ENGINE UNAVAILABLE（内部PAPERエンジン未起動）。設定の保存はできますが、ACTIVATE PROP PAPER は行えません。
                </p>
            )}

            <div className="mm-action-row" aria-label="INTERNAL PROP PAPER profile actions">
                <button disabled={disabled || isCapabilityMissing} onClick={run(profile.saveDraft)} type="button">
                    {busy ? "WORKING…" : "SAVE DRAFT"}
                </button>
                <button disabled={disabled || !actions.canValidate || dirty} onClick={run(profile.validate)} type="button">
                    VALIDATE PROFILE
                </button>
                <button disabled={disabled || !actions.canConfirm || dirty} onClick={run(profile.confirm)} type="button">
                    CONFIRM PROFILE
                </button>
                <button
                    disabled={disabled || !actions.canActivate || dirty}
                    onClick={run(profile.activate)}
                    type="button"
                >
                    ACTIVATE PROP PAPER
                </button>
                <button
                    disabled={disabled || !actions.canDeactivate}
                    onClick={run(profile.deactivate)}
                    type="button"
                >
                    DEACTIVATE PROP PAPER
                </button>
                <button
                    disabled={disabled || !actions.canRestart}
                    onClick={run(profile.restart)}
                    type="button"
                >
                    RESTART AFTER STOP
                </button>
            </div>

            <p className="mm-current-field__meta">
                OPERATOR SESSION + CSRF REQUIRED · この操作はPAPERエンジンのみに作用します · 実注文は行いません。
                {view.binding === "BOUND" && " 有効化中に新しいDRAFTを保存する場合は、先にDEACTIVATEしてください。"}
            </p>
            {error && (
                <p className="mm-current-field__note" data-state="error" role="alert">
                    {error.code}: {error.message}
                </p>
            )}
            {feedback && <p aria-live="polite">{feedback}</p>}
        </section>
    );
}
