import { useState } from "react";

import MoneyManagementCardShell from "./MoneyManagementCardShell";
import {
    MONEY_MANAGEMENT_CONFIGURATION_SECTION,
    SMALL_ACCOUNT_CONFIGURATION_SECTION_LABEL,
} from "../../features/money-management/view/moneyManagementInteractionViewModel";

const FIELD_LABEL_JA = Object.freeze({
    enabled: "資金管理を有効化",
    compoundingEnabled: "複利運用",
    dailyWarningPercent: "日次警告",
    dailyBlockPercent: "日次ブロック",
    weeklyWarningPercent: "週次警告",
    weeklyBlockPercent: "週次ブロック",
    monthlyWarningPercent: "月次警告",
    monthlyBlockPercent: "月次ブロック",
    maximumDrawdownPercent: "最大ドローダウン",
    totalExposurePercent: "総エクスポージャー上限",
    riskPerTradePercent: "1取引リスク",
    maximumPositionNotional: "最大ポジション想定元本",
    singleSymbolExposurePercent: "単一銘柄エクスポージャー",
    smallAccountMinimumContractMode: "少額口座モード",
    smallAccountAllowedSymbol: "許可銘柄",
    smallAccountMaxContracts: "最大契約数",
    smallAccountMaxRiskPercent: "最大リスク率",
    smallAccountMaxAbsoluteRiskUsdt: "最大絶対リスク",
    smallAccountMaxLeverage: "最大レバレッジ",
    smallAccountRequireIsolated: "分離マージン必須",
    smallAccountRequireFlatBeforeEntry: "新規前フラット必須",
    smallAccountRequireNoPending: "保留注文なし必須",
    smallAccountRequireManualSelection: "手動選択必須",
});

const SLIDER_CONFIG = Object.freeze({
    dailyWarningPercent: { min: "0.1", max: "10", step: "0.01", unit: "%" },
    dailyBlockPercent: { min: "0.2", max: "15", step: "0.01", unit: "%" },
    weeklyWarningPercent: { min: "0.2", max: "20", step: "0.01", unit: "%" },
    weeklyBlockPercent: { min: "0.3", max: "30", step: "0.01", unit: "%" },
    monthlyWarningPercent: { min: "0.3", max: "30", step: "0.01", unit: "%" },
    monthlyBlockPercent: { min: "0.4", max: "50", step: "0.01", unit: "%" },
    maximumDrawdownPercent: { min: "0.5", max: "50", step: "0.01", unit: "%" },
    totalExposurePercent: { min: "1", max: "500", step: "0.1", unit: "%" },
    riskPerTradePercent: { min: "0.1", max: "5", step: "0.01", unit: "%" },
    maximumPositionNotional: { min: "1", max: "10000", step: "1", unit: "USDT" },
    singleSymbolExposurePercent: { min: "1", max: "500", step: "1", unit: "%" },
    smallAccountMaxRiskPercent: { min: "0.1", max: "2", step: "0.1", unit: "%" },
    smallAccountMaxAbsoluteRiskUsdt: { min: "0.001", max: "0.158", step: "0.001", unit: "USDT" },
    smallAccountMaxLeverage: { min: "1", max: "3", step: "1", unit: "x" },
});

const FIELD_EXPLANATION = Object.freeze({
    riskPerTradePercent: "Next-entry risk budget; above 1% is elevated futures configuration.",
    maximumDrawdownPercent: "Configured drawdown budget used by MM governance.",
    totalExposurePercent: "Aggregate gross notional exposure cap.",
    maximumPositionNotional: "Absolute position notional ceiling.",
    monthlyBlockPercent: "Monthly entry-block threshold; saving does not clear an active block.",
});

function sliderValue(value, slider) {
    return typeof value === "string" && value.length > 0
        ? value
        : slider.min;
}

function differenceText(before, after, unit = "") {
    if (before === after) return "NO CHANGE";
    const beforeNumber = typeof before === "string" && before !== "" ? +before : NaN;
    const afterNumber = typeof after === "string" && after !== "" ? +after : NaN;
    if (!Number.isFinite(beforeNumber) || !Number.isFinite(afterNumber)) return "CHANGED";
    const difference = afterNumber - beforeNumber;
    return `${difference > 0 ? "+" : ""}${difference.toFixed(3).replace(/\.?0+$/, "")}${unit ? ` ${unit}` : ""}`;
}

