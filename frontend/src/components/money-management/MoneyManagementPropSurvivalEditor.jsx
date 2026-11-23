import MoneyManagementPropConfigurationField from "./MoneyManagementPropConfigurationField.jsx";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function toNumber(value) {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
}

function clampPercent(value) {
    if (value === null) return 0;
    return Math.max(0, Math.min(100, value));
}

function Meter({ label, value, unit = null, percent = 0, tone = "unknown", caption = null, markerLabel = null, markerPercent = null }) {
    return (
        <div className="mm-prop-meter" data-tone={tone}>
            <div className="mm-prop-meter__head">
                <span>{label}</span>
                <strong>
                    {value}
                    {unit && value !== "UNKNOWN" && value !== "NOT CALCULABLE" && <small>{unit}</small>}
                </strong>
            </div>
            <div
                aria-hidden="true"
                className="mm-prop-meter__track"
            >
                <span
                    className="mm-prop-meter__fill"
                    style={{ width: `${clampPercent(percent)}%` }}
                />
                {markerPercent !== null && (
                    <span
                        className="mm-prop-meter__marker"
                        style={{ left: `${clampPercent(markerPercent)}%` }}
                        title={markerLabel ?? undefined}
                    />
                )}
            </div>
            {markerLabel && <small className="mm-prop-meter__marker-label">▲ {markerLabel}</small>}
            {caption && <small className="mm-prop-meter__caption">{caption}</small>}
        </div>
    );
}

function Stat({ label, value, unit = null, note = null, tone = "unknown" }) {
    return (
        <div className="mm-prop-stat" data-tone={tone}>
            <span>{label}</span>
            <strong>
                {value}
                {unit && value !== "UNKNOWN" && value !== "NOT CALCULABLE" && <small>{unit}</small>}
            </strong>
            {note && <small>{note}</small>}
        </div>
    );
}

function curvePoints(curve, maxAllowed) {
    if (!curve || curve.length === 0 || !maxAllowed) return "";
    return curve.map((point, index) => {
        const x = curve.length === 1 ? 0 : (index / (curve.length - 1)) * 100;
        const allowed = toNumber(point.allowedRisk);
        const safe = allowed === null ? 0 : allowed;
        const y = 40 - (safe / maxAllowed) * 36;
        return `${x.toFixed(2)},${y.toFixed(2)}`;
    }).join(" ");
}

function RiskCurve({ draftCurve, savedCurve }) {
    const values = [...draftCurve, ...savedCurve]
        .map((point) => toNumber(point.allowedRisk))
        .filter((value) => value !== null);
    const maxAllowed = values.length > 0 ? Math.max(...values) : null;
    const draftPoints = curvePoints(draftCurve, maxAllowed);
    const savedPoints = curvePoints(savedCurve, maxAllowed);
    return (
        <div className="mm-prop-curve" data-has-points={draftPoints ? "YES" : "NO"}>
            <div className="mm-prop-curve__legend">
                <span><i data-line="draft" /> DRAFT（編集中）</span>
                <span><i data-line="saved" /> SAVED（保存済み）</span>
            </div>
            {draftPoints ? (
                <svg aria-label="Dynamic risk scaling preview curve" role="img" viewBox="0 0 100 40">
                    <line className="mm-prop-curve__axis" x1="0" x2="100" y1="40" y2="40" />
                    <line className="mm-prop-curve__axis" x1="0" x2="0" y1="2" y2="40" />
                    {savedPoints && (
                        <polyline className="mm-prop-curve__saved" fill="none" points={savedPoints} />
                    )}
                    <polyline className="mm-prop-curve__draft" fill="none" points={draftPoints} />
                </svg>
            ) : (
                <p className="mm-value--unavailable">NOT CALCULABLE（曲線の前提値が不正）</p>
            )}
            {draftCurve.length > 0 && (
                <dl className="mm-prop-curve__points">
                    {draftCurve.map((point, index) => (
                        <div key={`${point.drawdown}-${index}`}>
                            <dt>{point.drawdown}% DD</dt>
                            <dd>{point.allowedRisk} USDT<small>{point.multiplier}x</small></dd>
                        </div>
                    ))}
                </dl>
            )}
        </div>
    );
}

