import { propFieldEffectGuide } from "../../features/money-management/view/propConfigurationModel.js";

function sliderValue(value, field) {
    if (typeof value === "string" && value.trim().length > 0) return value;
    return String(field.min);
}

function statusLabel(field, value) {
    if (field.type === "boolean") {
        return value === true ? "ON" : value === false ? "OFF" : "UNKNOWN";
    }
    if (field.type === "select") return value ?? "UNKNOWN";
    return value === "" || value === null || value === undefined ? "UNKNOWN" : String(value);
}

export default function MoneyManagementPropConfigurationField({
    disabled = false,
    error = null,
    field,
    guidance = null,
    onChange,
    value,
}) {
    const inputId = `mm-prop-field-${field.key}`;
    const errorId = `${inputId}-error`;
    const guide = propFieldEffectGuide(field.key);
    return (
        <div className="mm-prop-field" data-field-key={field.key} data-field-type={field.type}>
            <div className="mm-prop-field__head">
                <label htmlFor={inputId}>
                    {field.label}
                    <small>{field.unit ? `(${field.unit})` : field.type === "boolean" ? "ON / OFF" : "SELECT"}</small>
                </label>
                <span className="mm-prop-field__value" data-field-status={statusLabel(field, value)}>
                    {statusLabel(field, value)}
                    {field.unit && field.type === "number" && <small>{field.unit}</small>}
                </span>
            </div>

            {field.type === "boolean" && (
                <label className="mm-prop-field__boolean">
                    <input
                        checked={value === true}
                        disabled={disabled}
                        id={inputId}
                        onChange={(event) => onChange(event.target.checked)}
                        type="checkbox"
                    />
                    <span>{value === true ? "有効（プレビューのみ）" : "無効"}</span>
                </label>
            )}

            {field.type === "select" && (
                <select
                    aria-label={field.label}
                    disabled={disabled}
                    id={inputId}
                    onChange={(event) => onChange(event.target.value)}
                    value={value ?? ""}
                >
                    {field.options.map((option) => (
                        <option key={option} value={option}>{option}</option>
                    ))}
                </select>
            )}

            {field.type === "number" && (
                <div className="mm-prop-field__control">
                    <div className="mm-prop-field__number-row">
                        <input
                            aria-describedby={error ? errorId : undefined}
                            aria-invalid={Boolean(error)}
                            autoComplete="off"
                            disabled={disabled}
                            id={inputId}
                            inputMode="decimal"
                            onChange={(event) => onChange(event.target.value)}
                            spellCheck="false"
                            type="text"
                            value={value ?? ""}
                        />
                        {field.unit && <span>{field.unit}</span>}
                        <small>{field.min}–{field.max}</small>
                    </div>
                    <input
                        aria-label={`${field.label} slider`}
                        disabled={disabled}
                        max={field.max}
                        min={field.min}
                        onChange={(event) => onChange(event.target.value)}
                        step={field.step}
                        type="range"
                        value={sliderValue(value, field)}
                    />
                </div>
            )}

            {guidance && <p className="mm-current-field__meta">{guidance}</p>}
            {error && <p className="mm-prop-field__error" id={errorId} role="alert">{error}</p>}

            <details className="mm-prop-field__explain">
                <summary>説明・計算方法・リスクへの影響</summary>
                <dl>
                    <div>
                        <dt>機能</dt>
                        <dd>{field.explanation}</dd>
                    </div>
                    <div>
                        <dt>値を上げた場合</dt>
                        <dd>{guide.up}</dd>
                    </div>
                    <div>
                        <dt>値を下げた場合</dt>
                        <dd>{guide.down}</dd>
                    </div>
                    <div>
                        <dt>計算方法</dt>
                        <dd>入力値をPREVIEW計算に使用します。実測値はUNKNOWNのまま保持し、0へ変換しません。</dd>
                    </div>
                    <div>
                        <dt>PROP契約との関係</dt>
                        <dd>契約ルールは別データとして保存し、内部MM防御設定と混在させません。</dd>
                    </div>
                    <div>
                        <dt>Runtime適用状態</dt>
                        <dd>NOT CONNECTED / PREVIEW ONLY。Execution・注文・BOTへは接続しません。</dd>
                    </div>
                </dl>
            </details>

        </div>
    );
}
