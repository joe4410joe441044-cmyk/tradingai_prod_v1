import assert from "node:assert/strict";
import test from "node:test";

import {
    buildPropAccountStatus,
    formatPropMetric,
    PROP_FINANCIAL_METRICS,
    PROP_STATUS_AVAILABILITY,
} from "./propAccountStatusModel.js";

const SAVED_SNAPSHOT = {
    schemaVersion: "hyro-saved-snapshot-projection/v1",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    observedAtUtc: "2026-11-28T07:02:20.883765+00:00",
    provider: "HYROTRADER",
    providerLabel: "HyroTrader",
    snapshotSha256: "abc123",
    accountContext: {
        accountType: "PROP", accountScope: "CURRENT_TRIAL_ONLY", propProgram: "HYROTRADER",
        propPhase: "CHALLENGE", challengeStatus: "active", stageType: "evaluation",
        stagePresent: true, executionMode: "EXTERNAL_SIMULATION", executionVenue: "BYBIT_DEMO",
        officialReadVenue: "HYRO_MCP", identityVerified: true,
    },
    freshness: { className: "HISTORICAL_SNAPSHOT", status: "HISTORICAL_FRESH", notLiveObservation: true, ageSeconds: 120, stale: false },
    stageMetrics: {
        available: true,
        authority: "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
        equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        currentLoss: { value: "0.165474426365", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        violations: 0, positionsCount: 0, openOrdersCount: 0,
    },
    completeness: {
        account: true, positions: "COMPLETE", positionsPages: 1, openOrders: "COMPLETE",
        openOrdersPages: 1, conditionalOpenOrders: "UNKNOWN",
        conditionalOpenOrdersSource: "UNCONFIRMED_NOT_CALLED", flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE", universeInstrumentCount: 0,
        universeAccountVerified: false, accountInstrumentAuthority: "UNAVAILABLE",
        propRuleAuthority: "UNAVAILABLE", marketDataAuthority: "UNAVAILABLE",
        instrumentMetadataAuthority: "PARTIAL",
    },
    unavailableFields: ["conditionalOpenOrders", "universeCompleteness", "selectedSymbol"],
    marketSelection: {
        status: "NO_EXECUTABLE_SYMBOL", selectionStatus: "NO_EXECUTABLE_SYMBOL", stage: "CHALLENGE",
        selectedSymbol: null, universeCompleteness: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0, universeCountIsVerifiedEmpty: false,
        accountInstrumentAuthority: "UNAVAILABLE", accountInstrumentReasons: ["ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE"],
        propRuleAuthority: "UNAVAILABLE", propRuleReason: "PROP_RULE_AUTHORITY_UNAVAILABLE",
        marketDataSource: "BYBIT_DEMO_PUBLIC", marketDataAvailable: false, marketDataAuthority: "UNAVAILABLE",
        marketDataReason: "BYBIT_DEMO_PUBLIC_MARKET_DATA_SOURCE_UNAVAILABLE", marketDataCompatibility: "UNKNOWN",
        liquidityStatus: "NOT_EVALUATED", mmEntryLocked: true, orderAuthority: false, executionAuthority: "NONE",
        requiresExecutionTimeRevalidation: true, fallbackApplied: false,
        microEdgeStatus: "NO_EXECUTABLE_SYMBOL", microEdgeOrderSent: false,
        reasons: ["UNIVERSE_COMPLETENESS_UNKNOWN", "MM_ENTRY_LOCKED"],
    },
    safety: { orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0, orderCallCount: 0, productionImpact: "NONE", notLiveObservation: true },
};

const OBSERVATION_READ_MODEL = {
    schemaVersion: "hyro-observation-read-model/v1",
    readKind: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    observedAt: "2026-11-28T07:02:20.883765+00:00",
    freshness: "FRESH",
    stale: false,
    ageSeconds: 120,
    source: { provider: "HYROTRADER", observationVersion: "cc-hyro-observation/v7", evidenceSha256: "e1e2e3", planSha256: "p1p2p3" },
    target: {
        provider: "HYROTRADER", executionVenue: "BYBIT_DEMO", accountScope: "CURRENT_TRIAL_ONLY",
        challengeStatus: "active", stagePresent: true, stageType: "evaluation",
        identityVerified: true, opaqueKey: "abcdef1234567890abcdef1234567890", binding: "BOUND",
    },
    account: {
        complete: true, targetActive: true, equity: "24999.834525573635", currentLoss: "0.165474426365",
        violationCount: 0, positionCount: 0, openOrderCount: 0,
        completeness: { positions: "COMPLETE", openOrders: "COMPLETE", conditionalOpenOrders: "UNKNOWN", flatClaim: "FLAT_CONFIRMED", positionsPages: 1, openOrdersPages: 1 },
    },
    safeStatus: "OBSERVED_COMPLETE",
    universe: {
        accountEligibilityIsNotListing: true, symbolOmittedAccepted: true, btcPresentInProviderList: true, btcPresentInRegisteredList: true,
        scopeNote: "restricted", providerScope: { status: "UNKNOWN_UNIVERSE", complete: false, providerComplete: false, pages: 0, symbols: [], notes: [], instruments: [] },
        registeredScope: { status: "RESTRICTED_REGISTERED_UNIVERSE", complete: false, providerComplete: false, pages: 1, symbols: ["BTCUSDT"], notes: [], instruments: [] },
    },
    marketData: { dataVenue: "BYBIT_DEMO", executionVenue: "BYBIT_DEMO", liveEligibility: "UNAVAILABLE", officialReadOnlyMarketFeedConfirmed: false, liveObservationProducerImplemented: false, producerKindsImplemented: [], snapshotTaken: true, reason: "readonly" },
    decisionOnly: { status: "NO_EXECUTABLE_SYMBOL", reason: "no symbol", selectionStatus: "NO_EXECUTABLE_SYMBOL", orderSent: false, signal: null, sizing: null },
    ffContract: { atObservation: "PRESENT", current: "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED", orderAuthority: false, contractVersion: "v1", referenceCommit: "ref", contractSha256: "sha" },
    readiness: { autopilotReady: false, liveMarketFeedConnected: false, liveEligibility: "UNAVAILABLE", microEdgeMM: "UNAVAILABLE", reason: "readonly" },
    safety: { productionImpact: "NONE", mutationCallCount: 0, orderCallCount: 0, previewCallCount: 0, cancelCallCount: 0, closeCallCount: 0, leverageChangeCount: 0, protectionCallCount: 0, rawPayloadStored: false },
    blockers: [],
    limits: {},
};

test("Hyro projection preserves historical equity without inventing other financial fields", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: SAVED_SNAPSHOT,
        observationReadModel: OBSERVATION_READ_MODEL,
    });
    assert.equal(status.availability, PROP_STATUS_AVAILABILITY.AVAILABLE);
    assert.equal(status.provider.id, "HYROTRADER");
    assert.equal(status.provider.executionAuthority, "NONE");

    const byKey = Object.fromEntries(status.financial.map((cell) => [cell.key, cell]));
    assert.equal(byKey.equity.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
    assert.equal(byKey.equity.value, "24999.834525573635");
    assert.equal(byKey.equity.currency, "USDT");
    // Missing fields never become zero.
    for (const key of ["availableBalance", "walletBalance", "unrealizedPnl", "realizedPnlToday", "totalPnlToday", "marginUsed", "marginAvailable", "marginRatio"]) {
        assert.equal(byKey[key].availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE, key);
        assert.equal(byKey[key].value, null, key);
        assert.notEqual(byKey[key].value, 0, key);
    }
    // Exactly nine cells.
    assert.deepEqual(status.financial.map((cell) => cell.key), PROP_FINANCIAL_METRICS.map((def) => def.key));
});

