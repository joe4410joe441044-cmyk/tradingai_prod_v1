import { PropAnalysisEvidence, PropMonitoringEvidence, PropScenarioPreview } from "./MoneyManagementPropIntegration.jsx";
import MoneyManagementPropChallengeWorkspace from "./MoneyManagementPropChallengeWorkspace.jsx";

import { PropProtectionAuthoritySummary } from "./MoneyManagementPropProtectionGuide.jsx";
import MoneyManagementPropProtection from "./MoneyManagementPropProtection.jsx";
import { PropContractSummary } from "./MoneyManagementPropContractCatalog.jsx";
import { formatContractRule, formatUsdAmount } from "../../features/money-management/view/propContractSelection.js";

const PROP_GROUPS = Object.freeze({
    MONITORING: Object.freeze([
        ["Contract Status", Object.freeze([
            ["Runtime Provider / Challenge / Phase", "NOT CONNECTED"],
            ["Challenge State", "UNKNOWN"],
        ])],
        ["Challenge Progress", Object.freeze([
            ["Trading Days", "UNKNOWN"],
            ["Profit Target", "NOT VERIFIED"],
        ])],
        ["Daily Loss Remaining", Object.freeze([
            ["Current Loss", "UNKNOWN"],
            ["Contract Limit", "NOT VERIFIED", "dailyLoss"],
            ["Remaining Buffer", "UNKNOWN"],
        ])],
        ["Maximum Loss Remaining", Object.freeze([
            ["Current Loss", "UNKNOWN"],
            ["Contract Limit", "NOT VERIFIED", "maximumLoss"],
            ["Remaining Buffer", "UNKNOWN"],
        ])],
        ["Contract Authority", Object.freeze([
            ["Contract Authority", "NOT CONNECTED"],
        ])],
        ["Personal MM Status", Object.freeze([
            ["Personal MM", "NOT CONNECTED"],
            ["Protection Status", "UNKNOWN"],
        ])],
        ["BLOCK / WARNING", Object.freeze([
            ["MM Block", "UNKNOWN"],
            ["Warning", "PROP RUNTIME NOT CONNECTED"],
        ])],
        ["STOP / RESTART", Object.freeze([
            ["Stop Reason（停止理由）", "UNKNOWN"],
            ["Restart Condition（解除条件）", "応答がないため表示しません"],
            ["再開方法", "応答がないため表示しません"],
        ])],
    ]),
    SIMULATION: Object.freeze([
        ["Challenge Scenario", Object.freeze([
            ["Trade-by-trade Challenge Scenario", "NOT IMPLEMENTED"],
            ["Scenario Comparison", "NOT IMPLEMENTED"],
        ])],
        ["Contract Loss Simulation", Object.freeze([
            ["Contract Loss Simulation", "NOT IMPLEMENTED"],
            ["Simulation Contract Input", "NOT IMPLEMENTED"],
        ])],
        ["Profit Target Scenario", Object.freeze([
            ["Profit Target Scenario", "NOT IMPLEMENTED"],
            ["Initial Capital", "NOT CONNECTED"],
        ])],
        ["Personal MM Scenario", Object.freeze([
            ["Personal MM Scenario", "NOT IMPLEMENTED"],
            ["Position Size Calculation", "NOT IMPLEMENTED"],
            ["Compounding", "ISOLATED / NOT CONNECTED"],
            ["Runtime Side Effects", "NONE"],
        ])],
    ]),
    ANALYSIS: Object.freeze([
        ["Challenge Performance", Object.freeze([
            ["Challenge Progress", "INSUFFICIENT DATA"],
            ["Statistics", "NOT IMPLEMENTED"],
        ])],
        ["Contract Compliance", Object.freeze([
            ["Contract Compliance", "NOT CONNECTED"],
            ["Runtime History", "NOT CONNECTED"],
        ])],
        ["Loss Distribution", Object.freeze([
            ["Loss Distribution", "NOT IMPLEMENTED"],
        ])],
        ["Progress Analysis", Object.freeze([
            ["Completion Projection", "NOT IMPLEMENTED"],
        ])],
        ["Risk Models", Object.freeze([
            ["Kelly Criterion", "NOT APPLICABLE / NOT IMPLEMENTED"],
            ["Balsara Risk of Ruin", "NOT IMPLEMENTED"],
        ])],
        ["Personal MM Effectiveness", Object.freeze([
            ["Personal MM Effectiveness", "NOT CONNECTED"],
        ])],
    ]),
});

