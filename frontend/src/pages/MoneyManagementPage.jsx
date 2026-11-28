import { useRef, useState } from "react";
import MoneyManagementAnalysisWorkspace from "../components/money-management/MoneyManagementAnalysisWorkspace";
import MoneyManagementConfigurationWorkspace from "../components/money-management/MoneyManagementConfigurationWorkspace";
import MoneyManagementHeader from "../components/money-management/MoneyManagementHeader";
import MoneyManagementMasterControlStatusPanel from "../components/money-management/MoneyManagementMasterControlStatusPanel";
import MoneyManagementMonitoringWorkspace from "../components/money-management/MoneyManagementMonitoringWorkspace";
import MoneyManagementOverviewWorkspace from "../components/money-management/MoneyManagementOverviewWorkspace";
import MoneyManagementProfileSelector from "../components/money-management/MoneyManagementProfileSelector";
import MoneyManagementPropChallengeWorkspace from "../components/money-management/MoneyManagementPropChallengeWorkspace";
import MoneyManagementSimulationWorkspace from "../components/money-management/MoneyManagementSimulationWorkspace";
import { initialViewAuthority, requireViewAuthority } from "../features/money-management/contracts/moneyManagementMonitoringContracts.js";
import { createMoneyManagementDesignReconciliationViewModel } from "../features/money-management/view/moneyManagementDesignReconciliationViewModel.js";
import { createMoneyManagementApplicationProjectionViewModel } from "../features/money-management/view/moneyManagementApplicationProjectionViewModel.js";
import { useMoneyManagementMonitoring } from "../features/money-management/hooks/useMoneyManagementMonitoring.js";
import {
    createAccountSurvivalViewModel,
    createCurrentConfigurationViewModel,
    createRiskGaugeViewModel,
    MM_PROFILE,
    parseTradeSettingsRevision,
} from "../features/money-management/view/moneyManagementAuthorityViewModel.js";
import {
    createMoneyManagementInteractionViewModel,
    useMoneyManagement,
} from "../features/money-management";
import {
    createMoneyManagementViewModel,
} from "../features/money-management/view/moneyManagementViewModel";

const TRADE_SETTINGS_KEY = "tradingai.dashboard.savedTradeSettings.v1";

const TABS = Object.freeze([
    Object.freeze({ id: "OVERVIEW", label: "① MM OVERVIEW", labelJa: "MM総合状況" }),
    Object.freeze({ id: "CONFIGURATION", label: "② CONFIGURATION", labelJa: "設定" }),
    Object.freeze({ id: "MONITORING", label: "③ MONITORING", labelJa: "監視" }),
    Object.freeze({ id: "SIMULATION", label: "④ SIMULATION", labelJa: "シミュレーション" }),
    Object.freeze({ id: "ANALYSIS", label: "⑤ ANALYSIS & PROJECTION", labelJa: "分析・予測" }),
]);

function readTradeSettingsRevision() {
    try {
        if (typeof window === "undefined") return null;
        return parseTradeSettingsRevision(
            window.localStorage.getItem(TRADE_SETTINGS_KEY),
        );
    } catch {
        return null;
    }
}

