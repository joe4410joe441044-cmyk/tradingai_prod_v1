import MoneyManagementApplicationProjectionCard from "./MoneyManagementApplicationProjectionCard";
import MoneyManagementCurrentConfiguration from "./MoneyManagementCurrentConfiguration";
import { MoneyManagementOverviewCard } from "./MoneyManagementOverviewPrimitives";
import MoneyManagementRiskVisualization from "./MoneyManagementRiskVisualization";
import MoneyManagementStepAnimation from "./MoneyManagementStepAnimation";
import "../../styles/money-management-visual-overview.css";

const UNKNOWN_VALUES = new Set([null, undefined, "", "UNKNOWN", "NOT PROJECTED"]);

function display(value, unit = "") {
    if (UNKNOWN_VALUES.has(value)) return "未算出";
    return `${value}${unit ? ` ${unit}` : ""}`;
}

function findField(current, key) {
    return current.fields.find((field) => field.key === key) ?? {};
}

function findProjection(model, key) {
    return model.projection.rows.find((row) => row.key === key) ?? {};
}

function survivalTone(value) {
    if (value === "SAFE_ZONE") return "safe";
    if (value === "CAUTION_ZONE" || value === "SAFE_BUT_TOO_STRICT") return "caution";
    if (value === "DANGER_ZONE") return "danger";
    return "unknown";
}

function BeforeAfterComparison({ model }) {
    const row = model.settings.find((setting) => setting.key === "riskPerTradePercent");
    const before = Number(row?.saved);
    const after = Number(row?.editing);
    const comparable = Number.isFinite(before) && Number.isFinite(after);
    const maximum = comparable ? Math.max(before, after, 0.01) : 1;
    const bars = [
        { label: "SAVED（保存済み）", value: row?.saved, width: comparable ? (before / maximum) * 100 : 0, tone: "saved" },
        { label: "EDITING（編集中）", value: row?.editing, width: comparable ? (after / maximum) * 100 : 0, tone: "editing" },
    ];
    return (
        <div className="mm-before-after" data-comparable={comparable}>
            <div className="mm-before-after__bars">
                {bars.map((bar) => (
                    <div key={bar.label}>
                        <span>{bar.label}</span>
                        <i><b data-tone={bar.tone} style={{ width: `${bar.width}%` }} /></i>
                        <strong>{comparable ? `${bar.value} ${row.unit}` : "未算出"}</strong>
                    </div>
                ))}
            </div>
            <p>{comparable ? `DIFFERENCE（差分） ${row.difference}` : "比較可能なSaved / Editing値がありません。"}</p>
            <small>PROJECTION（試算）— 保存・Runtime適用・注文を行いません。</small>
        </div>
    );
}

