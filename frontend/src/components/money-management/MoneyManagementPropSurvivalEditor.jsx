import { useState } from "react";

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

function riskImpact(preview) {
    const before = toNumber(preview.beforeRisk);
    const after = toNumber(preview.afterRisk);
    if (before === null || after === null) return { arrow: "→", summary: "変化を計算できません", tone: "unknown" };
    const difference = after - before;
    if (difference === 0) return { arrow: "→", summary: "1取引あたりの想定損失に変化はありません", tone: "neutral" };
    const percent = before === 0 ? null : Math.abs(difference / before) * 100;
    return difference < 0
        ? { arrow: "↓", summary: `1取引あたりの想定損失が${percent === null ? "減少" : `${percent.toFixed(1)}%減少`}`, tone: "safe" }
        : { arrow: "↑", summary: `1取引あたりの想定損失が${percent === null ? "増加" : `${percent.toFixed(1)}%増加`}`, tone: "danger" };
}

function groupSummary(group, draft, preview, fieldErrors) {
    const toggleField = group.fields.find((field) => field.type === "boolean");
    const values = group.fields
        .filter((field) => field.type !== "boolean")
        .slice(0, 3)
        .map((field) => `${field.label}: ${draft.settings[field.key]}${field.unit ? ` ${field.unit}` : ""}`);
    const errorCount = group.fields.filter((field) => fieldErrors?.[field.key]).length;
    const impact = {
        A: `予算使用率 ${preview.configuredPerTradeBudgetUse}%`,
        B: `最低倍率 ${draft.settings.minimumRiskMultiplier}x`,
        C: `契約余裕 ${preview.protectionMargin}%`,
        D: `利益保護 ${preview.protectedProfitScenario}%`,
        E: `回復時リスク ${preview.recoveryAdjustedRisk} USDT`,
    }[group.code] ?? "PREVIEW";
    return {
        errorCount,
        impact,
        toggle: toggleField ? (draft.settings[toggleField.key] ? "ON" : "OFF") : null,
        values,
    };
}

