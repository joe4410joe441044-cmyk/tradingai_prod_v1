import assert from "node:assert/strict";
import test from "node:test";

import {
    buildAutoMarketSelectionModel,
    buildAutoMarketSelectionReasons,
    buildNearbyCandidates,
    deriveReselectBlocker,
    deriveReselectControl,
    displayAmsValue,
    summarizeRejections,
} from "./autoMarketSelectionModel.js";

test("active symbol never falls back to requested symbol or top candidate", () => {
    const status = { selectionMode: "MANUAL", activeSymbol: "ETHUSDT",
        requestedSymbol: "SOLUSDT", topCandidate: { symbol: "BTCUSDT" } };
    const first = buildAutoMarketSelectionModel(status, "XRPUSDT");
    assert.equal(first.activeSymbol, "ETHUSDT");
    assert.equal(first.requestedSymbol, "XRPUSDT");
    assert.equal(first.topCandidate.symbol, "BTCUSDT");
    const missing = buildAutoMarketSelectionModel({ ...status, activeSymbol: null }, "XRPUSDT");
    assert.equal(missing.activeSymbol, null);
});

test("API unavailable and null values render without fake zero", () => {
    const model = buildAutoMarketSelectionModel(null, "BTCUSDT");
    assert.equal(model.availability, "UNAVAILABLE");
    assert.equal(model.scanner.status, "UNAVAILABLE");
    assert.equal(displayAmsValue(null), "—");
    assert.equal(displayAmsValue(0), "0");
});

test("failed, stale, no-eligible and no-rankable states remain intact", () => {
    const status = { scanner: { status: "NO_ELIGIBLE_MARKET" },
        ranking: { status: "NO_RANKABLE_MARKET" }, switch: { state: "FAILED" },
        freshness: { scanner: "STALE" } };
    const model = buildAutoMarketSelectionModel(status);
    assert.equal(model.scanner.status, "NO_ELIGIBLE_MARKET");
    assert.equal(model.ranking.status, "NO_RANKABLE_MARKET");
    assert.equal(model.switch.state, "FAILED");
    assert.equal(model.freshness.scanner, "STALE");
});

test("historical last-cycle reasons never leak into current snapshot reasons", () => {
    const model = buildAutoMarketSelectionModel({
        activeSymbol: "XRPUSDTM",
        topCandidate: { symbol: "ETHUSDT" },
        autoRuntime: {
            mode: "AUTO_PAPER", runtimeState: "OBSERVING", status: "IDLE", cycleId: null,
            lastCycleStatus: "COMPLETED_BLOCKED", lastCycleId: "ams-cycle-9",
            reasonCodes: ["MM_STALE", "ELIGIBILITY_STALE", "CAPITAL_INELIGIBLE"],
        },
        switch: { state: "IDLE", reasonCodes: [] },
        reasons: [],
        capitalEligibility: { status: "ELIGIBLE", mmRegime: "FRESH" },
        freshness: { mm: "FRESH" },
    });
    const reasons = buildAutoMarketSelectionReasons(model);
    assert.deepEqual(reasons.historical, ["MM_STALE", "ELIGIBILITY_STALE", "CAPITAL_INELIGIBLE"]);
    assert.deepEqual(reasons.current, []);
    assert.equal(model.autoRuntime.lastCycleStatus, "COMPLETED_BLOCKED");
    assert.equal(model.autoRuntime.lastCycleId, "ams-cycle-9");
    // current snapshot semantics are untouched by historical reasons
    assert.equal(model.capitalEligibility.status, "ELIGIBLE");
    assert.equal(model.freshness.mm, "FRESH");
});

test("current switch and snapshot reasons stay distinct from historical reasons", () => {
    const model = buildAutoMarketSelectionModel({
        autoRuntime: { status: "IDLE", reasonCodes: ["MM_STALE"] },
        switch: { state: "IDLE", reasonCodes: ["POSITION_NOT_FLAT"] },
        reasons: ["NO_ELIGIBLE_MARKET", "POSITION_NOT_FLAT"],
    });
    const reasons = buildAutoMarketSelectionReasons(model);
    assert.deepEqual(reasons.historical, ["MM_STALE"]);
    assert.deepEqual(reasons.current, ["POSITION_NOT_FLAT", "NO_ELIGIBLE_MARKET"]);
});