function AuthorityDetails({ current, reconciliation }) {
    const rows = [
        ["Backend Authority（バックエンド権限）", current.decisionAuthority],
        ["Data Freshness（データ鮮度）", current.freshness],
        ["Active Blockers（ブロック要因）", reconciliation.blockers.join(" · ") || "NONE REPORTED"],
        ["Warning Reasons（警告理由）", reconciliation.warnings.join(" · ") || "NONE REPORTED"],
        ["Configuration Provenance（設定値の出所）", current.fields?.[0]?.provenance ?? "UNKNOWN"],
        ["Runtime Source（Runtimeソース）", current.fields?.[0]?.source ?? "UNKNOWN"],
    ];
    return (
        <details className="mm-visual-technical">
            <summary><span>TECHNICAL PROVENANCE &amp; AUDIT（技術情報・監査）</span><small>VIEW DETAILS（詳細を表示）</small></summary>
            <div className="mm-visual-technical__body">
                <dl>{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
                <p>SAVED ≠ EFFECTIVE ≠ CURRENT ≠ HISTORICAL ≠ PROJECTION。Backend Runtime Authorityを優先します。</p>
            </div>
        </details>
    );
}

export default function MoneyManagementNormalVisualOverview({
    applicationProjection,
    current,
    gauges,
    moneyManagement,
    onOpenAnalysis,
    onOpenConfiguration,
    reconciliation,
}) {
    const risk = findField(current, "riskPerTrade");
    const daily = findField(current, "dailyLoss");
    const drawdown = findField(current, "maximumDrawdown");
    const survival = findField(current, "survival");
    const riskProjection = findProjection(applicationProjection, "riskPerTradePercent");
    const positionFlow = [
        { id: "capital", icon: "◉", label: "Account Capital", labelJa: "口座資金", value: display(applicationProjection.projection.capital, "USDT"), provenance: applicationProjection.projection.capital === "UNKNOWN" ? "UNKNOWN" : "CURRENT", unavailable: applicationProjection.projection.capital === "UNKNOWN" },
        { id: "risk", icon: "%", label: "Risk Budget", labelJa: "リスク予算", value: display(riskProjection.saved, "USDT"), provenance: riskProjection.saved === "UNKNOWN" ? "UNKNOWN" : "PROJECTION", unavailable: riskProjection.saved === "UNKNOWN" },
        { id: "stop", icon: "↕", label: "Stop Distance", labelJa: "損切り幅", value: "未算出", provenance: "NOT EXPOSED", unavailable: true },
        { id: "quantity", icon: "▰", label: "Position Quantity", labelJa: "ポジション数量", value: "未算出", provenance: "NOT EXPOSED", unavailable: true },
    ];
    const survivalFlow = [
        { id: "normal", icon: "✓", label: "Normal", labelJa: "通常状態", value: current.mmStatus, provenance: current.decisionAuthority, unavailable: current.mmStatus === "UNKNOWN" },
        { id: "watch", icon: "!", label: "Loss Watch", labelJa: "損失監視", value: display(drawdown.current, drawdown.unit), provenance: drawdown.current ? "CURRENT" : "UNKNOWN", unavailable: !drawdown.current },
        { id: "reduce", icon: "↓", label: "Risk Down", labelJa: "リスク縮小", value: "条件成立時", provenance: "EXPLANATION", unavailable: false },
        { id: "recover", icon: "↻", label: "Recovery Review", labelJa: "回復確認", value: "Backend判定", provenance: "EXPLANATION", unavailable: false },
    ];
    const ruleFlow = [
        { id: "risk", icon: "%", label: "Risk / Trade", labelJa: "取引リスク", value: display(risk.configured, risk.unit), provenance: "SAVED", unavailable: !risk.configured },
        { id: "daily", icon: "D", label: "Daily Limit", labelJa: "日次上限", value: display(daily.configured, daily.unit), provenance: "SAVED", unavailable: !daily.configured },
        { id: "drawdown", icon: "M", label: "Max Drawdown", labelJa: "最大DD", value: display(drawdown.configured, drawdown.unit), provenance: "SAVED", unavailable: !drawdown.configured },
        { id: "authority", icon: "◆", label: "Backend Decision", labelJa: "最終判定", value: current.decisionAuthority, provenance: "AUTHORITY", unavailable: current.decisionAuthority === "UNKNOWN" },
    ];
    const configCards = [
        { label: "Risk / Trade", labelJa: "取引リスク", value: display(risk.configured, risk.unit), tone: "profile", note: "SAVED（保存済み）" },
        { label: "Daily Loss Limit", labelJa: "日次損失上限", value: display(daily.configured, daily.unit), tone: "caution", note: "SAVED（保存済み）" },
        { label: "Maximum Drawdown", labelJa: "最大ドローダウン", value: display(drawdown.configured, drawdown.unit), tone: "danger", note: "SAVED（保存済み）" },
        { label: "Account Survival MM", labelJa: "口座存続MM", value: display(survival.current), tone: survivalTone(survival.current), note: survival.current ? "CURRENT（現在値）" : "UNKNOWN（不明）" },
    ];

    return (
        <div className="mm-visual-overview">
            <section className="mm-visual-zone mm-visual-zone--configuration" aria-labelledby="mm-visual-configuration-title">
                <header className="mm-visual-zone__header">
                    <div><span aria-hidden="true">⚙</span><h2 id="mm-visual-configuration-title">① MM CONFIGURATION <small>（MM設定確認）</small></h2></div>
                    <span className="mm-visual-zone__badge">{applicationProjection.application.saved}</span>
                </header>
                <div className="mm-visual-authority-strip">
                    <div><span>SELECTED PROFILE（選択）</span><strong>{applicationProjection.application.profile}</strong></div>
                    <div><span>SAVED REVISION（保存Rev）</span><strong>{applicationProjection.application.savedRevision}</strong></div>
                    <div><span>RUNTIME APPLIED（実行時適用）</span><strong>{applicationProjection.application.effectiveStatus}</strong></div>
                    <div><span>FRESHNESS（鮮度）</span><strong>{current.freshness}</strong></div>
                </div>
                <div className="mm-visual-config-grid">{configCards.map((card) => <MoneyManagementOverviewCard key={card.label} {...card} />)}</div>
                <section className="mm-visual-diagram-card mm-visual-diagram-card--cyan">
                    <header><h3>POSITION SIZING FLOW（資金配分のしくみ）</h3><span>AUTHORITY-SAFE EXPLANATION</span></header>
                    <MoneyManagementStepAnimation ariaLabel="Position sizing flow" steps={positionFlow} />
                </section>
                <div className="mm-visual-actions"><button onClick={onOpenConfiguration} type="button">OPEN CONFIGURATION（設定を開く）</button></div>
                <details className="mm-visual-details"><summary>VIEW SAVED / EFFECTIVE / CURRENT DETAILS（設定詳細を表示）</summary><MoneyManagementCurrentConfiguration model={current} moneyManagement={moneyManagement} onOpenConfiguration={onOpenConfiguration} onReset={moneyManagement.resetConfigurationDraft} onSave={moneyManagement.saveConfiguration} overviewOnly reconciliation={reconciliation} /></details>
            </section>

            <section className="mm-visual-zone mm-visual-zone--effect" aria-labelledby="mm-visual-effect-title">
                <header className="mm-visual-zone__header">
                    <div><span aria-hidden="true">▥</span><h2 id="mm-visual-effect-title">② MM EFFECT &amp; RISK <small>（設定効果・リスク）</small></h2></div>
                    <span className="mm-visual-zone__badge">{applicationProjection.application.pendingChanges}</span>
                </header>
                <MoneyManagementRiskVisualization model={gauges} />
                <section className="mm-visual-diagram-card mm-visual-diagram-card--green">
                    <header><h3>BEFORE / AFTER RISK（設定変更の効果）</h3><span>PROJECTION（試算）</span></header>
                    <BeforeAfterComparison model={applicationProjection} />
                </section>
                <section className="mm-visual-diagram-card mm-visual-diagram-card--violet">
                    <header><h3>ACCOUNT SURVIVAL MM（口座存続フロー）</h3><span>EXPLANATION（説明用）</span></header>
                    <MoneyManagementStepAnimation ariaLabel="Account Survival MM state flow" steps={survivalFlow} tone="violet" />
                </section>
                <details className="mm-visual-details"><summary>VIEW DETAILED PROJECTION（詳細な予測を見る）</summary><MoneyManagementApplicationProjectionCard model={applicationProjection} moneyManagement={moneyManagement} onOpenAnalysis={onOpenAnalysis} overviewOnly /></details>
                <details className="mm-visual-details"><summary>RULE INTERACTION FLOW（ルール相互作用）</summary><MoneyManagementStepAnimation ariaLabel="Rule interaction flow" steps={ruleFlow} tone="slate" /></details>
                <div className="mm-visual-actions"><button onClick={onOpenAnalysis} type="button">OPEN ANALYSIS &amp; PROJECTION（分析・予測を開く）</button></div>
            </section>

            <AuthorityDetails current={current} reconciliation={reconciliation} />
        </div>
    );
}
