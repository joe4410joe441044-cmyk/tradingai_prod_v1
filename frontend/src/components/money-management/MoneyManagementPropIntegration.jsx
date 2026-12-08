import { PropProtectionAuthoritySummary } from "./MoneyManagementPropProtectionGuide.jsx";
import { formatAccountSize, formatUsdAmount } from "../../features/money-management/view/propContractSelection.js";
import { formatProtectionRate } from "../../features/money-management/view/propProtectionModel.js";
import { PROP_ACCOUNT_TYPES, PROP_SCENARIOS } from "../../features/money-management/view/propIntegration.js";
import { formatDecimalDisplay, formatObservedAtJst } from "../../features/prop-accounts/hyroObservationViewModel.js";

function formatReferenceLimit(points) {
    return points == null ? null : `${formatProtectionRate(points)} · PUBLIC REFERENCE`;
}

function paperRelease(context) {
    if (context?.runtimeEffectiveContext?.scope !== "PAPER") return "LIVE保護は未適用。PAPERの解除条件は未取得。";
    return context.releaseCondition ?? "PAPER保護に解除条件の報告なし。LIVE保護は未適用。";
}

function paperRestart(context) {
    if (context?.runtimeEffectiveContext?.scope !== "PAPER") return "LIVE PROTECTION NOT_APPLIED";
    return context.restartEligibility ?? "NOT_REQUIRED";
}

function runtimeAppliedLabel(context) {
    if (context?.runtimeEffectiveContext?.scope !== "PAPER") return "NOT RUNTIME APPLIED";
    if (context.runtimeApplicationStatus === "RUNTIME_BLOCKED") return "PAPER RUNTIME BLOCKED · NOT HYRO LIVE";
    if (context.runtimeApplied) return "PAPER RUNTIME APPLIED · NOT HYRO LIVE";
    return "NOT RUNTIME APPLIED";
}

function Facts({ values }) {
    return <dl className="mm-prop-catalog__grid">
        {values.map(([label, value]) => (
            <div key={label}><dt>{label}</dt><dd>{value ?? "UNKNOWN"}</dd></div>
        ))}
    </dl>;
}

export function PropAccountScope({ context, onChange }) {
    const { selection } = context;
    return (
        <section className="mm-prop-tab-status mm-prop-integration" aria-label="HyroTrader account context">
            <div className="mm-section-header">
                <h2>HyroTrader PROP</h2>
                <div className="mm-action-row" role="group" aria-label="PROP account type">
                    {Object.values(PROP_ACCOUNT_TYPES).map((type) => (
                        <button key={type} type="button" aria-pressed={selection.accountType === type} onClick={() => onChange(type)}>
                            {type.replace("_", " ")}
                        </button>
                    ))}
                </div>
            </div>
            <Facts values={[
                ["Provider", "HyroTrader"],
                ["Account Type", selection.accountType],
                ["Selected Challenge", selection.challengeId ?? "Trial · ID UNKNOWN"],
                ["Contract Version", selection.contractVersionId],
                ["Account Size", formatAccountSize(selection.accountSize)],
                ["Account Currency", selection.accountCurrency ?? "UNVERIFIED"],
                ["Phase", selection.phaseId],
                ["Account ID", selection.propAccountId],
                ["Account Connection", context.connectionStatus],
                ["Paper Protection", context.paperProtectionStatus],
                ["Hyro Connection", context.hyroConnectionStatus],
                ["PROP Live Protection", context.propLiveProtectionStatus],
                ["Data Quality", context.dataQuality],
                ["Contract Rules", context.contractRuleStatus],
                ["Configuration Status", context.configurationStatus],
                ["Validation", context.validationStatus],
                ["Saved Locally", context.savedLocally ? "SAVED LOCALLY" : "NOT SAVED LOCALLY"],
                ["Validated", context.validated ? "VALIDATED" : "NOT VALIDATED"],
                ["Runtime Applied", runtimeAppliedLabel(context)],
                ["Runtime Application", context.runtimeApplicationStatus],
            ]} />
            <p>選択中の参照契約です。Hyro Terminalの読取にはサーバー側のAgent Tokenと対象口座の照合が必要です。</p>
        </section>
    );
}

function TrialHistory({ history }) {
    if (!history) return <p>保存済みのFree Trial観測を確認できませんでした。</p>;
    return (
        <section className="mm-prop-tab-status mm-prop-history" aria-label="Historical Free Trial observation">
            <h3>HISTORICAL · FREE TRIAL</h3>
            <Facts values={[
                ["保存観測日時", formatObservedAtJst(history.observedAt)],
                ["保存時の段階", history.stage],
                ["取得時のEquity", formatDecimalDisplay(history.equity)],
                ["取得時のcurrentLoss（単位未確認）", formatDecimalDisplay(history.reportedLoss)],
            ]} />
            <p>保存時の読取データです。現在の口座値・STOP判定には使用しません。</p>
        </section>
    );
}

