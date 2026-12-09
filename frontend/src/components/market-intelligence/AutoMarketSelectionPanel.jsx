import { useState } from "react";

import AutoMarketSelectionCard from "../AutoMarketSelectionCard";
import { API } from "../../api/index.js";
import { authenticatedControlRequest } from "../../features/auth/operatorAuth.js";
import { deriveReselectBlocker } from "../../features/auto-market-selection/autoMarketSelectionModel.js";
import { useProviderMarketSelection } from "../../hooks/useProviderMarketSelection.js";
import { useMarketIntelligence } from "../../state/market-intelligence/MarketIntelligenceProvider.jsx";

export default function AutoMarketSelectionPanel() {
    const { autoMarketSelectionStatus, botStatus } = useMarketIntelligence();
    const selection = useProviderMarketSelection(autoMarketSelectionStatus);
    const [reselectBusy, setReselectBusy] = useState(false);
    const propReadOnly = selection.isProp;
    const blocker = propReadOnly
        ? { disabled: true, reason: "PROP_HISTORICAL_READ_ONLY" }
        : deriveReselectBlocker(botStatus);

    const handleReselect = async () => {
        if (propReadOnly || reselectBusy) return;
        setReselectBusy(true);
        try {
            await authenticatedControlRequest(API.paperAutoReselect(), { method: "POST" });
        } catch (error) {
            console.error("AMS RESELECT ERROR", error);
        } finally {
            setReselectBusy(false);
        }
    };

    return (
        <div className="mi-provider-market-selection" data-testid="provider-market-selection-panel">
            {propReadOnly && (
                <p className="mi-provider-market-selection__notice" data-testid="prop-selection-readonly-notice">
                    PROP HISTORICAL — SELECTION READ-ONLY / 履歴・選定は読み取り専用
                </p>
            )}
            <AutoMarketSelectionCard
                collapsible={true}
                accountContextLabel={selection.accountContextLabel}
                status={selection.status}
                onReselect={handleReselect}
                reselectDisabled={blocker.disabled}
                reselectReason={blocker.reason}
                reselectBusy={propReadOnly ? false : reselectBusy}
            />
        </div>
    );
}
