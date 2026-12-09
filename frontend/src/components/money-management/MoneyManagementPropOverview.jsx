import { useState } from "react";
import { PropContractSummary } from "./MoneyManagementPropContractCatalog.jsx";
import MoneyManagementStepAnimation from "./MoneyManagementStepAnimation";
import "../../styles/money-management-prop-visual.css";

const ACTUAL_FLOWS = Object.freeze({
    progress: Object.freeze([
        { id: "account", icon: "◉", label: "Challenge Account", labelJa: "チャレンジ口座", value: "NOT CONNECTED", provenance: "PROP AUTHORITY", unavailable: true },
        { id: "target", icon: "◎", label: "Profit Target", labelJa: "利益目標", value: "NOT CONFIGURED", provenance: "UNKNOWN", unavailable: true },
        { id: "profit", icon: "+", label: "Current Profit", labelJa: "現在利益", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
        { id: "progress", icon: "%", label: "Target Progress", labelJa: "目標達成率", value: "INSUFFICIENT DATA", provenance: "UNKNOWN", unavailable: true },
    ]),
    loss: Object.freeze([
        { id: "equity", icon: "◉", label: "Account Equity", labelJa: "口座資産", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
        { id: "daily", icon: "D", label: "Daily Loss", labelJa: "日次損失", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
        { id: "maximum", icon: "M", label: "Maximum Loss", labelJa: "最大損失", value: "NOT CONFIGURED", provenance: "UNKNOWN", unavailable: true },
        { id: "buffer", icon: "◆", label: "Remaining Buffer", labelJa: "残り損失余力", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
    ]),
    projection: Object.freeze([
        { id: "current", icon: "%", label: "Current Progress", labelJa: "現在進捗", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
        { id: "days", icon: "D", label: "Trading Days", labelJa: "取引日数", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
        { id: "remaining", icon: "↗", label: "Remaining Target", labelJa: "残り目標", value: "UNKNOWN", provenance: "UNKNOWN", unavailable: true },
        { id: "outcome", icon: "?", label: "Projected Outcome", labelJa: "達成予測", value: "INSUFFICIENT DATA", provenance: "UNKNOWN", unavailable: true },
    ]),
});

const EXAMPLE_FLOWS = Object.freeze({
    progress: ACTUAL_FLOWS.progress.map((step) => ({ ...step, value: "DEMO STEP", provenance: "EXAMPLE · DEMO", unavailable: false })),
    loss: ACTUAL_FLOWS.loss.map((step) => ({ ...step, value: "DEMO STEP", provenance: "EXAMPLE · DEMO", unavailable: false })),
    projection: ACTUAL_FLOWS.projection.map((step) => ({ ...step, value: "DEMO STEP", provenance: "EXAMPLE · DEMO", unavailable: false })),
});

function PropConfigurationCard({ id, icon, label, labelJa, value }) {
    return (
        <article className="mm-prop-config-card" data-prop-config={id}>
            <span aria-hidden="true">{icon}</span>
            <div><small>{label}</small><p>{labelJa}</p></div>
            <strong className="mm-value--unavailable">{value}</strong>
            <em>PROP AUTHORITY</em>
        </article>
    );
}

function PropRiskCard({ id, label, labelJa, value, note, meter = false }) {
    return (
        <article className="mm-prop-risk-card" data-prop-risk={id}>
            <header><div><h3>{label}</h3><p>{labelJa}</p></div><span>UNKNOWN</span></header>
            <div className="mm-prop-risk-card__value"><strong className="mm-value--unavailable">{value}</strong></div>
            {meter && <div className="mm-prop-risk-card__meter" data-available="false"><i /><b>UNKNOWN</b></div>}
            <details>
                <summary>VIEW DETAILS（詳細表示）</summary>
                <div className="mm-prop-risk-card__details">
                    <p>{note}</p>
                    <dl>
                        <div><dt>Data Availability</dt><dd>NOT CONNECTED</dd></div>
                        <div><dt>Contract Information</dt><dd>NOT CONFIGURED</dd></div>
                        <div><dt>Authority Source</dt><dd>PROP AUTHORITY · UNAVAILABLE</dd></div>
                        <div><dt>Safety Handling</dt><dd>NO 0% / SAFE COERCION</dd></div>
                    </dl>
                </div>
            </details>
        </article>
    );
}

export default function MoneyManagementPropOverview({ authority, contract, current }) {
    const paper = authority?.paperProtectionStatus ?? "UNKNOWN";
    const hyro = authority?.hyroConnectionStatus ?? "UNVERIFIED";
    const live = authority?.propLiveProtectionStatus ?? "NOT_APPLIED";
    const [visualMode, setVisualMode] = useState("ACTUAL");
    const [activeVisualization, setActiveVisualization] = useState(null);
    const [authorityOpen, setAuthorityOpen] = useState(false);
    const example = visualMode === "EXAMPLE";
    const flows = example ? EXAMPLE_FLOWS : ACTUAL_FLOWS;
    const selectMode = (mode) => {
        setVisualMode(mode);
        setActiveVisualization(null);
    };
    const toggleVisualization = (id) => setActiveVisualization((active) => active === id ? null : id);
    const choices = [
        { id: "progress", icon: "↗", label: "CHALLENGE PROGRESS", labelJa: "チャレンジ進捗", tone: "cyan" },
        { id: "loss", icon: "◆", label: "LOSS LIMIT FLOW", labelJa: "損失制限の仕組み", tone: "gold" },
        { id: "projection", icon: "◎", label: "CHALLENGE PROJECTION", labelJa: "チャレンジ達成予測", tone: "violet" },
    ];

    return (
        <div className="mm-visual-overview mm-prop-visual-overview" data-profile="PROP_CHALLENGE">
            <PropContractSummary contract={contract} />
            <section aria-label="PROP runtime summary" className="mm-prop-contract-summary">
                <h2>PROP Runtimeの概要</h2>
                <p>表示中の停止コード: {current.rootBlocker ?? "UNKNOWN"}</p>
                <dl>
                    <div><dt>Challenge Progress（進捗）</dt><dd>未取得</dd></div>
                    <div><dt>Paper Protection</dt><dd data-paper-protection={paper}>{paper}</dd></div>
                    <div><dt>Hyro Connection</dt><dd data-hyro-connection={hyro}>{hyro}</dd></div>
                    <div><dt>PROP Live Protection</dt><dd data-prop-live-protection={live}>{live}</dd></div>
                </dl>
                <div className="mm-prop-separation">
                    <h3>CONTRACT RULES（契約上の制限）</h3>
                    <p>公開契約条件は上の参照欄で確認できます。Runtimeの実績データは未接続です。</p>
                    <h3>PERSONAL MM（自主的な保護ルール）</h3>
                    <p>利用者が自分で置く保護です。契約上の最大損失と内部MMの最大DDは別の値です。</p>
                </div>
            </section>
            <details className="mm-overview-secondary">
                <summary>契約カードと説明用の視覚化</summary>
            <section className="mm-visual-zone mm-visual-zone--configuration" aria-labelledby="mm-prop-configuration-title">
                <header className="mm-visual-zone__header"><div><span aria-hidden="true">⚙</span><h2 id="mm-prop-configuration-title">① PROP CONFIGURATION <small>（Runtime設定確認）</small></h2></div><span className="mm-visual-zone__badge">NOT CONNECTED</span></header>
                <div className="mm-prop-config-grid" aria-label="PROP configuration cards">
                    <PropConfigurationCard id="firm" icon="◆" label="PROP FIRM" labelJa="プロップ会社" value="NOT SELECTED" />
                    <PropConfigurationCard id="type" icon="◎" label="CHALLENGE TYPE" labelJa="チャレンジ種別" value="NOT CONFIGURED" />
                    <PropConfigurationCard id="size" icon="$" label="ACCOUNT SIZE" labelJa="口座規模" value="UNKNOWN" />
                    <PropConfigurationCard id="status" icon="◉" label="CONTRACT STATUS" labelJa="契約状態" value="NOT CONNECTED" />
                </div>
                <details className="mm-visual-details" data-panel="prop-contract-rules">
                    <summary>VIEW CONTRACT DETAILS（契約詳細を表示）</summary>
                    <div className="mm-prop-contract-details">
                        <p>NOT CONFIGURED — 正式な契約ルール値は採用されていません。</p>
                        <p>表示選択のみです。契約・MM・Execution Authorityは変更されません。</p>
                        <dl><div><dt>Daily Loss Limit</dt><dd>NOT CONFIGURED</dd></div><div><dt>Maximum Drawdown</dt><dd>NOT CONFIGURED</dd></div><div><dt>Root Blocker</dt><dd>{current.rootBlocker ?? "UNKNOWN"}</dd></div></dl>
                    </div>
                </details>
            </section>

            <section className="mm-visual-zone mm-visual-zone--effect" aria-labelledby="mm-prop-risk-title">
                <header className="mm-visual-zone__header"><div><span aria-hidden="true">▥</span><h2 id="mm-prop-risk-title">② PROP PROGRESS &amp; RISK <small>（PROP進捗・リスク）</small></h2></div><span className="mm-visual-zone__badge">INSUFFICIENT DATA</span></header>
                <div className="mm-prop-risk-grid" aria-label="PROP progress and risk cards">
                    <PropRiskCard id="profit-target" label="PROFIT TARGET" labelJa="利益目標" value="NOT CONFIGURED" note="Amount / ratio unavailable" />
                    <PropRiskCard id="target-progress" label="TARGET PROGRESS" labelJa="目標達成率" value="INSUFFICIENT DATA" note="No authoritative progress" meter />
                    <PropRiskCard id="daily-loss" label="DAILY LOSS LIMIT" labelJa="日次損失上限" value="NOT CONFIGURED" note="Usage UNKNOWN" meter />
                    <PropRiskCard id="maximum-drawdown" label="MAXIMUM DRAWDOWN" labelJa="最大損失" value="NOT CONFIGURED" note="Current loss UNKNOWN" meter />
                    <PropRiskCard id="loss-buffer" label="REMAINING LOSS BUFFER" labelJa="残り損失余力" value="UNKNOWN" note="Contract data required" meter />
                    <PropRiskCard id="trading-days" label="TRADING DAYS" labelJa="取引日数" value="UNKNOWN" note="Required / current unavailable" />
                </div>
            </section>

            <section className="mm-effect-visualization mm-prop-effect-visualization" aria-labelledby="mm-prop-visualization-title" data-mode={visualMode}>
                <header><div><span aria-hidden="true">▶</span><h2 id="mm-prop-visualization-title">③ PROP EFFECT VISUALIZATION <small>（PROP状況の視覚化）</small></h2></div><p>{example ? "EXAMPLE · DEMO" : "ACTUAL / AVAILABLE DATA"}</p></header>
                <div className="mm-visual-mode-switch" aria-label="PROP visualization data mode" role="group">
                    <button aria-pressed={!example} onClick={() => selectMode("ACTUAL")} type="button">ACTUAL / AVAILABLE DATA</button>
                    <button aria-pressed={example} onClick={() => selectMode("EXAMPLE")} type="button">EXAMPLE（説明用）</button>
                    <small>{example ? "説明専用データです。Runtime・Saved・Contract・Execution Authorityへ書き込みません。" : "PROP Authorityから取得可能なデータのみ表示します。"}</small>
                </div>
                <div className="mm-effect-picker" aria-label="PROP effect visualization selector">
                    {choices.map((choice) => (
                        <button aria-controls={`mm-prop-effect-panel-${choice.id}`} aria-expanded={activeVisualization === choice.id} className={`mm-effect-choice mm-effect-choice--${choice.tone}${activeVisualization === choice.id ? " is-selected" : ""}`} key={choice.id} onClick={() => toggleVisualization(choice.id)} type="button">
                            <span aria-hidden="true">{choice.icon}</span><strong>{choice.label}</strong><small>{choice.labelJa}</small><em>{activeVisualization === choice.id ? "CLOSE（閉じる）" : "OPEN（表示）"}</em>
                        </button>
                    ))}
                </div>
                {activeVisualization && <div className="mm-effect-expanded" id={`mm-prop-effect-panel-${activeVisualization}`}><section className={`mm-visual-diagram-card mm-visual-diagram-card--${choices.find((choice) => choice.id === activeVisualization)?.tone ?? "cyan"}`}><header><h3>{choices.find((choice) => choice.id === activeVisualization)?.label}</h3><span>{example ? "EXAMPLE · DEMO" : "PROP AUTHORITY"}</span></header><MoneyManagementStepAnimation ariaLabel={`PROP ${activeVisualization} flow`} key={`${activeVisualization}-${visualMode}`} steps={flows[activeVisualization]} tone={activeVisualization === "projection" ? "violet" : "cyan"} /></section></div>}
            </section>

            <details className="mm-visual-technical mm-prop-authority-details" onToggle={(event) => setAuthorityOpen(event.currentTarget.open)} open={authorityOpen}>
                <summary aria-expanded={authorityOpen}><span>④ PROP CONNECTION &amp; AUTHORITY（PROP接続・権限）</span><small>{authorityOpen ? "HIDE DETAILS（閉じる）" : "VIEW DETAILS（詳細を表示）"}</small></summary>
                <div className="mm-visual-technical__body"><dl>
                    <div><dt>Paper Protection</dt><dd>{paper}</dd></div><div><dt>Hyro Connection</dt><dd>{hyro}</dd></div><div><dt>PROP Live Protection</dt><dd>{live}</dd></div><div><dt>Challenge Status</dt><dd>UNKNOWN</dd></div><div><dt>Rule Compliance</dt><dd>NOT VERIFIED</dd></div><div><dt>Data Availability</dt><dd>NOT CONNECTED</dd></div><div><dt>Authority Source</dt><dd>NONE</dd></div><div><dt>Contract Provenance</dt><dd>NOT VERIFIED</dd></div><div><dt>Warning Reasons</dt><dd>{current.rootBlocker ?? "UNKNOWN"}</dd></div><div><dt>Freshness</dt><dd>{current.freshness ?? "UNKNOWN"}</dd></div><div><dt>MM / Execution Linkage</dt><dd>NONE</dd></div>
                </dl><p>NORMAL MM values are not reused as PROP contract facts. Display selection does not change Runtime or trading authority.</p>                </div>
            </details>
            </details>
        </div>
    );
}
