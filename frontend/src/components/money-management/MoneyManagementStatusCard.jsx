import MoneyManagementMasterControlStatusPanel from "./MoneyManagementMasterControlStatusPanel.jsx";
import { createMoneyManagementMasterStatusViewModel } from "../../features/money-management/view/moneyManagementMasterStatusViewModel.js";
import { createMoneyManagementViewModel } from "../../features/money-management/view/moneyManagementViewModel.js";
import { navigateTo } from "../../utils/appNavigation.js";

const shown = (value) => (
    value === null || value === undefined || value === ""
        ? "UNKNOWN"
        : String(value)
);

function StatusRow({ label, value }) {
    return (
        <div className="mm-dashboard-status-card__row">
            <dt>{label}</dt>
            <dd>{shown(value)}</dd>
        </div>
    );
}

export default function MoneyManagementStatusCard({
    accountContext = "NORMAL_TRADING",
    capitalStatus = null,
    displayState,
    mode = "dashboard",
    moneyManagement,
}) {
    // Untagged hook data is the existing NORMAL_TRADING contract. A non-normal
    // context must provide an explicitly matching authority adapter; otherwise
    // fail closed instead of projecting NORMAL settings into PROP.
    const contextScopedMoneyManagement = accountContext === "NORMAL_TRADING"
        ? moneyManagement
        : moneyManagement?.accountContext === accountContext
            ? moneyManagement
            : null;
    const resolvedDisplayState = displayState
        ?? createMoneyManagementViewModel(contextScopedMoneyManagement ?? {}).state;

    if (mode === "money-management") {
        return (
            <MoneyManagementMasterControlStatusPanel
                displayState={resolvedDisplayState}
                isProp={accountContext === "PROP"}
                moneyManagement={contextScopedMoneyManagement}
            />
        );
    }

    const configuration = contextScopedMoneyManagement?.configuration ?? null;
    const status = contextScopedMoneyManagement?.status ?? null;
    const viewModel = createMoneyManagementMasterStatusViewModel({
        accountContext,
        configuration,
        displayState: resolvedDisplayState,
        isProp: accountContext === "PROP",
        isReadOnlyPreview: true,
        status,
    });
    const navigate = () => navigateTo("/money-management#configuration");

    if (mode === "navigation") {
        return (
            <div className="mm-dashboard-status-card mm-dashboard-status-card--navigation" data-testid="dashboard-mm-navigation">
                <p>MMの設定・変更は MONEY MANAGEMENTタブで行います。</p>
                <dl>
                    <StatusRow label="MM MASTER" value={viewModel.masterControl} />
                    <StatusRow label="CONFIGURATION" value={viewModel.configurationStatus} />
                </dl>
                <button className="operation-prep-link" onClick={navigate} type="button">
                    MONEY MANAGEMENT 設定へ →
                </button>
            </div>
        );
    }

    const resolvedCapital = capitalStatus ?? viewModel.capitalStatus;
    const activeRules = viewModel.effectiveRules.length > 0
        ? viewModel.effectiveRules.join(", ")
        : viewModel.runtimeConnected
            ? "NONE"
            : "UNKNOWN";
    const blockReasons = viewModel.blockingReasons.length > 0
        ? viewModel.blockingReasons.join(", ")
        : viewModel.runtimeConnected
            ? "NONE"
            : "UNKNOWN";
    const compounding = configuration?.compoundingEnabled === true
        ? "ON"
        : configuration?.compoundingEnabled === false
            ? "OFF"
            : "UNKNOWN";

    return (
        <div className="mm-dashboard-status-card" data-account-context={accountContext} data-testid="dashboard-mm-status-card">
            <dl>
                <StatusRow label="MM MASTER" value={viewModel.masterControl} />
                <StatusRow label="CONFIGURATION" value={viewModel.configurationStatus} />
                <StatusRow label="EFFECTIVE" value={viewModel.effectiveAuthority} />
                <StatusRow label="RUNTIME" value={viewModel.runtimeStatus} />
                <StatusRow label="ACTIVE RULES" value={activeRules} />
                <StatusRow label="BLOCK REASONS" value={blockReasons} />
                <StatusRow label="AVAILABLE CAPITAL" value={resolvedCapital?.availableCapital} />
                <StatusRow label="CAPITAL BASIS" value={resolvedCapital?.capitalBasis} />
                <StatusRow label="RISK BUDGET" value={resolvedCapital?.riskBudget} />
                <StatusRow label="COMPOUNDING" value={compounding} />
            </dl>
            <p className="mm-dashboard-status-card__explanation" data-testid="dashboard-mm-explanation">
                {viewModel.autoExplanation}
            </p>
            <button className="operation-prep-link" onClick={navigate} type="button">
                MONEY MANAGEMENT 詳細へ →
            </button>
        </div>
    );
}