test("missing last-cycle payload stays explicit instead of inferred", () => {
    const model = buildAutoMarketSelectionModel({ activeSymbol: "BTCUSDT" });
    assert.equal(model.autoRuntime.lastCycleStatus, null);
    assert.equal(model.autoRuntime.lastCycleId, null);
});

test("active symbol and top candidate preview keep separate authority", () => {
    const model = buildAutoMarketSelectionModel({
        selectionMode: "AUTO", activeSymbol: "XRPUSDTM",
        requestedSymbol: "SOLUSDT", topCandidate: { symbol: "ETHUSDT" },
    });
    assert.equal(model.activeSymbol, "XRPUSDTM");
    assert.equal(model.requestedSymbol, "SOLUSDT");
    assert.equal(model.topCandidate.symbol, "ETHUSDT");
    assert.notEqual(model.activeSymbol, model.topCandidate.symbol);
});

test("model is read-only and contains no action surface", () => {
    const model = buildAutoMarketSelectionModel({ activeSymbol: "BTCUSDT" });
    assert.equal(model.commitActiveSymbol, undefined);
    assert.equal(model.createOrder, undefined);
    assert.equal(model.enableLive, undefined);
});

test("AUTO Paper cycle status remains visible without an action surface", () => {
    const model = buildAutoMarketSelectionModel({
        autoRuntime: { mode: "AUTO_PAPER", runtimeState: "READY", status: "SWITCH_BLOCKED",
            cycleId: "ams-4a-cycle", evaluatedAt: "2026-08-09T03:00:00Z",
            reasonCodes: ["POSITION_NOT_FLAT"] },
    });
    assert.equal(model.autoRuntime.mode, "AUTO_PAPER");
    assert.equal(model.autoRuntime.runtimeState, "READY");
    assert.equal(model.autoRuntime.status, "SWITCH_BLOCKED");
    assert.deepEqual(model.autoRuntime.reasonCodes, ["POSITION_NOT_FLAT"]);
    assert.equal(model.startAuto, undefined);
});

test("reselect control requires AUTO mode with an active symbol", () => {
    assert.deepEqual(deriveReselectControl(null), { disabled: true, reason: "SELECTION_UNAVAILABLE" });
    assert.deepEqual(
        deriveReselectControl({ selectionMode: "MANUAL", activeSymbol: "ETHUSDT" }),
        { disabled: true, reason: "NOT_AUTO_MODE" },
    );
    assert.deepEqual(
        deriveReselectControl({ selectionMode: "AUTO", activeSymbol: null }),
        { disabled: true, reason: "NO_ACTIVE_SYMBOL" },
    );
    assert.deepEqual(
        deriveReselectControl({ selectionMode: "AUTO", activeSymbol: "ETHUSDT", switch: { state: "IDLE" } }),
        { disabled: false, reason: null },
    );
});

test("R1-10 a PROP read-only account states the structural reason, not a generic one", () => {
    assert.deepEqual(
        deriveReselectControl(
            { availability: "UNAVAILABLE", selectionMode: "UNAVAILABLE", activeSymbol: null },
            { disabled: true, reason: "PROP_HISTORICAL_READ_ONLY" },
        ),
        { disabled: true, reason: "PROP_HISTORICAL_READ_ONLY" },
    );
    // The override never widens availability for an ordinary account.
    assert.deepEqual(
        deriveReselectControl(null, { disabled: false, reason: null }),
        { disabled: true, reason: "SELECTION_UNAVAILABLE" },
    );
});

test("reselect control blocks during an in-flight switch and honors overrides", () => {
    assert.deepEqual(
        deriveReselectControl({
            selectionMode: "AUTO", activeSymbol: "ETHUSDT",
            switch: { state: "COMMITTING" },
        }),
        { disabled: true, reason: "RESELECT_IN_PROGRESS" },
    );
    assert.deepEqual(
        deriveReselectControl(
            { selectionMode: "AUTO", activeSymbol: "ETHUSDT", switch: { state: "IDLE" } },
            { disabled: true, reason: "POSITION_OPEN" },
        ),
        { disabled: true, reason: "POSITION_OPEN" },
    );
});