test("Hyro challenge projection carries identity, stage, status and violations", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: SAVED_SNAPSHOT,
        observationReadModel: OBSERVATION_READ_MODEL,
    });
    const challenge = status.challenge;
    assert.equal(challenge.provider, "HYROTRADER");
    assert.equal(challenge.challengeStatus, "active");
    assert.equal(challenge.challengeStage, "evaluation");
    assert.equal(challenge.statusIsHistorical, true);
    assert.equal(challenge.challengeIdentity, "abcdef1234567890abcdef1234567890");
    // D5: account identity is never observation scope.
    assert.equal(challenge.accountIdentity, "UNAVAILABLE");
    assert.equal(challenge.observationScope, "CURRENT_TRIAL_ONLY");
    assert.equal(challenge.ruleViolations, 0);
    // D4: a generic currentLoss is NOT mapped to CURRENT DAILY LOSS.
    assert.equal(challenge.currentLoss.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
    assert.equal(challenge.currentLoss.value, "0.165474426365");
    assert.equal(challenge.currentDailyLoss.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(challenge.currentDailyLoss.value, null);
    // Unknown challenge metrics are never fabricated.
    assert.equal(challenge.initialChallengeCapital.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(challenge.profitTarget.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(challenge.dailyLossLimit.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
});

test("historical equity is never presented as current executable capital", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: SAVED_SNAPSHOT,
        observationReadModel: OBSERVATION_READ_MODEL,
    });
    assert.equal(status.authority.orderAuthority, false);
    assert.equal(status.authority.executionAuthority, "NONE");
    assert.equal(status.authority.runtimeAuthority, "READ_ONLY");
    assert.equal(status.provider.notLiveObservation, true);
    assert.equal(status.freshness.notLiveObservation, true);
});