function PropUnavailableWorkspace({ contract, propProtection, tab, context }) {
    const title = tab === "ANALYSIS" ? "ANALYSIS & PROJECTION" : tab;
    const groups = PROP_GROUPS[tab];
    return (
        <div
            aria-label={`PROP CHALLENGE ${title}`}
            className="mm-prop-tab-workspace"
            data-prop-screen={tab === "SIMULATION" ? undefined : tab}
            data-runtime-application="NOT_CONNECTED"
        >
            {tab === "MONITORING" && <>
                <PropProtectionAuthoritySummary controller={propProtection} />
                <PropMonitoringEvidence context={context} />
            </>}
            {tab === "ANALYSIS" && <PropAnalysisEvidence context={context} protection={propProtection.protection} />}
            {tab !== "SIMULATION" && <PropContractSummary contract={contract} />}

            <section className="mm-prop-tab-status" aria-label={`${title} availability`}>
                <header className="mm-section-header">
                    <div>
                        <h2>{title}</h2>
                        {tab === "SIMULATION" && <p>
                            上の保護しきい値シナリオはローカル試算です。以下は実取引パス等の未実装項目です。
                            公開契約条件は上の参照欄に表示します。実測の比較にはPROP Runtimeが必要です。
                        </p>}
                        {tab === "ANALYSIS" && <p>分析の対象はPROP口座の実績です。</p>}
                    </div>
                </header>
                <div className="mm-prop-phase-grid">
                    {groups.map(([group, rows]) => (
                        <details className="mm-prop-phase-group" key={group} open={group !== "Risk Models"}>
                            <summary>{group}</summary>
                            <dl className="mm-prop-tab-status__grid">
                                {rows.map(([label, value, ruleId]) => {
                                    const rule = contract.rules[ruleId];
                                    return (
                                        <div className="mm-decision-row" key={`${group}-${label}`}>
                                            <dt>{label}</dt>
                                            <dd className={rule?.value != null ? undefined : "mm-value--unavailable"}>
                                                {rule?.value != null ? `${formatContractRule(rule)} · PUBLIC REFERENCE` : value}
                                                {rule?.referenceAmount != null && ` · ${formatUsdAmount(rule.referenceAmount)}`}
                                            </dd>
                                        </div>
                                    );
                                })}
                            </dl>
                        </details>
                    ))}
                </div>
            </section>

        </div>
    );
}

export default function MoneyManagementPropTabWorkspace({ contract, propProtection, survival, tab, context, onScenarioChange }) {
    const simulation = tab === "SIMULATION";
    if (tab === "CONFIGURATION" || simulation) {
        return (
            <div data-prop-screen={tab} className="mm-prop-tab-workspace">
                {simulation && <PropContractSummary contract={contract} />}
                {simulation && <PropScenarioPreview context={context} protection={propProtection.protection} onScenarioChange={onScenarioChange} />}
                {simulation && <MoneyManagementPropProtection controller={propProtection} readOnly />}
                <MoneyManagementPropChallengeWorkspace
                    contract={contract}
                    propProtection={propProtection}
                    simulation={simulation}
                    survival={survival}
                />
                {simulation && <PropUnavailableWorkspace contract={contract} propProtection={propProtection} tab={tab} context={context} />}
            </div>
        );
    }
    return <PropUnavailableWorkspace contract={contract} propProtection={propProtection} tab={tab} context={context} />;
}