test("reselect blocker surfaces position, pending order, and emergency boundaries", () => {
    assert.deepEqual(deriveReselectBlocker({}), { disabled: false, reason: null });
    assert.deepEqual(deriveReselectBlocker({ position_active: true }),
        { disabled: true, reason: "POSITION_OPEN" });
    assert.deepEqual(deriveReselectBlocker({ position: "LONG" }),
        { disabled: true, reason: "POSITION_OPEN" });
    assert.deepEqual(deriveReselectBlocker({ pendingOrder: true }),
        { disabled: true, reason: "PENDING_ORDER" });
    assert.deepEqual(deriveReselectBlocker({ emergencyStop: true }),
        { disabled: true, reason: "EMERGENCY_ACTIVE" });
    assert.deepEqual(deriveReselectBlocker({ emergencyLocked: true }),
        { disabled: true, reason: "EMERGENCY_ACTIVE" });
    assert.deepEqual(deriveReselectBlocker({ emergencyState: "LOCKED" }),
        { disabled: true, reason: "EMERGENCY_ACTIVE" });
    assert.deepEqual(deriveReselectBlocker({ position_active: false, pendingOrder: false }),
        { disabled: false, reason: null });
});

test("capital-aware execution eligibility is passed through with explicit defaults", () => {
    const status = {
        activeSymbol: "BTCUSDT",
        capitalEligibility: { status: "ELIGIBLE", availableCapital: "500" },
        executionEligibility: {
            availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
            marketTopSymbol: "BTCUSDT", selectedSymbol: "ETHUSDT", fallbackApplied: true,
            marketEligibleCount: 3, marketRejectedCount: 1,
            executionEligibleCount: 2, executionRejectedCount: 2,
            capitalEligibleCount: 2, capitalRejectedCount: 2,
            equity: "500", riskPercent: "0.5", riskBudget: "2.5",
            selectedCandidate: { symbol: "ETHUSDT", minimumQuantity: "1", estimatedLoss: "0.6", requiredMargin: "60" },
            candidates: [{ symbol: "BTCUSDT", executionEligible: false }],
            reasonCodes: ["CAPITAL_AUTHORITY_STALE"], orderAuthority: false,
        },
    };
    const model = buildAutoMarketSelectionModel(status);
    assert.equal(model.executionEligibility.status, "ELIGIBLE");
    assert.equal(model.executionEligibility.marketStatus, "ELIGIBLE");
    assert.equal(model.executionEligibility.selectedSymbol, "ETHUSDT");
    assert.equal(model.executionEligibility.fallbackApplied, true);
    assert.equal(model.executionEligibility.capitalEligibleCount, 2);
    assert.equal(model.executionEligibility.selectedCandidate.minimumQuantity, "1");
    assert.equal(model.executionEligibility.orderAuthority, false);

    const unavailable = buildAutoMarketSelectionModel(null);
    assert.equal(unavailable.executionEligibility.status, "UNAVAILABLE");
    assert.equal(unavailable.executionEligibility.orderAuthority, false);
    assert.deepEqual(unavailable.executionEligibility.candidates, []);
});

test("execution reason codes appear in current reasons, not historical", () => {
    const model = buildAutoMarketSelectionModel({
        autoRuntime: { reasonCodes: ["MM_STALE"] },
        executionEligibility: { reasonCodes: ["CAPITAL_AUTHORITY_STALE"] },
        switch: { reasonCodes: [] }, reasons: [],
    });
    const reasons = buildAutoMarketSelectionReasons(model);
    assert.deepEqual(reasons.historical, ["MM_STALE"]);
    assert.deepEqual(reasons.current, ["CAPITAL_AUTHORITY_STALE"]);
});