export default function MoneyManagementPage() {
    const moneyManagement = useMoneyManagement();
    const [selection, setSelection] = useState(null);
    const [profile, setProfile] = useState(MM_PROFILE.NORMAL_TRADING);
    const [tab, setTab] = useState("OVERVIEW");
    const tabRefs = useRef([]);
    const [tradeSettingsRevision] = useState(readTradeSettingsRevision);
    const viewAuthority = selection ?? initialViewAuthority(moneyManagement.rawStatus?.mode);
    const monitoringEnabled = selection !== null
        || moneyManagement.rawStatus !== null
        || moneyManagement.statusError !== null
        || !moneyManagement.isInitialLoading;
    const monitoring = useMoneyManagementMonitoring(viewAuthority, monitoringEnabled);
    const selectView = (authority) => setSelection(requireViewAuthority(authority));
    const refresh = async () => {
        const [runtimeResult] = await Promise.all([moneyManagement.refresh(), monitoring.refresh()]);
        return runtimeResult;
    };
    const viewModel = createMoneyManagementViewModel(moneyManagement);
    const interaction = createMoneyManagementInteractionViewModel(moneyManagement);
    const current = createCurrentConfigurationViewModel({
        profile,
        status: moneyManagement.status,
        configuration: moneyManagement.configuration,
        configurationDraft: moneyManagement.configurationDraft,
        draftStatus: interaction.configuration.draftStatus,
        displayState: viewModel.state,
        tradeSettingsRevision,
    });
    const gauges = createRiskGaugeViewModel({
        status: moneyManagement.status,
        configuration: moneyManagement.configuration,
        displayState: viewModel.state,
        profile,
    });
    const survival = createAccountSurvivalViewModel({
        status: moneyManagement.status,
        configuration: moneyManagement.configuration,
        displayState: viewModel.state,
        profile,
    });
    const reconciliation = createMoneyManagementDesignReconciliationViewModel({
        current,
        status: moneyManagement.status,
        configuration: moneyManagement.configuration,
        draft: moneyManagement.configurationDraft,
        interaction,
    });
    const applicationProjection = createMoneyManagementApplicationProjectionViewModel({
        current,
        status: moneyManagement.status,
        configuration: moneyManagement.configuration,
        draft: moneyManagement.configurationDraft,
        interaction,
    });
    const isProp = profile === MM_PROFILE.PROP_CHALLENGE;
    const selectTab = (nextTab, focus = false) => {
        setTab(nextTab);
        if (focus && typeof requestAnimationFrame === "function") {
            requestAnimationFrame(() => tabRefs.current[TABS.findIndex((entry) => entry.id === nextTab)]?.focus());
        }
    };
    const onTabKeyDown = (event, index) => {
        if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
        event.preventDefault();
        const nextIndex = event.key === "Home"
            ? 0
            : event.key === "End"
                ? TABS.length - 1
                : (index + (event.key === "ArrowRight" ? 1 : -1) + TABS.length) % TABS.length;
        selectTab(TABS[nextIndex].id, true);
    };

    return (
        <main className="mi-page mm-page">
            <MoneyManagementHeader
                header={viewModel.header}
                onRefresh={refresh}
                refresh={interaction.refresh}
            />

            {viewModel.banner && viewModel.state !== "UNAVAILABLE" && (
                <p
                    className={[
                        "mm-page__state",
                        `mm-page__state--${viewModel.state.toLowerCase()}`,
                    ].join(" ")}
                    role="status"
                >
                    {viewModel.banner}
                </p>
            )}

            <MoneyManagementMasterControlStatusPanel
                displayState={viewModel.state}
                isProp={isProp}
                moneyManagement={moneyManagement}
            />

            <nav aria-label="Money Management sections" className="mm-tabs" role="tablist">
                {TABS.map((entry, index) => (
                    <button
                        aria-controls={`mm-panel-${entry.id.toLowerCase()}`}
                        aria-selected={tab === entry.id}
                        className={tab === entry.id ? "mm-tabs__button is-selected" : "mm-tabs__button"}
                        data-tab={entry.id.toLowerCase()}
                        id={`mm-tab-${entry.id.toLowerCase()}`}
                        key={entry.id}
                        onClick={() => selectTab(entry.id)}
                        onKeyDown={(event) => onTabKeyDown(event, index)}
                        ref={(node) => { tabRefs.current[index] = node; }}
                        role="tab"
                        tabIndex={tab === entry.id ? 0 : -1}
                        type="button"
                    >
                        <strong>{entry.label}</strong>
                        <span>（{entry.labelJa}）</span>
                    </button>
                ))}
            </nav>

            <MoneyManagementProfileSelector
                effectiveProfile={isProp ? "NOT_CONNECTED" : current.decisionAuthority === "CURRENT_EVALUATION" ? "NORMAL TRADING" : "UNKNOWN"}
                freshness={current.freshness}
                mode={moneyManagement.status?.mode ?? "UNKNOWN"}
                onChange={setProfile}
                profile={profile}
            />

            <section
                aria-label={`${tab} panel`}
                aria-labelledby={`mm-tab-${tab.toLowerCase()}`}
                className="mm-tab-panel"
                id={`mm-panel-${tab.toLowerCase()}`}
                role="tabpanel"
            >
                {tab === "OVERVIEW" && (
                    <MoneyManagementOverviewWorkspace
                        applicationProjection={applicationProjection}
                        current={current}
                        gauges={gauges}
                        isProp={isProp}
                        moneyManagement={moneyManagement}
                        onOpenAnalysis={() => selectTab("ANALYSIS")}
                        onOpenConfiguration={() => selectTab("CONFIGURATION")}
                        reconciliation={reconciliation}
                    />
                )}
                {tab === "CONFIGURATION" && !isProp && (
                    <MoneyManagementConfigurationWorkspace
                        configuration={moneyManagement.configuration}
                        draft={moneyManagement.configurationDraft}
                        interaction={interaction}
                        moneyManagement={moneyManagement}
                        status={moneyManagement.status}
                        survival={survival}
                    />
                )}
                {tab === "CONFIGURATION" && isProp && (
                    <MoneyManagementPropChallengeWorkspace survival={survival} />
                )}
                {tab === "MONITORING" && (
                    <MoneyManagementMonitoringWorkspace
                        current={current}
                        gauges={gauges}
                        monitoring={monitoring}
                        onSelect={selectView}
                        profile={profile}
                        runtime={moneyManagement.status}
                        viewAuthority={viewAuthority}
                        viewModel={viewModel}
                    />
                )}
                {tab === "SIMULATION" && (
                    <MoneyManagementSimulationWorkspace
                        configuration={moneyManagement.configuration}
                        viewModel={viewModel}
                    />
                )}
                {tab === "ANALYSIS" && (
                    <MoneyManagementAnalysisWorkspace
                        viewAuthority={viewAuthority}
                        viewModel={viewModel}
                    />
                )}
            </section>
        </main>
    );
}