test("unknown conditional-order completeness is never presented as no orders", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: SAVED_SNAPSHOT,
        observationReadModel: OBSERVATION_READ_MODEL,
    });
    assert.equal(status.position.conditionalOrdersCompleteness, "UNKNOWN");
    assert.notEqual(status.position.conditionalOrdersCompleteness, "COMPLETE");
});

test("test-only fixture provider projects without any external observation", () => {
    const status = buildPropAccountStatus({ providerId: "DEMO_PROP_FIXTURE" });
    assert.equal(status.availability, PROP_STATUS_AVAILABILITY.AVAILABLE);
    assert.equal(status.provider.fixture, true);
    assert.equal(status.provider.kind, "TEST_ONLY");
    const equity = status.financial.find((cell) => cell.key === "equity");
    assert.equal(equity.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
    assert.equal(status.challenge.provider, "DEMO_PROP_FIXTURE");
});

test("unknown provider fails closed", () => {
    const status = buildPropAccountStatus({ providerId: "UNKNOWN_PROVIDER" });
    assert.equal(status.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(status.reason, "PROP_PROVIDER_UNKNOWN");
});

test("formatPropMetric never renders missing values as zero", () => {
    assert.equal(formatPropMetric({ value: null, presentable: false }), "—");
    // D3: currency is appended only when the provider contract verifies it.
    assert.equal(
        formatPropMetric({ value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM", presentable: true }),
        "24,999.83 USDT",
    );
    // No currencyAuthority -> currency-unverified, never invented.
    assert.equal(
        formatPropMetric({ value: "24999.83", currency: "USDT", presentable: true }),
        "24,999.83 (CURRENCY UNVERIFIED)",
    );
    assert.equal(
        formatPropMetric({ value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM", presentable: true, availability: PROP_STATUS_AVAILABILITY.HISTORICAL }, { historicalSuffix: true }),
        "24,999.83 USDT (履歴)",
    );
    // Negative values keep their sign; zero stays a valid observed value.
    assert.equal(formatPropMetric({ value: "-12.50", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM", presentable: true }), "-12.50 USDT");
    assert.equal(formatPropMetric({ value: "0.00", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM", presentable: true }), "0.00 USDT");
});

test("saved observations are always marked not-live and historical (D1/D2)", () => {
    const status = buildPropAccountStatus({ providerId: "HYROTRADER", savedSnapshotModel: SAVED_SNAPSHOT });
    assert.equal(status.provenance.notLiveObservation, true);
    assert.equal(status.freshness.notLiveObservation, true);
    assert.equal(status.freshness.className, "HISTORICAL_SNAPSHOT");
    // The acquisition-time freshness label is preserved separately from the
    // historical snapshot class, never presented as "currently fresh".
    assert.equal(status.freshness.status, "HISTORICAL_FRESH");
});

test("financial cell preserves full underlying precision and verified currency provenance (D3)", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: SAVED_SNAPSHOT,
        observationReadModel: OBSERVATION_READ_MODEL,
    });
    const equity = status.financial.find((cell) => cell.key === "equity");
    assert.equal(equity.value, "24999.834525573635");
    assert.equal(equity.currency, "USDT");
    assert.equal(equity.currencyAuthority, "HYROTRADER_PROP_PROGRAM");
});