test("missing execution counts stay null and are never coerced to zero", () => {
    const model = buildAutoMarketSelectionModel({
        executionEligibility: {
            availability: "UNAVAILABLE", status: "UNAVAILABLE",
            marketEligibleCount: 0, marketRejectedCount: 0,
            executionEligibleCount: 0, executionRejectedCount: 0,
            capitalEligibleCount: 0, capitalRejectedCount: 0,
            candidates: [], candidateListStatus: "UNAVAILABLE",
        },
    });
    const execution = model.executionEligibility;
    assert.equal(execution.countsAvailable, false);
    assert.equal(execution.marketEligibleCount, null);
    assert.equal(execution.marketRejectedCount, null);
    assert.equal(execution.executionEligibleCount, null);
    assert.equal(execution.capitalEligibleCount, null);
    assert.equal(execution.fallbackApplied, null);
    assert.equal(execution.candidateListStatus, "UNAVAILABLE");
});

test("a completed evaluation preserves actual zero counts and scope", () => {
    const model = buildAutoMarketSelectionModel({
        executionEligibility: {
            availability: "AVAILABLE", status: "NO_EXECUTABLE_SYMBOL",
            countsAvailable: true, candidateListStatus: "EMPTY",
            marketEligibleCount: 0, marketRejectedCount: 4,
            executionEligibleCount: 0, executionRejectedCount: 4,
            capitalEligibleCount: 0, capitalRejectedCount: 4,
            evaluatedCount: 4, zeroEvaluated: false,
            candidates: [], evaluationScope: { accountContext: "PAPER" },
        },
    });
    const execution = model.executionEligibility;
    assert.equal(execution.countsAvailable, true);
    assert.equal(execution.marketEligibleCount, 0);
    assert.equal(execution.marketRejectedCount, 4);
    assert.equal(execution.executionEligibleCount, 0);
    assert.equal(execution.capitalEligibleCount, 0);
    assert.equal(execution.candidateListStatus, "EMPTY");
    assert.equal(execution.evaluationScope.accountContext, "PAPER");
    assert.equal(model.evaluationScope.accountContext, "PAPER");
});

test("a completed zero-universe evaluation is distinct from missing evidence", () => {
    const model = buildAutoMarketSelectionModel({
        executionEligibility: {
            availability: "AVAILABLE", status: "NO_ELIGIBLE_MARKET",
            countsAvailable: true, evaluatedCount: 0, zeroEvaluated: true,
            marketEligibleCount: 0, marketRejectedCount: 0,
            candidates: [], candidateListStatus: "EMPTY",
        },
    });
    assert.equal(model.executionEligibility.zeroEvaluated, true);
    assert.equal(model.executionEligibility.evaluatedCount, 0);
    assert.equal(model.executionEligibility.marketEligibleCount, 0);
    assert.equal(model.executionEligibility.candidateListStatus, "EMPTY");
});

// ---------------------------------------------------------------------------
// Work FF-03-R1 — evidence projection additions
// ---------------------------------------------------------------------------

test("the Japanese summary is projected as the primary explanation sentence", () => {
    const model = buildAutoMarketSelectionModel({
        selectionExplanation: {
            subject: "TOP_CANDIDATE_PREVIEW",
            summary: "BTCUSDT is the highest ranked candidate",
            summaryJa: "市場ランキング1位の候補は BTCUSDT です。",
            blockingReasonCodes: ["ACCOUNT_IDENTITY_UNAVAILABLE"],
        },
    });
    assert.equal(model.selectionExplanation.summaryJa, "市場ランキング1位の候補は BTCUSDT です。");
    assert.deepEqual(model.selectionExplanation.blockingReasonCodes,
        ["ACCOUNT_IDENTITY_UNAVAILABLE"]);
    assert.equal(model.selectionExplanation.summary,
        "BTCUSDT is the highest ranked candidate");
});

test("a nested levels.summaryJa is still projected (contract compatibility)", () => {
    const model = buildAutoMarketSelectionModel({
        selectionExplanation: { levels: { summaryJa: "選定理由の日本語文です。" } },
    });
    assert.equal(model.selectionExplanation.summaryJa, "選定理由の日本語文です。");
});