function BeforeAfter({ preview }) {
    return (
        <div className="mm-prop-before-after">
            <div className="mm-prop-before-after__head">
                <h3>RISK IMPACT PREVIEW</h3>
                <MoneyManagementZoneBadge label={preview.valid ? "VALID PREVIEW" : "VALIDATION BLOCKED"} zone={preview.valid ? "UNKNOWN" : "DANGER_ZONE"} />
            </div>
            <div className="mm-prop-before-after__flow">
                <Stat label="BEFORE / Risk Per Trade" value={preview.beforeRisk} unit="USDT" tone="saved" />
                <span aria-hidden="true" className="mm-prop-before-after__arrow">→</span>
                <Stat label="AFTER / Risk Per Trade" value={preview.afterRisk} unit="USDT" tone="draft" />
                <Stat label="DIFFERENCE" value={preview.riskDifference} unit="USDT" tone="draft" />
            </div>
            <div className="mm-prop-preview-grid">
                <Meter
                    caption="1取引リスク ÷ リスク予算"
                    label="Budget Utilization"
                    percent={toNumber(preview.configuredPerTradeBudgetUse)}
                    tone="warning"
                    unit="%"
                    value={preview.configuredPerTradeBudgetUse}
                />
                <Meter
                    caption="契約最大損失に対する内部防御ラインの位置"
                    label="Internal Protection Buffer"
                    percent={(() => {
                        const internal = toNumber(preview.internalProtectionLimit);
                        const contract = toNumber(preview.contractLimit);
                        return internal !== null && contract ? (internal / contract) * 100 : 0;
                    })()}
                    markerLabel="CONTRACT LIMIT"
                    markerPercent={100}
                    tone={preview.protectionState === "CAUTION" ? "warning" : "safe"}
                    unit="%"
                    value={preview.internalProtectionLimit}
                />
            </div>
            <div className="mm-prop-preview-grid">
                <Stat label="Maximum Estimated Loss / Trade" value={preview.estimatedMaximumLoss} unit="USDT" note="シナリオ値。実損失ではありません。" />
                <Stat label="Configured Risk Budget" value={preview.configuredBudget} unit="USDT" />
                <Stat label="Estimated Loss Capacity" value={preview.estimatedLossCapacity} unit="回" note="予算 ÷ 1取引リスクの整数参考値。" />
                <Stat label="PROP Contract Limit" value={preview.contractLimit} unit="%" note="契約ルール（ユーザー入力・未検証）" tone="warning" />
                <Stat label="Contract / Internal Buffer" value={preview.protectionMargin} unit="%" note={preview.protectionState} tone={preview.protectionState === "CAUTION" ? "warning" : "safe"} />
            </div>
            <div className="mm-prop-preview-grid mm-prop-preview-grid--unknown">
                <Stat label="Actual Remaining Budget" value={preview.actualRemainingBudget} note="Runtime実測は未接続のためUNKNOWN。" />
                <Stat label="Actual Loss" value={preview.actualLoss} note="実測は未接続のためUNKNOWN。" />
                <Stat label="Current Drawdown" value={preview.currentDrawdown} note="実測は未接続のためUNKNOWN。" />
                <Stat label="Estimated Position Size" value={preview.estimatedPositionSize} note="価格・数量契約が未接続のため算出しません。" />
            </div>
        </div>
    );
}

function ScenarioPanels({ preview }) {
    return (
        <div className="mm-prop-preview-grid">
            <div className="mm-prop-preview-card">
                <h4>DYNAMIC RISK SCALING</h4>
                <RiskCurve draftCurve={preview.draftCurve} savedCurve={preview.savedCurve} />
            </div>
            <div className="mm-prop-preview-card">
                <h4>PROFIT PRESERVATION（シナリオ）</h4>
                <Stat label="Protected Profit Scenario" value={preview.protectedProfitScenario} unit="%" note={preview.profitScenarioSource} />
                <Stat label="Profit Lock Start" value={preview.profitLockStart} unit="%" />
                <Stat label="Profit Giveback Limit" value={preview.profitGivebackLimit} unit="%" />
                <Stat label="Current Profit" value={preview.currentProfit} note="実測利益はUNKNOWN。0として扱いません。" />
            </div>
            <div className="mm-prop-preview-card">
                <h4>RECOVERY CONTROL</h4>
                <Stat label="Recovery Adjusted Risk" value={preview.recoveryAdjustedRisk} unit="USDT" />
                <Stat label="Recovery Trigger" value={preview.recoveryTrigger} unit="% DD" />
                <Stat label="Recovery Completion" value={preview.recoveryCompletionThreshold} unit="% DD" />
                <Stat label="Re-entry Eligibility" value={preview.reentryEligibility} note="再開許可は発行しません。" />
            </div>
        </div>
    );
}

export default function MoneyManagementPropSurvivalEditor({
    draft,
    fieldErrors,
    groups,
    onChange,
    preview,
}) {
    return (
        <div className="mm-prop-survival-editor">
            <BeforeAfter preview={preview} />
            <ScenarioPanels preview={preview} />

            <div className="mm-prop-group-list">
                {groups.map((group) => (
                    <details className="mm-prop-group" key={group.id} open>
                        <summary>
                            <span className="mm-prop-group__code">{group.code}</span>
                            <span>
                                <strong>{group.title}</strong>
                                <small>{group.titleJa}</small>
                            </span>
                            <MoneyManagementZoneBadge label="PREVIEW ONLY" zone="UNKNOWN" />
                        </summary>
                        <div className="mm-prop-group__body">
                            {group.fields.map((field) => (
                                <MoneyManagementPropConfigurationField
                                    error={fieldErrors?.[field.key] ?? null}
                                    field={field}
                                    key={field.key}
                                    onChange={(value) => onChange(field.key, value)}
                                    value={draft.settings[field.key]}
                                />
                            ))}
                        </div>
                    </details>
                ))}
            </div>
        </div>
    );
}
