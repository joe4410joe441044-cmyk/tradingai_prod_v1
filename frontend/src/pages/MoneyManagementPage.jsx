import { useEffect, useRef, useState } from "react";
import { API } from "../api";
import MoneyManagementAnalysisWorkspace from "../components/money-management/MoneyManagementAnalysisWorkspace";
import MoneyManagementConfigurationWorkspace from "../components/money-management/MoneyManagementConfigurationWorkspace";
import MoneyManagementHeader from "../components/money-management/MoneyManagementHeader";
import MoneyManagementMasterControlStatusPanel from "../components/money-management/MoneyManagementMasterControlStatusPanel";
import MoneyManagementMonitoringWorkspace from "../components/money-management/MoneyManagementMonitoringWorkspace";
import MoneyManagementOverviewWorkspace from "../components/money-management/MoneyManagementOverviewWorkspace";
import MoneyManagementPriorityStatus from "../components/money-management/MoneyManagementPriorityStatus";
import { PropAccountScope, PropOverviewProtection, PropTrialWorkspace } from "../components/money-management/MoneyManagementPropIntegration.jsx";
import MoneyManagementPropTabWorkspace from "../components/money-management/MoneyManagementPropTabWorkspace";
import MoneyManagementProfileSelector from "../components/money-management/MoneyManagementProfileSelector";
import MoneyManagementSimulationWorkspace from "../components/money-management/MoneyManagementSimulationWorkspace";
import { initialViewAuthority, requireViewAuthority } from "../features/money-management/contracts/moneyManagementMonitoringContracts.js";
import { createMoneyManagementDesignReconciliationViewModel } from "../features/money-management/view/moneyManagementDesignReconciliationViewModel.js";
import { createMoneyManagementApplicationProjectionViewModel } from "../features/money-management/view/moneyManagementApplicationProjectionViewModel.js";
import { useMoneyManagementMonitoring } from "../features/money-management/hooks/useMoneyManagementMonitoring.js";
import { usePropIntegrationReads } from "../features/money-management/hooks/usePropIntegrationReads.js";
import { createPropIntegration, PROP_ACCOUNT_TYPES } from "../features/money-management/view/propIntegration.js";
import { usePropProtection } from "../features/money-management/hooks/usePropProtection.js";
import { createAccountSurvivalViewModel, createCurrentConfigurationViewModel, createRiskGaugeViewModel, MM_PROFILE, parseTradeSettingsRevision } from "../features/money-management/view/moneyManagementAuthorityViewModel.js";
import { createMoneyManagementInteractionViewModel, useMoneyManagement } from "../features/money-management";
import { createMoneyManagementViewModel } from "../features/money-management/view/moneyManagementViewModel";

const TRADE_SETTINGS_KEY = "tradingai.dashboard.savedTradeSettings.v1";
// Visible tab is ANALYSIS. The workspace remains ANALYSIS & PROJECTION.
const TABS = Object.freeze([
    Object.freeze({ id: "OVERVIEW", label: "① MM OVERVIEW", labelJa: "総合概要" }),
    Object.freeze({ id: "CONFIGURATION", label: "② CONFIGURATION", labelJa: "設定" }),
    Object.freeze({ id: "MONITORING", label: "③ MONITORING", labelJa: "監視" }),
    Object.freeze({ id: "SIMULATION", label: "④ SIMULATION", labelJa: "シミュレーション" }),
    Object.freeze({ id: "ANALYSIS", label: "⑤ ANALYSIS", labelJa: "分析" }),
]);

function readTradeSettingsRevision() {
    try {
        if (typeof window === "undefined") return null;
        return parseTradeSettingsRevision(window.localStorage.getItem(TRADE_SETTINGS_KEY));
    } catch { return null; }
}

