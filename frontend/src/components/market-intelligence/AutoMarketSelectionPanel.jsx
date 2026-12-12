import { useState } from "react";

import AutoMarketSelectionCard from "../AutoMarketSelectionCard";
import PropMarketAnalysisUnavailable from "./PropMarketAnalysisUnavailable";
import ProviderScopeNotice from "./ProviderScopeNotice";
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

    // R1-03/R1-10/R1-11: the provider scope notice and the PROP market-evidence
    // notice describe the SAME resolved account context as the card.  They are
    // rendered from this one selection resolution so no second account/provider
    // lookup — and no second snapshot fetch — can disagree with the card.
    const propAccountContext = selection.status?.providerContext || selection.status?.providerSelection?.accountContext || null;
    const executionVenue = propAccountContext?.executionVenue
        || selection.status?.providerSelection?.executionVenue
        || "HYRO_MCP";
    const officialUniverseStatus = selection.status?.providerSelection?.universeStatus
        || selection.status?.providerUniverse?.officialUniverseStatus
        || "UNKNOWN";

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
                <ProviderScopeNotice
                    providerLabel={selection.providerLabel}
                    accountContextLabel={selection.accountContextLabel}
                />
            )}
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
            {propReadOnly && (
                <PropMarketAnalysisUnavailable
                    providerLabel={selection.providerLabel}
                    executionVenue={executionVenue}
                    officialUniverseStatus={officialUniverseStatus}
                    orderAuthority={selection.status?.executionEligibility?.orderAuthority === true}
                />
            )}
        </div>
    );
}