test("comparison rows keep reference and committed roles distinct", () => {
    const model = buildAutoMarketSelectionModel({
        candidateComparison: {
            anchorSymbol: "BTCUSDT",
            anchorRole: "PREVIEW_CANDIDATE",
            rows: [
                { symbol: "BTCUSDT", rank: 1, rankingScore: "0.91", isReference: true,
                  isCommitted: false, selectionStatus: "EXECUTION_ELIGIBLE" },
                { symbol: "ETHUSDT", rank: 2, rankingScore: "0.90", isReference: false,
                  isCommitted: false, selectionStatus: "EXECUTION_INELIGIBLE" },
            ],
        },
    });
    const rows = model.candidateComparison.rows;
    assert.equal(rows[0].isReference, true);
    assert.equal(rows[0].isCommitted, false);
    // A preview candidate is never labelled as a committed selection.
    assert.notEqual(rows[0].selectionStatus, "SELECTED");
    assert.equal(rows[1].isReference, false);
});

test("similar markets carry their feature provenance and gaps", () => {
    const model = buildAutoMarketSelectionModel({
        candidateComparison: {
            anchorSymbol: "BTCUSDT",
            similarMarkets: {
                status: "UNAVAILABLE",
                method: "RANKING_FEATURE_VECTOR_V1",
                observations: 0,
                minimumObservations: 5,
                featureNames: [],
                missingFeatures: ["spreadScore"],
                normalization: "MIN_MAX_WITHIN_CYCLE_0_1",
                reasonCodes: ["SIMILARITY_ANCHOR_FEATURES_INCOMPLETE"],
            },
        },
    });
    const similar = model.candidateComparison.similarMarkets;
    assert.deepEqual(similar.missingFeatures, ["spreadScore"]);
    assert.equal(similar.normalization, "MIN_MAX_WITHIN_CYCLE_0_1");
    assert.equal(similar.observations, 0);
    assert.ok(similar.reasonCodes.includes("SIMILARITY_ANCHOR_FEATURES_INCOMPLETE"));
});

test("nearby candidates are the reference plus at most four neighbours", () => {
    const rows = Array.from({ length: 12 }, (_, index) => ({
        symbol: `S${index}USDT`,
        rank: index + 1,
        rankingScore: `0.${90 - index}`,
        selectionStatus: index === 0 ? "EXECUTION_ELIGIBLE" : "EXECUTION_INELIGIBLE",
        reasonCodes: index === 1 ? ["MIN_NOTIONAL_UNMET"] : [],
    }));
    const model = buildAutoMarketSelectionModel({
        candidateComparison: { anchorSymbol: "S0USDT", rows },
    });
    const nearby = buildNearbyCandidates(model.candidateComparison);
    assert.equal(nearby.reference.symbol, "S0USDT");
    // Reference plus up to four neighbours — never the whole rejected universe.
    assert.equal(nearby.neighbours.length, 4);
    assert.deepEqual(nearby.neighbours.map((row) => row.symbol),
        ["S1USDT", "S2USDT", "S3USDT", "S4USDT"]);
    assert.equal(nearby.total, 12);
    assert.equal(nearby.truncated, false);
});

test("rejection summaries count codes instead of listing every instrument", () => {
    const model = buildAutoMarketSelectionModel({
        candidateComparison: {
            anchorSymbol: "BTCUSDT",
            rows: [
                { symbol: "BTCUSDT", rank: 1, selectionStatus: "EXECUTION_ELIGIBLE" },
                { symbol: "AUSDT", rank: 2, selectionStatus: "EXECUTION_INELIGIBLE",
                  reasonCodes: ["MIN_NOTIONAL_UNMET"] },
                { symbol: "BUSDT", rank: 3, selectionStatus: "EXECUTION_INELIGIBLE",
                  reasonCodes: ["MIN_NOTIONAL_UNMET"] },
                { symbol: "CUSDT", rank: 4, selectionStatus: "EXECUTION_INELIGIBLE",
                  reasonCodes: ["LIQUIDITY_INSUFFICIENT"] },
            ],
        },
        executionEligibility: {
            availability: "AVAILABLE", status: "NO_EXECUTABLE_SYMBOL",
            marketRejectedCount: 3,
        },
    });
    const summary = summarizeRejections(model);
    assert.equal(summary.total, 3);
    assert.equal(summary.visible, 3);
    const byCode = Object.fromEntries(summary.reasonSummary.map((item) => [item.code, item.count]));
    assert.equal(byCode.MIN_NOTIONAL_UNMET, 2);
    assert.equal(byCode.LIQUIDITY_INSUFFICIENT, 1);
});