function meterTone(value, warning, danger) {
    const numeric = toNumber(value);
    const warningValue = toNumber(warning);
    const dangerValue = toNumber(danger);
    if (numeric === null) return "unknown";
    if (dangerValue !== null && numeric >= dangerValue) return "danger";
    if (warningValue !== null && numeric >= warningValue) return "warning";
    return "safe";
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

function RiskCurve({ draftCurve, hasSavedConfiguration, savedCurve }) {
    const values = [...draftCurve, ...(hasSavedConfiguration ? savedCurve : [])]
        .map((point) => toNumber(point.allowedRisk))
        .filter((value) => value !== null);
    const maxAllowed = values.length > 0 ? Math.max(...values) : null;
    const draftPoints = curvePoints(draftCurve, maxAllowed);
    const savedPoints = curvePoints(savedCurve, maxAllowed);
    return (
        <div className="mm-prop-curve" data-has-points={draftPoints ? "YES" : "NO"}>
            <div className="mm-prop-curve__legend">
                <span><i data-line="draft" /> DRAFT（編集中）</span>
                {hasSavedConfiguration
                    ? <span><i data-line="saved" /> SAVED（保存済み）</span>
                    : <span>保存済み曲線なし</span>}
            </div>
            {draftPoints ? (
                <svg aria-label="Dynamic risk scaling preview curve" role="img" viewBox="0 0 100 40">
                    <line className="mm-prop-curve__axis" x1="0" x2="100" y1="40" y2="40" />
                    <line className="mm-prop-curve__axis" x1="0" x2="0" y1="2" y2="40" />
                    {hasSavedConfiguration && savedPoints && (
                        <polyline className="mm-prop-curve__saved" fill="none" points={savedPoints} />
                    )}
                    <polyline className="mm-prop-curve__draft" fill="none" points={draftPoints} />
                </svg>
            ) : (
                <p className="mm-value--unavailable">NOT CALCULABLE（曲線の前提値が不正）</p>
            )}
            <div className="mm-prop-curve__axes" aria-hidden="true">
                <span>Y: RISK AMOUNT / MULTIPLIER</span>
                <span>X: DRAWDOWN →</span>
            </div>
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

function BeforeAfter({ draft, preview }) {
    const impact = riskImpact(preview);
    const budgetTone = meterTone(
        preview.configuredPerTradeBudgetUse,
        draft.settings.budgetWarningThreshold,
        draft.settings.budgetProtectionThreshold,
    );
    const internal = toNumber(preview.internalProtectionLimit);
    const contract = toNumber(preview.contractLimit);
    const internalPercent = internal !== null && contract ? (internal / contract) * 100 : 0;
    const marginPercent = toNumber(preview.protectionMargin);
    const protectionTone = preview.protectionState === "INTERNAL LIMIT EXCEEDS CONTRACT"
        ? "danger"
        : preview.protectionState === "CAUTION" ? "warning" : preview.protectionState === "BUFFER AVAILABLE" ? "safe" : "unknown";
    return (
        <div className="mm-prop-before-after" data-impact-tone={impact.tone}>
            <div className="mm-prop-before-after__head">
                <div>
                    <h3>BEFORE / AFTER RISK DETAILS</h3>
                    <p>設定変更による想定リスク差分。実損失・Runtime判定ではありません。</p>
                </div>
                <MoneyManagementZoneBadge label={preview.valid ? "VALID PREVIEW" : "VALIDATION BLOCKED"} zone={preview.valid ? "UNKNOWN" : "DANGER_ZONE"} />
            </div>
            <div className="mm-prop-before-after__flow">
                <Stat label="BEFORE / Risk Per Trade" value={preview.beforeRisk} unit="USDT" tone="saved" />
                <span aria-hidden="true" className="mm-prop-before-after__arrow">{impact.arrow}</span>
                <Stat label="AFTER / Risk Per Trade" value={preview.afterRisk} unit="USDT" tone={impact.tone} />
                <Stat label="DIFFERENCE" value={preview.riskDifference} unit="USDT" note={impact.summary} tone={impact.tone} />
            </div>
            <div className="mm-prop-preview-grid mm-prop-preview-grid--gauges">
                <Meter
                    caption="1取引リスク ÷ リスク予算"
                    label="Budget Utilization"
                    percent={toNumber(preview.configuredPerTradeBudgetUse)}
                    tone={budgetTone}
                    unit="%"
                    value={preview.configuredPerTradeBudgetUse}
                />
                <Meter
                    caption="契約最大損失に対する内部防御ライン（ユーザー入力・未検証）"
                    label="Internal Protection Buffer"
                    percent={internalPercent}
                    markerLabel="CONTRACT LIMIT"
                    markerPercent={100}
                    tone={protectionTone}
                    unit="%"
                    value={preview.internalProtectionLimit}
                />
                <Meter
                    caption={`契約上限 − 内部防御ライン / ${preview.protectionState}`}
                    label="Contract / Internal Buffer"
                    percent={contract && marginPercent !== null ? (marginPercent / contract) * 100 : 0}
                    tone={protectionTone}
                    unit="%"
                    value={preview.protectionMargin}
                />
            </div>
            <div className="mm-prop-preview-grid">
                <Stat label="Maximum Estimated Loss / Trade" value={preview.estimatedMaximumLoss} unit="USDT" note="シナリオ値。実損失ではありません。" />
                <Stat label="Configured Risk Budget" value={preview.configuredBudget} unit="USDT" />
                <Stat label="Estimated Loss Capacity" value={preview.estimatedLossCapacity} unit="回" note="予算 ÷ 1取引リスクの整数参考値。" />
                <Stat label="PROP Contract Limit" value={preview.contractLimit} unit="%" note="契約ルール（ユーザー入力・未検証）" tone="warning" />
            </div>
            <details className="mm-prop-detail-disclosure mm-prop-runtime-details">
                <summary>RUNTIME / CALCULATION DETAILS（実測・算出不能項目）</summary>
                <div className="mm-prop-preview-grid mm-prop-preview-grid--unknown">
                    <Stat label="Actual Remaining Budget" value={preview.actualRemainingBudget} note="Runtime実測は未接続のためUNKNOWN。" />
                    <Stat label="Actual Loss" value={preview.actualLoss} note="実測は未接続のためUNKNOWN。" />
                    <Stat label="Current Drawdown" value={preview.currentDrawdown} note="実測は未接続のためUNKNOWN。" />
                    <Stat label="Estimated Position Size" value={preview.estimatedPositionSize} note="価格・数量契約が未接続のため算出しません。" />
                </div>
            </details>
        </div>
    );
}

function ScenarioPanels({ preview }) {
    return (
        <details className="mm-prop-scenario-disclosure">
            <summary>
                <span>SCENARIO DETAILS（曲線・利益保護・回復制御）</span>
                <span>{preview.protectedProfitScenario}% PROTECTED · {preview.recoveryAdjustedRisk} USDT RECOVERY</span>
            </summary>
            <div className="mm-prop-preview-grid mm-prop-preview-grid--scenarios">
                <div className="mm-prop-preview-card">
                    <h4>DYNAMIC RISK SCALING</h4>
                    <RiskCurve draftCurve={preview.draftCurve} hasSavedConfiguration={preview.hasSavedConfiguration} savedCurve={preview.savedCurve} />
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
                    <Stat label="Re-entry Eligibility" value={preview.reentryEligibility} note="NOT CONNECTEDはOFFを意味しません。再開許可は発行しません。" />
                </div>
            </div>
        </details>
    );
}

export function MoneyManagementPropCompactRiskChange({ preview }) {
    const impact = riskImpact(preview);
    return (
        <div className="mm-prop-compact-risk" data-impact-tone={impact.tone} role="status">
            <div className="mm-prop-compact-risk__head">
                <strong>COMPACT RISK CHANGE INDICATOR</strong>
                <span>PREVIEW ONLY · 実取引リスクは変更されません</span>
            </div>
            <div className="mm-prop-compact-risk__flow">
                <div>
                    <span>BEFORE RISK / TRADE</span>
                    <strong>{preview.beforeRisk}<small> USDT</small></strong>
                </div>
                <span aria-hidden="true" className="mm-prop-compact-risk__arrow">{impact.arrow}</span>
                <div>
                    <span>AFTER RISK / TRADE</span>
                    <strong>{preview.afterRisk}<small> USDT</small></strong>
                </div>
                <div data-emphasis="difference">
                    <span>DIFFERENCE</span>
                    <strong>{preview.riskDifference}<small> USDT</small></strong>
                </div>
            </div>
            <small className="mm-prop-compact-risk__note">{impact.summary}。詳細はMONITORING &amp; VERIFICATIONで確認してください。</small>
        </div>
    );
}

export function MoneyManagementPropRiskPreview({ draft, preview }) {
    return (
        <div className="mm-prop-risk-preview">
            <BeforeAfter draft={draft} preview={preview} />
            <ScenarioPanels preview={preview} />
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
    const [openGroups, setOpenGroups] = useState(() => new Set([groups[0]?.id].filter(Boolean)));
    const setGroupOpen = (groupId, open) => {
        setOpenGroups((current) => {
            const next = new Set(current);
            if (open) next.add(groupId);
            else next.delete(groupId);
            return next;
        });
    };
    return (
        <div className="mm-prop-survival-editor">
            <div className="mm-prop-group-list">
                {groups.map((group) => {
                    const summary = groupSummary(group, draft, preview, fieldErrors);
                    const open = openGroups.has(group.id);
                    return (
                    <details
                        className="mm-prop-group"
                        data-error-count={summary.errorCount}
                        key={group.id}
                        onToggle={(event) => setGroupOpen(group.id, event.currentTarget.open)}
                        open={open}
                    >
                        <summary>
                            <span className="mm-prop-group__code">{group.code}</span>
                            <span className="mm-prop-group__heading">
                                <strong>{group.title}</strong>
                                <small>{group.titleJa}</small>
                            </span>
                            <span className="mm-prop-group__summary-values">
                                {summary.values.map((value) => <small key={value}>{value}</small>)}
                            </span>
                            <span className="mm-prop-group__summary-state">
                                {summary.toggle && <strong>{summary.toggle}</strong>}
                                <small>{summary.impact}</small>
                                {summary.errorCount > 0 && <b>{summary.errorCount} ERROR</b>}
                            </span>
                            <span aria-hidden="true" className="mm-prop-group__chevron">{open ? "−" : "+"}</span>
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
                    );
                })}
            </div>
        </div>
    );
}
