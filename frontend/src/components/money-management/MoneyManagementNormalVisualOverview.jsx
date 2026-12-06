import { useState } from "react";
import MoneyManagementApplicationProjectionCard from "./MoneyManagementApplicationProjectionCard";
import MoneyManagementBeforeAfterAnimation from "./MoneyManagementBeforeAfterAnimation";
import MoneyManagementCapitalDrawdownSection from "./MoneyManagementCapitalDrawdownSection";
import MoneyManagementCompactRiskVisualization from "./MoneyManagementCompactRiskVisualization";
import MoneyManagementCurrentConfiguration from "./MoneyManagementCurrentConfiguration";
import MoneyManagementSettingCard from "./MoneyManagementSettingCard";
import { resolveActiveRulesDisplay } from "./moneyManagementControlCenterModel.js";
import { latestHistoryMetric, overviewMetric, remainingLossCapacity } from "./moneyManagementOverviewSummary.js";
import MoneyManagementStepAnimation from "./MoneyManagementStepAnimation";
import "../../styles/money-management-visual-overview.css";
import "../../styles/money-management-visual-phase3.css";
import "../../styles/money-management-visual-phase4.css";

const UNKNOWN_VALUES = new Set([null, undefined, "", "UNKNOWN", "NOT PROJECTED"]);
const EXAMPLE_POSITION_FLOW = Object.freeze([
    { id: "capital", icon: "◉", label: "Account Capital", labelJa: "口座資金", value: "$10,000", provenance: "EXAMPLE", unavailable: false },
    { id: "risk", icon: "%", label: "Risk Budget", labelJa: "リスク予算", value: "$50 · 0.50%", provenance: "EXAMPLE", unavailable: false },
    { id: "stop", icon: "↕", label: "Stop Distance", labelJa: "損切り幅", value: "10 pips", provenance: "EXAMPLE", unavailable: false },
    { id: "quantity", icon: "▰", label: "Position Quantity", labelJa: "ポジション数量", value: "未算出", provenance: "EXAMPLE · SPEC REQUIRED", unavailable: true },
]);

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

function AuthorityDetails({ current, reconciliation }) {
    const [open, setOpen] = useState(false);
    const rows = [
        ["Backend Authority（バックエンド権限）", current.decisionAuthority],
        ["Data Freshness（データ鮮度）", current.freshness],
        ["Active Blockers（ブロック要因）", reconciliation.blockers.join(" · ") || "NONE REPORTED"],
        ["Warning Reasons（警告理由）", reconciliation.warnings.join(" · ") || "NONE REPORTED"],
        ["Configuration Provenance（設定値の出所）", current.fields?.[0]?.provenance ?? "UNKNOWN"],
        ["Runtime Source（Runtimeソース）", current.fields?.[0]?.source ?? "UNKNOWN"],
    ];
    return (
        <details className="mm-visual-technical" onToggle={(event) => setOpen(event.currentTarget.open)} open={open}>
            <summary aria-expanded={open}><span>TECHNICAL PROVENANCE &amp; AUDIT（技術情報・監査）</span><small>{open ? "HIDE DETAILS（閉じる）" : "VIEW DETAILS（詳細を表示）"}</small></summary>
            <div className="mm-visual-technical__body">
                <dl>{rows.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}</dl>
                <p>SAVED ≠ EFFECTIVE ≠ CURRENT ≠ HISTORICAL ≠ PROJECTION。Backend Runtime Authorityを優先します。</p>
            </div>
        </details>
    );
}

