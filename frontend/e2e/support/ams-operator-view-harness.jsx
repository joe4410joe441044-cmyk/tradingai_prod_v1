import React from "react";
import { createRoot } from "react-dom/client";

import AutoMarketSelectionCard from "../../src/components/AutoMarketSelectionCard.jsx";
import "../../src/App.css";
import "../../src/index.css";
import "../../src/styles/dashboard.css";
import "../../src/styles/market-intelligence.css";

// Canonical full-availability fixture. Mirrors the operator-view unit test's
// `criticalStatus` so the E2E harness exercises the complete operator view:
// selection control, essential primary values, ranked candidates and the three
// independent disclosures (capital / ranking / diagnostics).
const status = {
    selectionMode: "AUTO",
    activeSymbol: "XRPUSDTM",
    requestedSymbol: "MEWUSDT",
    topCandidate: {
        symbol: "DYMUSDT",
        score: "0.91", spreadScore: "0.8", liquidityScore: "0.7", activityScore: "0.6",
    },
    autoRuntime: {
        mode: "LIVE_READ_ONLY",
        runtimeState: "OBSERVING",
        status: "IDLE",
        cycleId: "ams-cycle-0123456789abcdef0123456789abcdef",
        lastCycleStatus: "COMPLETED_BLOCKED",
        lastCycleId: "ams-cycle-9",
        evaluatedAt: "2026-09-26 22:44:44",
        reasonCodes: ["MM_STALE", "ELIGIBILITY_STALE", "CAPITAL_INELIGIBLE"],
    },
    scanner: {
        status: "READY", universeCount: 120, evaluatedCount: 120,
        eligibleCount: 7, rejectedCount: 113, evaluatedAt: "2026-09-26 22:44:41",
    },
    ranking: { status: "RANKED_CANDIDATES_AVAILABLE", rankedCount: 7 },
    switch: {
        state: "IDLE", previousSymbol: "XRPUSDTM", proposedSymbol: "DYMUSDT",
        committedSymbol: "DYMUSDT", transactionId: "txn-0123456789abcdef", reasonCodes: [],
    },
    reasons: [],
    capitalEligibility: {
        status: "ELIGIBLE", availableCapital: "7.9184", riskBudget: "0.0396",
        remainingExposure: "0.0000", remainingPositionCapacity: "1",
        mmRegime: "CAPITAL_PROTECTION_STANDARD",
    },
    executionEligibility: {
        availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
        marketTopSymbol: "DYMUSDT", selectedSymbol: "DYMUSDT", fallbackApplied: false,
        marketEligibleCount: 7, marketRejectedCount: 113,
        executionEligibleCount: 1, executionRejectedCount: 6,
        capitalEligibleCount: 1, capitalRejectedCount: 6,
        equity: "7.9184", availableCapital: "7.9184", riskPercent: "0.5",
        riskBudget: "0.0396", effectiveLeverage: "1",
        selectedCandidate: {
            symbol: "DYMUSDT", minimumQuantity: "1", minimumOrderNotional: "0.6",
            estimatedLoss: "0.006", requiredMargin: "0.6", availableMargin: "7.9184",
            marginSufficient: true, riskBudgetSufficient: true, liquidityStatus: "SUFFICIENT",
            rejectionReason: null,
        },
        candidates: [
            { symbol: "DYMUSDT", rank: 1, marketEligible: true, executionEligible: true,
                eligibility: "ELIGIBLE", minimumQuantity: "1", minimumOrderNotional: "0.6",
                estimatedLoss: "0.006", requiredMargin: "0.6", marginSufficient: true,
                riskBudgetSufficient: true, liquidityStatus: "SUFFICIENT", rejectionReason: null },
            { symbol: "ETHUSDT", rank: 2, marketEligible: true, executionEligible: false,
                minimumOrderNotional: "60", requiredMargin: "60", liquidityStatus: "SUFFICIENT",
                rejectionReason: "MINIMUM_NOTIONAL_EXCEEDS_CAPITAL" },
        ],
        reasonCodes: [], orderAuthority: false,
    },
    freshness: { universe: "FRESH", scanner: "FRESH", ranking: "FRESH", mm: "FRESH" },
};

createRoot(document.getElementById("root")).render(
    <div className="dashboard" style={{ width: "100%", minHeight: "100vh", padding: 16, background: "#070b11", boxSizing: "border-box" }}>
        <AutoMarketSelectionCard collapsible={true} status={status} onReselect={() => {}} />
    </div>,
);
