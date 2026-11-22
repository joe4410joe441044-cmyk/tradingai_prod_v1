import { useState } from "react";
import MoneyManagementAnalysisWorkspace from "../components/money-management/MoneyManagementAnalysisWorkspace";
import MoneyManagementApplicationProjectionCard from "../components/money-management/MoneyManagementApplicationProjectionCard";
import MoneyManagementConfigurationWorkspace from "../components/money-management/MoneyManagementConfigurationWorkspace";
import MoneyManagementCurrentConfiguration from "../components/money-management/MoneyManagementCurrentConfiguration";
import MoneyManagementHeader from "../components/money-management/MoneyManagementHeader";
import MoneyManagementMonitoringWorkspace from "../components/money-management/MoneyManagementMonitoringWorkspace";
import MoneyManagementProfileSelector from "../components/money-management/MoneyManagementProfileSelector";
import MoneyManagementPropChallengeWorkspace from "../components/money-management/MoneyManagementPropChallengeWorkspace";
import MoneyManagementRiskVisualization from "../components/money-management/MoneyManagementRiskVisualization";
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
    Object.freeze({ id: "CONFIGURATION", label: "① CONFIGURATION", labelJa: "設定" }),
    Object.freeze({ id: "MONITORING", label: "② MONITORING", labelJa: "監視" }),
    Object.freeze({ id: "SIMULATION", label: "③ SIMULATION", labelJa: "試算" }),
    Object.freeze({ id: "ANALYSIS", label: "④ ANALYSIS & PROJECTION", labelJa: "分析・予測" }),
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
    const [tab, setTab] = useState("CONFIGURATION");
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
    const interaction =
        createMoneyManagementInteractionViewModel(moneyManagement);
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

            <MoneyManagementProfileSelector
                effectiveProfile={isProp ? "NOT_CONNECTED" : current.decisionAuthority === "CURRENT_EVALUATION" ? "NORMAL TRADING" : "UNKNOWN"}
                freshness={current.freshness}
                mode={moneyManagement.status?.mode ?? "UNKNOWN"}
                onChange={setProfile}
                profile={profile}
            />
            <MoneyManagementCurrentConfiguration
                model={current}
                onOpenConfiguration={() => setTab("CONFIGURATION")}
                onReset={moneyManagement.resetConfigurationDraft}
                onSave={moneyManagement.saveConfiguration}
                reconciliation={reconciliation}
            />
            {!isProp && <MoneyManagementRiskVisualization model={gauges} />}
            {isProp && (
                <div className="mm-prop-visualization-unavailable">
                    <h2>MM RISK VISUALIZATION</h2>
                    <p>
                        PROP Contract AuthorityはMM/Executionへ未接続です。
                        NORMAL MMのGaugeでPROPを説明しません。契約ルールの
                        VERIFIED_OFFICIAL化後にREAD-ONLYで接続します。
                    </p>
                </div>
            )}

            <nav aria-label="Money Management sections" className="mm-tabs">
                {TABS.map((entry) => (
                    <button
                        aria-pressed={tab === entry.id}
                        className={tab === entry.id ? "mm-tabs__button is-selected" : "mm-tabs__button"}
                        key={entry.id}
                        onClick={() => setTab(entry.id)}
                        type="button"
                    >
                        <strong>{entry.label}</strong>
                        <span>{entry.labelJa}</span>
                    </button>
                ))}
            </nav>

            <MoneyManagementApplicationProjectionCard
                model={applicationProjection}
                moneyManagement={moneyManagement}
            />

            <section className="mm-tab-panel" aria-label={`${tab} panel`}>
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