export default function MoneyManagementNormalVisualOverview({ applicationProjection, current, gauges, moneyManagement, monitoring, onOpenAnalysis, onOpenConfiguration, reconciliation, viewAuthority }) {
    const [visualMode, setVisualMode] = useState("ACTUAL");
    const [activeVisualization, setActiveVisualization] = useState(null);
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
    const exampleSurvivalFlow = survivalFlow.map((step) => ({ ...step, value: "説明用シナリオ", provenance: "EXAMPLE", unavailable: false }));
    const ruleFlow = [
        { id: "risk", icon: "%", label: "Risk / Trade", labelJa: "取引リスク", value: display(risk.configured, risk.unit), provenance: "SAVED", unavailable: !risk.configured },
        { id: "daily", icon: "D", label: "Daily Limit", labelJa: "日次上限", value: display(daily.configured, daily.unit), provenance: "SAVED", unavailable: !daily.configured },
        { id: "drawdown", icon: "M", label: "Max Drawdown", labelJa: "最大DD", value: display(drawdown.configured, drawdown.unit), provenance: "SAVED", unavailable: !drawdown.configured },
        { id: "authority", icon: "◆", label: "Backend Decision", labelJa: "最終判定", value: current.decisionAuthority, provenance: "AUTHORITY", unavailable: current.decisionAuthority === "UNKNOWN" },
    ];
    const configCards = [
        { id: "risk", icon: "%", label: "RISK / TRADE", labelJa: "取引リスク", value: display(risk.configured, risk.unit), provenance: "SAVED" },
        { id: "daily", icon: "D", label: "DAILY LOSS", labelJa: "日次損失上限", value: display(daily.configured, daily.unit), provenance: "SAVED" },
        { id: "drawdown", icon: "↘", label: "MAX DD", labelJa: "最大ドローダウン", value: display(drawdown.configured, drawdown.unit), provenance: "SAVED" },
        { id: "survival", icon: "◆", label: "SURVIVAL MM", labelJa: "口座存続MM評価", value: display(survival.current), provenance: survival.current ? "CURRENT" : "UNKNOWN" },
    ];
    const activeRules = resolveActiveRulesDisplay({
        configuration: moneyManagement.configuration,
        configurationFailed: Boolean(moneyManagement.configurationError),
    });
    const effectiveRules = moneyManagement.configuration?.authority?.effectiveRules;
    const example = visualMode === "EXAMPLE";
    const selectVisualMode = (mode) => {
        setVisualMode(mode);
        setActiveVisualization(null);
    };
    const toggleVisualization = (id) => {
        setActiveVisualization((active) => active === id ? null : id);
    };

    return (
        <div className="mm-visual-overview">
            <section aria-label="Account summary" className="mm-account-summary">
                <header className="mm-section-header"><div><h2>ACCOUNT SUMMARY（口座概要）</h2><p>現在値と履歴だけを表示します。保存済みの上限は実績として扱いません。</p></div></header>
                <dl className="mm-account-summary__grid">
                    {[
                        ["Account Capital（口座資金）", overviewMetric({ fresh: current.freshness === "FRESH", runtimeValue: moneyManagement.status?.metrics?.equity })],
                        ["Current Equity（現在資産）", overviewMetric({ fresh: false, historyValue: latestHistoryMetric(monitoring, viewAuthority, "equity") })],
                        ["Realized PnL（実現損益）", overviewMetric({ fresh: false, historyValue: latestHistoryMetric(monitoring, viewAuthority, "realizedPnl") })],
                        ["Current Drawdown（現在DD）", overviewMetric({ fresh: current.freshness === "FRESH", runtimeValue: drawdown.current, historyValue: latestHistoryMetric(monitoring, viewAuthority, "drawdownPercent") })],
                        ["Daily Loss（日次損失）", overviewMetric({ fresh: current.freshness === "FRESH", runtimeValue: daily.current })],
                        ["Remaining Loss Capacity（残余許容量）", { value: current.freshness === "FRESH" ? remainingLossCapacity(daily.configured, daily.current) : "未取得", source: current.freshness === "FRESH" ? "DIFFERENCE" : "UNAVAILABLE" }],
                    ].map(([label, item]) => (
                        <div key={label}>
                            <dt>{label}</dt>
                            <dd>{item.value}</dd>
                            <small>{item.source === "RUNTIME" ? "Runtime実測" : item.source === "HISTORICAL" ? `${viewAuthority}履歴` : item.source === "DIFFERENCE" ? "保存上限と実測の差" : "未取得"}</small>
                        </div>
                    ))}
                </dl>
            </section>

            <section className="mm-overview-charts" aria-labelledby="mm-overview-charts-title">
                <header className="mm-section-header">
                    <div><h2 id="mm-overview-charts-title">CAPITAL / PROFIT &amp; LOSS / DRAWDOWN</h2><p>選択中のPAPER / LIVE履歴のみを表示します。履歴がなければNO DATA AVAILABLEです。</p></div>
                    <span className="mm-chip mm-chip--muted">{viewAuthority} · HISTORICAL</span>
                </header>
                <MoneyManagementCapitalDrawdownSection history={monitoring} viewAuthority={viewAuthority} />
            </section>

            <section aria-label="Active MM rules" className="mm-active-rules">
                <header className="mm-section-header"><div><h2>ACTIVE MM RULES（有効なルール）</h2><p>{activeRules.detail}</p></div></header>
                <p className="mm-active-rules__count">件数 {activeRules.value}</p>
                {Array.isArray(effectiveRules) && effectiveRules.length > 0 ? (
                    <ul className="mm-active-rules__list">
                        {effectiveRules.map((rule) => (
                            <li key={rule}>
                                <strong>{rule}</strong>
                                <span>適用中</span>
                                <span>制限値 未取得</span>
                                <span>解除条件 未取得</span>
                            </li>
                        ))}
                    </ul>
                ) : activeRules.value === "0" ? <p>適用中のルールはありません。保存済みONは、ここには出しません。</p> : <p>ルール一覧は未取得です。0件とは扱いません。</p>}
            </section>
            <section aria-label="Warnings and block reasons" className="mm-warning-strip">
                <h2>WARNINGS / BLOCK REASONS（警告・停止理由）</h2>
                <p>{reconciliation.blockers.length ? reconciliation.blockers.join(" · ") : "停止理由の報告なし"}</p>
                <p>{reconciliation.warnings.length ? reconciliation.warnings.join(" · ") : "警告の報告なし"}</p>
            </section>

            <section aria-label="Additional risk information" className="mm-additional-risk">
                <h2>追加のリスク情報</h2>
                <p>エクスポージャー {latestHistoryMetric(monitoring, viewAuthority, "exposureUtilization")}。Risk / Exposure グラフは削除せず、主表示は監視タブへ移す前提で折り畳んでいます。</p>
            </section>
            <details className="mm-overview-secondary">
                <summary>詳細な設定確認・リスク計算・視覚化</summary>
            <section className="mm-visual-zone mm-visual-zone--configuration" aria-labelledby="mm-visual-configuration-title">
                <header className="mm-visual-zone__header"><div><span aria-hidden="true">⚙</span><h2 id="mm-visual-configuration-title">① MM CONFIGURATION <small>（MM設定確認）</small></h2></div><span className="mm-visual-zone__badge">{applicationProjection.application.saved}</span></header>
                <div className="mm-visual-authority-strip">
                    <div><span>SELECTED PROFILE（選択）</span><strong>{applicationProjection.application.profile}</strong></div>
                    <div><span>SAVED REVISION（保存Rev）</span><strong>{applicationProjection.application.savedRevision}</strong></div>
                    <div><span>RUNTIME APPLIED（実行時適用）</span><strong>{applicationProjection.application.effectiveStatus}</strong></div>
                    <div><span>FRESHNESS（鮮度）</span><strong>{current.freshness}</strong></div>
                </div>
                <div className="mm-setting-card-grid">{configCards.map((card) => <MoneyManagementSettingCard key={card.id} {...card} />)}</div>
                <div className="mm-visual-actions"><button onClick={onOpenConfiguration} type="button">OPEN CONFIGURATION（設定を開く）</button></div>
                <details className="mm-visual-details"><summary>VIEW SAVED / EFFECTIVE / CURRENT DETAILS（設定詳細を表示）</summary><MoneyManagementCurrentConfiguration model={current} onOpenConfiguration={onOpenConfiguration} onReset={moneyManagement.resetConfigurationDraft} onSave={moneyManagement.saveConfiguration} overviewOnly reconciliation={reconciliation} /></details>
            </section>

            <section className="mm-visual-zone mm-visual-zone--effect" aria-labelledby="mm-visual-effect-title">
                <header className="mm-visual-zone__header"><div><span aria-hidden="true">▥</span><h2 id="mm-visual-effect-title">② MM EFFECT &amp; RISK <small>（設定効果・リスク）</small></h2></div><span className="mm-visual-zone__badge">{applicationProjection.application.pendingChanges}</span></header>
                <MoneyManagementCompactRiskVisualization model={gauges} />
                <section className="mm-before-after-primary" aria-label="Before and after risk preview">
                    <header>
                        <div><h3>BEFORE / AFTER RISK</h3><p>保存値とDraft試算を比較します。実測Runtime値ではありません。</p></div>
                        <span>PROJECTION · NO RUNTIME EFFECT</span>
                    </header>
                    <MoneyManagementBeforeAfterAnimation example={false} key="comparison-primary" model={applicationProjection} />
                </section>
                <details className="mm-visual-details"><summary>VIEW DETAILED PROJECTION（詳細な予測を見る）</summary><MoneyManagementApplicationProjectionCard model={applicationProjection} moneyManagement={moneyManagement} onOpenAnalysis={onOpenAnalysis} overviewOnly /></details>
                <div className="mm-visual-actions"><button onClick={onOpenAnalysis} type="button">OPEN ANALYSIS &amp; PROJECTION（分析・予測を開く）</button></div>
            </section>

            <section className="mm-effect-visualization" aria-labelledby="mm-effect-visualization-title" data-mode={visualMode}>
                <header><div><span aria-hidden="true">▶</span><h2 id="mm-effect-visualization-title">③ MM EFFECT VISUALIZATION <small>（MM設定効果の視覚化）</small></h2></div><p>{example ? "EXAMPLE（説明用）" : "ACTUAL / AVAILABLE DATA"}</p></header>
                <div className="mm-visual-mode-switch" aria-label="Visualization data mode" role="group">
                    <button aria-pressed={!example} onClick={() => selectVisualMode("ACTUAL")} type="button">ACTUAL / AVAILABLE DATA</button>
                    <button aria-pressed={example} onClick={() => selectVisualMode("EXAMPLE")} type="button">EXAMPLE（説明用）</button>
                    <small>{example ? "実口座・保存設定・Runtime・注文へ反映しない説明専用データです。" : "取得可能なAuthority付きデータのみ表示します。"}</small>
                </div>
                <div className="mm-effect-picker" aria-label="MM effect visualization selector">
                    {[
                        { id: "position", icon: "%", label: "POSITION SIZING", labelJa: "資金配分のしくみ", tone: "cyan" },
                        { id: "survival", icon: "◆", label: "ACCOUNT SURVIVAL", labelJa: "口座存続MMの動作", tone: "violet" },
                    ].map((choice) => (
                        <button
                            aria-controls={`mm-effect-panel-${choice.id}`}
                            aria-expanded={activeVisualization === choice.id}
                            className={`mm-effect-choice mm-effect-choice--${choice.tone}${activeVisualization === choice.id ? " is-selected" : ""}`}
                            key={choice.id}
                            onClick={() => toggleVisualization(choice.id)}
                            type="button"
                        >
                            <span aria-hidden="true">{choice.icon}</span>
                            <strong>{choice.label}</strong>
                            <small>{choice.labelJa}</small>
                            <em>{activeVisualization === choice.id ? "CLOSE（閉じる）" : "OPEN（表示）"}</em>
                        </button>
                    ))}
                </div>
                {activeVisualization && (
                    <div className="mm-effect-expanded" id={`mm-effect-panel-${activeVisualization}`}>
                        {activeVisualization === "position" && <section className="mm-visual-diagram-card mm-visual-diagram-card--cyan"><header><h3>POSITION SIZING FLOW（資金配分のしくみ）</h3><span>{example ? "EXAMPLE（説明用）" : "AUTHORITY-SAFE"}</span></header><MoneyManagementStepAnimation ariaLabel="Position sizing flow" key={`position-${visualMode}`} steps={example ? EXAMPLE_POSITION_FLOW : positionFlow} /></section>}
                        {activeVisualization === "survival" && <section className="mm-visual-diagram-card mm-visual-diagram-card--violet"><header><h3>ACCOUNT SURVIVAL MM FLOW（口座存続MMの動作）</h3><span>{example ? "EXAMPLE（説明用）" : "EXPLANATION（説明用）"}</span></header><MoneyManagementStepAnimation ariaLabel="Account Survival MM state flow" key={`survival-${visualMode}`} steps={example ? exampleSurvivalFlow : survivalFlow} tone="violet" /></section>}
                    </div>
                )}
                <details className="mm-visual-details"><summary>RULE INTERACTION FLOW（ルール相互作用）</summary><MoneyManagementStepAnimation ariaLabel="Rule interaction flow" steps={ruleFlow} tone="slate" /></details>
            </section>
            </details>

            <AuthorityDetails current={current} reconciliation={reconciliation} />
        </div>
    );
}