function ConfigurationField({
    disabled,
    error,
    field,
    onChange,
    onResetField,
    authoritativeValue,
    safetyFixed = false,
    value,
}) {
    const inputId = `mm-configuration-${field.key}`;
    const errorId = `${inputId}-error`;
    const inputMode = field.type === "integer"
        ? "numeric"
        : field.type === "symbol"
            ? "text"
            : "decimal";
    const toggleState = value === true ? "ON" : value === false ? "OFF" : "UNKNOWN";
    return (
        <div className="mm-configuration-field">
            <label htmlFor={inputId}>
                {field.label}{FIELD_LABEL_JA[field.key] ? "（" + FIELD_LABEL_JA[field.key] + "）" : ""}
                {safetyFixed && (
                    <span className="mm-safety-fixed-badge">SAFETY FIXED</span>
                )}
            </label>
            {field.type === "boolean" ? (
                <div className="mm-configuration-boolean">
                    <input
                        checked={value === true}
                        disabled={disabled || safetyFixed}
                        id={inputId}
                        onChange={(event) => onChange({
                            [field.key]: event.target.checked,
                        })}
                        type="checkbox"
                    />
                    {field.key === "smallAccountMinimumContractMode" && (
                        <span data-testid="small-account-mode-toggle-state">
                            {toggleState}{toggleState === "ON" ? "（有効）" : toggleState === "OFF" ? "（無効）" : "（不明）"}
                        </span>
                    )}
                    {safetyFixed && (
                        <span className="mm-safety-fixed-note">ENFORCED</span>
                    )}
                </div>
            ) : (
                <div className="mm-configuration-control">
                    <div className="mm-number-input-row">
                        <input
                            aria-describedby={error ? errorId : undefined}
                            aria-invalid={Boolean(error)}
                            autoCapitalize={field.type === "symbol" ? "characters" : undefined}
                            autoComplete="off"
                            disabled={disabled}
                            id={inputId}
                            inputMode={inputMode}
                            onChange={(event) => onChange({ [field.key]: event.target.value })}
                            spellCheck="false"
                            max={SLIDER_CONFIG[field.key]?.max}
                            min={SLIDER_CONFIG[field.key]?.min}
                            step={SLIDER_CONFIG[field.key]?.step ?? (field.type === "integer" ? "1" : "any")}
                            type={field.type === "symbol" ? "text" : "number"}
                            value={value ?? ""}
                        />
                        {SLIDER_CONFIG[field.key]?.unit && <span>{SLIDER_CONFIG[field.key].unit}</span>}
                        <button
                            disabled={disabled || authoritativeValue === value}
                            onClick={() => onResetField(field.key, authoritativeValue)}
                            type="button"
                        >Reset</button>
                    </div>
                    {SLIDER_CONFIG[field.key] && (
                        <div className="mm-slider-row">
                            <input
                                aria-label={`${field.label} slider`}
                                disabled={disabled}
                                max={SLIDER_CONFIG[field.key].max}
                                min={SLIDER_CONFIG[field.key].min}
                                onChange={(event) => onChange({ [field.key]: event.target.value })}
                                step={SLIDER_CONFIG[field.key].step}
                                type="range"
                                value={sliderValue(value, SLIDER_CONFIG[field.key])}
                            />
                            <small>{SLIDER_CONFIG[field.key].min} – {SLIDER_CONFIG[field.key].max} {SLIDER_CONFIG[field.key].unit}</small>
                        </div>
                    )}
                    {FIELD_EXPLANATION[field.key] && <p className="mm-field-explanation">{FIELD_EXPLANATION[field.key]}</p>}
                    <dl className="mm-field-impact" aria-label={`${field.label} before and after`}>
                        <div><dt>BEFORE</dt><dd>{authoritativeValue ?? "UNKNOWN"}</dd></div>
                        <div><dt>AFTER</dt><dd>{value ?? "UNKNOWN"}</dd></div>
                        <div><dt>DIFFERENCE</dt><dd>{differenceText(authoritativeValue, value, SLIDER_CONFIG[field.key]?.unit)}</dd></div>
                    </dl>
                    {error && <p className="mm-field-error" id={errorId}>{error}</p>}
                </div>
            )}
        </div>
    );
}

function ConfigurationConflictNotice({ conflict }) {
    if (!conflict) return null;
    return (
        <div className="mm-operation-notice mm-operation-notice--danger" role="alert">
            <strong>CONFIGURATION CONFLICT</strong>
            <p>
                Backend configuration changed while this draft was being
                edited. Latest backend configuration has been reloaded.
                Your unsaved draft has been preserved. Review the
                differences before saving again.
            </p>
            {conflict.rows.map((row) => (
                <dl className="mm-conflict-row" key={row.key}>
                    <dt>{row.label}</dt>
                    <dd>
                        <span>Backend</span>
                        <code>{row.backendValue}</code>
                        <span>Your Draft</span>
                        <code>{row.draftValue}</code>
                    </dd>
                </dl>
            ))}
        </div>
    );
}