// ---------------------------------------------------------------------------
// Work FF-03-R1 — evidence normalization
// ---------------------------------------------------------------------------

test("R1: the Japanese summary is projected without losing the English one", () => {
    const model = buildAutoMarketSelectionModel({
        selectionExplanation: {
            summaryJa: "市場ランキング1位の候補は BTCUSDT です。",
            summary: "BTCUSDT is the highest ranked candidate.",
            blockingReasonCodes: ["CAPITAL_INELIGIBLE"],
        },
    });
    assert.equal(model.selectionExplanation.summaryJa, "市場ランキング1位の候補は BTCUSDT です。");
    assert.equal(model.selectionExplanation.summary, "BTCUSDT is the highest ranked candidate.");
    assert.deepEqual(model.selectionExplanation.blockingReasonCodes, ["CAPITAL_INELIGIBLE"]);
});

test("R1: nested level-2 summaries are still readable by the card", () => {
    const model = buildAutoMarketSelectionModel({
        selectionExplanation: { levels: { summaryJa: "選定はまだ実行されていません。" } },
    });
    assert.equal(model.selectionExplanation.summaryJa, "選定はまだ実行されていません。");
});

test("R1: reference and committed flags stay distinct in the comparison", () => {
    const model = buildAutoMarketSelectionModel({
        activeSymbol: "ETHUSDT",
        candidateComparison: {
            anchorSymbol: "BTCUSDT",
            rows: [
                { symbol: "BTCUSDT", rank: 1, score: "0.9100", scoreDifference: "0.0000",
                  isReference: true, isCommitted: false, selectionStatus: "EXECUTION_ELIGIBLE" },
                { symbol: "ETHUSDT", rank: 2, score: "0.9050", scoreDifference: "0.0050",
                  isReference: false, isCommitted: true, selectionStatus: "SELECTED" },
            ],
        },
    });
    const rows = model.candidateComparison.rows;
    assert.equal(rows[0].isReference, true);
    assert.equal(rows[0].isCommitted, false);
    assert.equal(rows[1].isCommitted, true);
});

test("R1: similarity publishes its feature set and missing features", () => {
    const model = buildAutoMarketSelectionModel({
        candidateComparison: {
            similarMarkets: {
                status: "UNAVAILABLE",
                featureNames: [],
                missingFeatures: ["spreadScore"],
                normalization: "MIN_MAX_WITHIN_CYCLE_0_1",
                reasonCodes: ["SIMILARITY_ANCHOR_FEATURES_INCOMPLETE"],
            },
        },
    });
    const similar = model.candidateComparison.similarMarkets;
    assert.deepEqual(similar.missingFeatures, ["spreadScore"]);
    assert.equal(similar.normalization, "MIN_MAX_WITHIN_CYCLE_0_1");
    assert.deepEqual(similar.reasonCodes, ["SIMILARITY_ANCHOR_FEATURES_INCOMPLETE"]);
});

test("R1: account context identity source is preserved for the UI", () => {
    const model = buildAutoMarketSelectionModel({
        providerContext: {
            accountType: "NORMAL", executionMode: "PAPER", providerId: "KUCOIN_FUTURES",
            identitySource: "PAPER_RUNTIME", identityVerified: true,
            accountContextKey: "a".repeat(64),
        },
    });
    assert.equal(model.providerContext.identitySource, "PAPER_RUNTIME");
    assert.equal(model.providerContext.providerId, "KUCOIN_FUTURES");
});