export function PropMonitoringEvidence({ context }) {
    return (
        <section className="mm-prop-tab-status" aria-label="PROP account and runtime evidence">
            <h2>ACCOUNT DATA &amp; RUNTIME</h2>
            <Facts values={[
                ["Current Account Identity", context.selection.propAccountId],
                ["Connection Status", context.connectionStatus],
                ["Paper Protection", context.paperProtectionStatus],
                ["Hyro Connection", context.hyroConnectionStatus],
                ["PROP Live Protection", context.propLiveProtectionStatus],
                ["Last Successful Read", context.lastSuccessfulRead ? formatObservedAtJst(context.lastSuccessfulRead) : null],
                ["Data Freshness", context.accountDataStatus],
                ["Balance", context.currentAccountData.balance], ["Current Equity", context.currentAccountData.equity],
                ["Realized PnL", context.currentAccountData.realizedPnl], ["Unrealized PnL", context.currentAccountData.unrealizedPnl],
                ["Fees", context.currentAccountData.fees],
                ["Daily Loss Limit", formatReferenceLimit(context.referenceLimits?.dailyLoss)],
                ["Max Loss Limit", formatReferenceLimit(context.referenceLimits?.maximumLoss)],
                ["Daily Loss Floor", null], ["Maximum Loss Floor", null],
                ["Remaining Daily Buffer", null], ["Remaining Maximum Buffer", null],
                ["Runtime Application", context.runtimeApplicationStatus],
                ["WARNING STATE", context.warningState], ["ENTRY BLOCK STATE", context.entryBlockState],
                ["POSITION PROTECTION STATE", context.positionProtectionState],
                ["STOP REASON", null], ["RELEASE CONDITION", null], ["RESTART ELIGIBILITY", null],
            ]} />
            <p>上限率は公開参照です。損失下限と残バッファは未観測のため、現在の保護余力には使いません。</p>
            {context.selection.accountType === PROP_ACCOUNT_TYPES.TRIAL
                ? <TrialHistory history={context.history} />
                : <p>有料プログラムの公開式では、日次下限は日初Equity − 初期残高 × 日次上限率、最大損失下限は初期残高 − 初期残高 × 最大損失率です。個別契約への適用は未確認です。</p>}
        </section>
    );
}

export function PropScenarioPreview({ context, protection, onScenarioChange }) {
    const { scenario } = context;
    const row = protection?.rows[scenario.ruleId];
    return (
        <section className="mm-prop-tab-status" aria-label="PROP scenario simulation">
            <h2>PROTECTION SCENARIOS</h2>
            <p>SIMULATION ONLY · NOT RUNTIME APPLIED</p>
            <label className="mm-configuration-field">Simulation Scenario
                <select value={scenario.id} onChange={(event) => onScenarioChange(event.target.value)}>
                    {Object.entries(PROP_SCENARIOS).map(([id, label]) => <option key={id} value={id}>{label}</option>)}
                </select>
            </label>
            <Facts values={[
                ["Account Size", formatAccountSize(context.selection.accountSize)],
                ["Simulation Rule", scenario.ruleId === "maximumLoss" ? "MAXIMUM LOSS" : "DAILY LOSS"],
                ["Contract Loss Limit", formatProtectionRate(row?.limit)],
                ["AUTO STOP", formatProtectionRate(row?.auto.stop)],
                ["CUSTOM STOP", row?.settings.stop.mode === "CUSTOM" ? formatProtectionRate(row.selected.stop) : "NOT SELECTED"],
                ["Safety Buffer", formatProtectionRate(row?.selected.buffer, "buffer")],
                ["Warning Threshold", formatProtectionRate(row?.selected.warning)],
                ["Simulated Loss", scenario.loss],
                ["Reference Amount", scenario.referenceAmount == null ? null : `${formatUsdAmount(scenario.referenceAmount)} · USD NOMINAL`],
                ["Warning", scenario.warning], ["Entry Block", scenario.entry], ["Position Protection", scenario.position],
            ]} />
            {scenario.loss && row?.limit > 0 && <div className="mm-prop-scenario-tracks" aria-label="Simulated threshold comparison">
                {[["Warning", row.selected.warning], ["STOP", row.selected.stop], ["Scenario", Number.parseFloat(scenario.loss) * 100]].map(([label, rate]) => (
                    <div key={label}><span>{label}</span>
                        <meter min="0" max={row.limit / 100} value={Math.max(0, rate) / 100} aria-label={label} />
                        <span>{formatProtectionRate(rate)}</span>
                    </div>
                ))}
            </div>}
            {scenario.note && <p>{scenario.note}</p>}
        </section>
    );
}