export default function MoneyManagementConfigurationCard({
    authoritativeConfiguration,
    draft,
    interaction,
    onDraftChange,
    onReset,
    onSave,
    sections = null,
    showActions = true,
    title = "Configuration",
}) {
    const [feedback, setFeedback] = useState(null);
    const configuration = interaction.configuration;
    const editingDisabled =
        configuration.draftStatus === "SAVING CONFIGURATION";
    const showDisabledReason = configuration.saveDisabledReason &&
        !configuration.saveDisabledReason.includes("no unsaved changes");
    const showCore = !sections || sections.includes(MONEY_MANAGEMENT_CONFIGURATION_SECTION.CORE);
    const showSmallAccount =
        !sections ||
        sections.includes(MONEY_MANAGEMENT_CONFIGURATION_SECTION.SMALL_ACCOUNT);
    const uniqueFields = Array.from(
        new Map(configuration.fields.map((field) => [field.key, field])).values(),
    );
    const coreFields = uniqueFields.filter(
        (field) =>
            field.section !== MONEY_MANAGEMENT_CONFIGURATION_SECTION.SMALL_ACCOUNT,
    );
    const smallAccountFields = uniqueFields.filter(
        (field) =>
            field.section === MONEY_MANAGEMENT_CONFIGURATION_SECTION.SMALL_ACCOUNT,
    );

    const change = (patch) => {
        setFeedback(null);
        onDraftChange(patch);
    };
    const reset = () => {
        setFeedback(null);
        onReset();
    };
    const save = async () => {
        setFeedback(null);
        const result = await onSave();
        if (result?.ok) setFeedback("Configuration saved");
    };
    const renderField = (field) => (
        <ConfigurationField
            disabled={editingDisabled}
            error={configuration.fieldErrors[field.key]}
            field={field}
            key={field.key}
            authoritativeValue={authoritativeConfiguration?.[field.key]}
            onChange={change}
            onResetField={(key, value) => change({ [key]: value })}
            safetyFixed={field.key.startsWith("smallAccountRequire")}
            value={draft?.[field.key]}
        />
    );

    return (
        <MoneyManagementCardShell
            className="mm-card--configuration"
            title={title}
        >
            <p>Standard risk ≤1%; above 1% up to 5% is elevated leveraged-futures configuration. Exposure above 100% up to 500% is gross notional / equity and requires explicit operator configuration.</p>
            <dl className="mm-configuration-meta">
                <div>
                    <dt>Backend Revision（設定リビジョン）</dt>
                    <dd>{configuration.revision}</dd>
                </div>
                <div>
                    <dt>Backend Source（設定元）</dt>
                    <dd>{configuration.source}</dd>
                </div>
                <div>
                    <dt>Draft Status（編集状態）</dt>
                    <dd
                        data-status={configuration.draftStatus}
                    >
                        {configuration.draftStatus}
                    </dd>
                </div>
            </dl>
            <ConfigurationConflictNotice
                conflict={configuration.conflict}
            />
            {configuration.errorMessage && (
                <p className="mm-operation-notice mm-operation-notice--danger" role="alert">
                    {configuration.errorMessage}
                </p>
            )}
            {showCore && (
                <div className="mm-configuration-fields">
                    {coreFields.map(renderField)}
                </div>
            )}
            {showSmallAccount && (
                <section
                    aria-label={SMALL_ACCOUNT_CONFIGURATION_SECTION_LABEL}
                    className="mm-configuration-section mm-configuration-section--small-account"
                >
                    <h4 className="mm-configuration-section__title">
                        {SMALL_ACCOUNT_CONFIGURATION_SECTION_LABEL}
                    </h4>
                    <p className="mm-configuration-section__note">
                        Approved profile: XRPUSDTM · 1 contract · ≤2.0% · ≤0.158 USDT ·
                        ≤3x isolated. All requirements are SAFETY FIXED and remain
                        enforced while the mode is on. Turning the mode off preserves
                        the stored profile. CONFIGURED ON does not imply EFFECTIVE ON;
                        the runtime effective state is not exposed.
                    </p>
                    <div className="mm-configuration-fields">
                        {smallAccountFields.map(renderField)}
                    </div>
                </section>
            )}
            {showActions && (
                <div className="mm-action-row">
                <button
                    disabled={Boolean(configuration.resetDisabledReason)}
                    onClick={reset}
                    title={configuration.resetDisabledReason ?? "Reset to backend configuration"}
                    type="button"
                >
                    Reset Draft
                </button>
                <button
                    disabled={Boolean(configuration.saveDisabledReason)}
                    onClick={save}
                    title={configuration.saveDisabledReason ?? "Save configuration"}
                    type="button"
                >
                    Save Configuration
                </button>
                </div>
            )}
            {showDisabledReason && (
                <p className="mm-disabled-reason">
                    {configuration.saveDisabledReason}
                </p>
            )}
            {feedback && (
                <p aria-live="polite" className="mm-operation-success">
                    {feedback}
                </p>
            )}
        </MoneyManagementCardShell>
    );
}