export default function MoneyManagementPage() {
    // Configuration controls are draft-only until the operator explicitly
    // selects Save Configuration. Profile/tab/slider interaction must never
    // auto-persist or mutate Runtime authority.
    const moneyManagement = useMoneyManagement({ allowDraftPersistence: false });
    const [selection, setSelection] = useState(null);
    const [profile, setProfile] = useState(MM_PROFILE.NORMAL_TRADING);
    const [tab, setTab] = useState("OVERVIEW");
    // Read-only reconciliation of the reported (saved/bot) mode. When the MM
    // runtime is stopped the MM status endpoint returns mode=null, which used to
    // surface as a bare "MODE UNKNOWN" even though the bot reports PAPER. This
    // fetch is a GET only and never mutates runtime or settings.
    const [reportedBotMode, setReportedBotMode] = useState(null);
    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const response = await fetch(API.botStatus(), { headers: { Accept: "application/json" } });
                if (!response.ok) return;
                const body = await response.json();
                const mode = [body?.selectedMode, body?.savedMode, body?.executionMode]
                    .find((candidate) => candidate === "PAPER" || candidate === "LIVE") ?? null;
                if (!cancelled) setReportedBotMode(mode);
            } catch {
                // Unavailable read model stays UNKNOWN; no value is invented.
            }
        })();
        return () => { cancelled = true; };
    }, []);
    const propProtection = usePropProtection();
    const [propAccountType, setPropAccountType] = useState(PROP_ACCOUNT_TYPES.PAID);
    const [propScenarios, setPropScenarios] = useState({});
    const tabRefs = useRef([]);
    const [tradeSettingsRevision] = useState(readTradeSettingsRevision);
    const viewAuthority = selection ?? initialViewAuthority(moneyManagement.rawStatus?.mode);
    const monitoringEnabled = selection !== null || moneyManagement.rawStatus !== null || moneyManagement.statusError !== null || !moneyManagement.isInitialLoading;
    const monitoring = useMoneyManagementMonitoring(viewAuthority, monitoringEnabled);
    const viewModel = createMoneyManagementViewModel(moneyManagement);
    const interaction = createMoneyManagementInteractionViewModel(moneyManagement);
    const isProp = profile === MM_PROFILE.PROP_CHALLENGE;
    const isTrial = isProp && propAccountType === PROP_ACCOUNT_TYPES.TRIAL;
    const propReads = usePropIntegrationReads(isProp, isTrial);
    const contract = isProp ? propProtection.contract : null;
    const selectPropScenario = (scenario) => setPropScenarios((current) => ({ ...current, [propAccountType]: scenario }));
    const propContext = isProp ? createPropIntegration({
        accountType: propAccountType,
        paidContract: contract,
        protection: propProtection.protection,
        scenario: propScenarios[propAccountType] ?? "normal",
        configuration: {
            saved: propProtection.saved,
            dirty: propProtection.dirty,
            rulesChanged: propProtection.rulesChanged,
            validation: propProtection.protection?.validation,
        },
        ...propReads,
    }) : null;
    const refresh = async () => {
        const [runtimeResult] = await Promise.all([moneyManagement.refresh(), monitoring.refresh()]);
        return runtimeResult;
    };
    const current = createCurrentConfigurationViewModel({ profile, status: moneyManagement.status, configuration: moneyManagement.configuration, configurationDraft: moneyManagement.configurationDraft, draftStatus: interaction.configuration.draftStatus, displayState: viewModel.state, tradeSettingsRevision });
    const gauges = createRiskGaugeViewModel({ status: moneyManagement.status, configuration: moneyManagement.configuration, displayState: viewModel.state, profile });
    const survival = createAccountSurvivalViewModel({ status: moneyManagement.status, configuration: moneyManagement.configuration, displayState: viewModel.state, profile });
    const reconciliation = createMoneyManagementDesignReconciliationViewModel({ current, status: moneyManagement.status, configuration: moneyManagement.configuration, draft: moneyManagement.configurationDraft, interaction });
    const applicationProjection = createMoneyManagementApplicationProjectionViewModel({ current, status: moneyManagement.status, configuration: moneyManagement.configuration, draft: moneyManagement.configurationDraft, interaction });
    const selectTab = (nextTab, focus = false) => {
        setTab(nextTab);
        if (focus && typeof requestAnimationFrame === "function") requestAnimationFrame(() => tabRefs.current[TABS.findIndex((entry) => entry.id === nextTab)]?.focus());
    };
    const onTabKeyDown = (event, index) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const nextIndex = event.key === "Home" ? 0 : event.key === "End" ? TABS.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + TABS.length) % TABS.length;
        selectTab(TABS[nextIndex].id, true);
    };

    return (
        <main className="mi-page mm-page">
            <MoneyManagementHeader header={viewModel.header} onRefresh={refresh} refresh={interaction.refresh} />
            {viewModel.banner && viewModel.state !== "UNAVAILABLE" && <p className={["mm-page__state", `mm-page__state--${viewModel.state.toLowerCase()}`].join(" ")} role="status">{viewModel.banner}</p>}
            <MoneyManagementProfileSelector effectiveProfile={moneyManagement.rawStatus?.profile ?? moneyManagement.rawStatus?.accountContext ?? "UNKNOWN"} freshness={current.freshness} mode={moneyManagement.rawStatus?.mode ?? "UNKNOWN"} onChange={setProfile} profile={profile} />
            <MoneyManagementPriorityStatus configuration={moneyManagement.configuration} configurationFailed={Boolean(moneyManagement.configurationError)} current={current} profile={profile} reportedMode={moneyManagement.rawStatus?.mode ?? reportedBotMode} status={moneyManagement.status} />
            <details className="mm-master-disclosure">
                <summary>SAVED / EFFECTIVE / EXECUTED DETAILS（Authority詳細）</summary>
                <p className="mm-authority-legend">Authority Source、Configuration Revision、Runtime Connection、Saved / Effective Difference、Technical Blocker Code。重大な停止理由はControl Centerに残します。</p>
                <MoneyManagementMasterControlStatusPanel displayState={viewModel.state} isProp={isProp} moneyManagement={moneyManagement} />
            </details>
            {isProp && <div className="mm-prop-runtime-status" role="status">
                <dl>
                    <div>
                        <dt>PAPER保護</dt>
                        <dd data-paper-protection={propContext.paperProtectionStatus}>{propContext.paperProtectionStatus === "NOT_APPLIED" ? "未適用" : propContext.paperProtectionStatus === "ACTIVE" ? "適用中" : propContext.paperProtectionStatus === "STOPPED" ? "停止" : "未接続"}</dd>
                    </div>
                    <div>
                        <dt>Hyro接続</dt>
                        <dd data-hyro-connection={propContext.hyroConnectionStatus}>{propContext.hyroConnectionStatus === "UNVERIFIED" ? "未確認" : propContext.hyroConnectionStatus}</dd>
                    </div>
                    <div>
                        <dt>PROP LIVE保護</dt>
                        <dd data-prop-live-protection={propContext.propLiveProtectionStatus}>{propContext.propLiveProtectionStatus === "NOT_APPLIED" ? "未適用" : propContext.propLiveProtectionStatus}</dd>
                    </div>
                </dl>
                <details>
                    <summary>保護状態の読み方</summary>
                    <p>PAPER保護の表示はHyro接続を証明しません。Hyro接続はLIVE保護の適用を証明しません。表示値は {propContext.paperProtectionStatus} / {propContext.hyroConnectionStatus} / {propContext.propLiveProtectionStatus} です。</p>
                </details>
            </div>}
            {isProp && <PropAccountScope context={propContext} onChange={setPropAccountType} />}
            <nav aria-label="Money Management sections" className="mm-tabs" role="tablist">
                {TABS.map((entry, index) => <button aria-controls={`mm-panel-${entry.id.toLowerCase()}`} aria-selected={tab === entry.id} className={tab === entry.id ? "mm-tabs__button is-selected" : "mm-tabs__button"} data-tab={entry.id.toLowerCase()} id={`mm-tab-${entry.id.toLowerCase()}`} key={entry.id} onClick={() => selectTab(entry.id)} onKeyDown={(event) => onTabKeyDown(event, index)} ref={(node) => { tabRefs.current[index] = node; }} role="tab" tabIndex={tab === entry.id ? 0 : -1} type="button"><strong>{entry.label}</strong><span>（{entry.labelJa}）</span></button>)}
            </nav>
            <section aria-label={`${tab} panel`} aria-labelledby={`mm-tab-${tab.toLowerCase()}`} className="mm-tab-panel" id={`mm-panel-${tab.toLowerCase()}`} role="tabpanel">
                {isProp && tab === "OVERVIEW" && !isTrial && <PropOverviewProtection context={propContext} controller={propProtection} />}
                {isTrial && <PropTrialWorkspace tab={tab} context={propContext} onScenarioChange={selectPropScenario} />}
                {tab === "OVERVIEW" && !isTrial && <MoneyManagementOverviewWorkspace authority={propContext} propContract={contract} applicationProjection={applicationProjection} current={isProp ? { rootBlocker: "PROP_RUNTIME_NOT_CONNECTED", freshness: "UNKNOWN" } : current} gauges={gauges} isProp={isProp} moneyManagement={moneyManagement} monitoring={monitoring} onOpenAnalysis={() => selectTab("ANALYSIS")} onOpenConfiguration={() => selectTab("CONFIGURATION")} reconciliation={reconciliation} viewAuthority={viewAuthority} />}
                {isProp && tab !== "OVERVIEW" && !isTrial && <MoneyManagementPropTabWorkspace
                    contract={contract} propProtection={propProtection} survival={survival} tab={tab}
                    context={propContext} onScenarioChange={selectPropScenario} />}
                {!isProp && tab === "CONFIGURATION" && <MoneyManagementConfigurationWorkspace configuration={moneyManagement.configuration} draft={moneyManagement.configurationDraft} interaction={interaction} moneyManagement={moneyManagement} status={moneyManagement.status} survival={survival} />}
                {!isProp && tab === "MONITORING" && <MoneyManagementMonitoringWorkspace current={current} gauges={gauges} monitoring={monitoring} onSelect={(authority) => setSelection(requireViewAuthority(authority))} profile={profile} runtime={moneyManagement.status} viewAuthority={viewAuthority} viewModel={viewModel} />}
                {!isProp && tab === "SIMULATION" && <MoneyManagementSimulationWorkspace configuration={moneyManagement.configuration} viewModel={viewModel} />}
                {!isProp && tab === "ANALYSIS" && <MoneyManagementAnalysisWorkspace viewAuthority={viewAuthority} viewModel={viewModel} />}
            </section>
        </main>
    );
}