export function PropAnalysisEvidence({ context, protection }) {
    const [daily, maximum] = [protection?.rows.dailyLoss, protection?.rows.maximumLoss];
    return (
        <section className="mm-prop-tab-status" aria-label="PROP data quality and analysis">
            <h2>DATA QUALITY &amp; PROTECTION ANALYSIS</h2>
            <Facts values={[
                ["Data Quality", context.dataQuality],
                ["Account Data", context.accountDataStatus],
                ["Contract Verification", context.contractRuleStatus],
                ["Daily Contract Limit", formatProtectionRate(daily?.limit)],
                ["Maximum Contract Limit", formatProtectionRate(maximum?.limit)],
                ["Daily STOP Margin", formatProtectionRate(daily?.remaining, "buffer")],
                ["Maximum STOP Margin", formatProtectionRate(maximum?.remaining, "buffer")],
                ["Daily Warning-to-STOP Distance", formatProtectionRate(daily?.warningGap, "buffer")],
                ["Maximum Warning-to-STOP Distance", formatProtectionRate(maximum?.warningGap, "buffer")],
                ["Selected Simulation", context.scenario.label],
                ["Simulated Entry Result", context.scenario.entry],
                ["Simulated Distance to Warning", context.scenario.warningDistance],
                ["Simulated Distance to STOP", context.scenario.stopDistance],
                ["Actual Runtime Account Data", "UNKNOWN"],
            ]} />
            <p>未確認項目 · 対象口座の契約版、手数料込み損益、日初Equity、最大損失判定の測定基準。</p>
            {context.selection.accountType === PROP_ACCOUNT_TYPES.TRIAL && <TrialHistory history={context.history} />}
        </section>
    );
}

export function PropOverviewProtection({ context, controller }) {
    return (
        <>
        <PropProtectionAuthoritySummary controller={controller} />
        <section className="mm-prop-tab-status" aria-label="Selected protection summary">
            <h2>PROTECTION SUMMARY</h2>
            <Facts values={[
                ["Local Configuration", controller.saved ? `SAVED LOCALLY · REV ${controller.saved.revision}` : "NO SAVED CONFIGURATION"],
                ["Saved Locally", context.savedLocally ? "SAVED LOCALLY" : "NOT SAVED LOCALLY"],
                ["Validated", context.validated ? "VALIDATED" : context.validationStatus],
                ["Verification", controller.rulesChanged ? "REVIEW REQUIRED" : controller.protection.validation],
                ["Runtime Applied", runtimeAppliedLabel(context)],
                ["Runtime Application", context.runtimeApplicationStatus],
                ["Release Condition", paperRelease(context)],
                ["Restart Condition", paperRestart(context)],
                ["Per Trade Protection", context.perTradeProtectionStatus ?? "NOT_APPLIED"],
            ]} />
            {Object.entries(controller.protection.rows).map(([id, row]) => <p key={id}>
                {id === "dailyLoss" ? "日次損失" : id === "maximumLoss" ? "最大損失" : "1取引損失"}
                {" · 契約上限 "}{formatProtectionRate(row.limit)}
                {" · AUTO "}{formatProtectionRate(row.auto.stop)}
                {" · "}{row.settings.stop.mode}{' STOP '}{formatProtectionRate(row.selected.stop)}
                {" · WARNING "}{formatProtectionRate(row.selected.warning)}{row.settings.warningEnabled ? " (ON)" : " (OFF)"}
                {" · 保護 "}{row.settings.enabled ? "ON" : "OFF"}
            </p>)}
            <p>日次STOPは00:00 UTCの基準更新後に再評価します。最大損失STOPの再開には個別の再評価が必要です。</p>
        </section>
        </>
    );
}

export function PropTrialWorkspace({ tab, context, onScenarioChange }) {
    return (
        <div className="mm-prop-tab-workspace" data-prop-screen={tab} data-profile="PROP_CHALLENGE">
            {tab === "OVERVIEW" && <>
                <section className="mm-prop-tab-status" aria-label="Free Trial protection summary">
                    <h2>PROTECTION SUMMARY</h2>
                    <Facts values={[
                        ["Configuration Status", context.configurationStatus],
                        ["Saved Locally", "NOT SAVED LOCALLY"],
                        ["Validated", "UNVERIFIABLE"],
                        ["Runtime Applied", runtimeAppliedLabel(context)],
                        ["Optional Protection", "OFF"],
                        ["Release Condition", null],
                        ["Restart Condition", null],
                    ]} />
                    <p>Trialの契約は未確認です。有料Challengeの保護値はここへコピーしません。</p>
                </section>
                <TrialHistory history={context.history} />
            </>}
            {tab === "CONFIGURATION" && <section className="mm-prop-tab-status" aria-label="Free Trial protection configuration">
                <h2>FREE TRIAL CONTRACT · UNVERIFIABLE</h2>
                <p>Trialの適用ルールと口座の紐付けを確認できていません。保護設定の算出・適用を保留しています。</p>
                <p>OPTIONAL PROTECTION · OFF ／ NOT RUNTIME APPLIED</p>
            </section>}
            {tab === "MONITORING" && <PropMonitoringEvidence context={context} />}
            {tab === "SIMULATION" && <PropScenarioPreview context={context} onScenarioChange={onScenarioChange} />}
            {tab === "ANALYSIS" && <PropAnalysisEvidence context={context} />}
        </div>
    );
}
