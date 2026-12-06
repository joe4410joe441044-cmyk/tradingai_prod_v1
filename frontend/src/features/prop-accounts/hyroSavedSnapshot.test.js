import assert from "node:assert/strict";
import test from "node:test";

import {
    buildHyroSavedSnapshotModel,
    formatSnapshotValue,
    snapshotToAmsStatus,
} from "./hyroSavedSnapshot.js";

const projection = (overrides = {}) => ({
    schemaVersion: "hyro-saved-snapshot-projection/v1",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    snapshotSha256: "fc92370a6d3e2a9d0eff6a83670782a7777d615e217660ac49f82b2108fff513",
    observedAtUtc: "2026-11-28T07:02:20.883765+00:00",
    provider: "HYROTRADER",
    providerLabel: "HyroTrader",
    accountContext: {
        accountType: "PROP",
        accountScope: "CURRENT_TRIAL_ONLY",
        propProgram: "HYROTRADER",
        propPhase: "CHALLENGE",
        challengeStatus: "active",
        stageType: "evaluation",
        stagePresent: true,
        executionMode: "EXTERNAL_SIMULATION",
        executionVenue: "BYBIT_DEMO",
        officialReadVenue: "HYRO_MCP",
        identityVerified: true,
    },
    freshness: {
        className: "HISTORICAL_SNAPSHOT",
        status: "HISTORICAL_FRESH",
        notLiveObservation: true,
        ageSeconds: 120,
        stale: false,
    },
    stageMetrics: {
        available: true,
        authority: "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
        equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        currentLoss: { value: "0.165474426365", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        violations: 0,
        positionsCount: 0,
        openOrdersCount: 0,
    },
    completeness: {
        account: true,
        positions: "COMPLETE",
        positionsPages: 1,
        openOrders: "COMPLETE",
        openOrdersPages: 1,
        conditionalOpenOrders: "UNKNOWN",
        conditionalOpenOrdersSource: "UNCONFIRMED_NOT_CALLED",
        flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN",
        universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0,
        universeAccountVerified: false,
        accountInstrumentAuthority: "UNAVAILABLE",
        propRuleAuthority: "UNAVAILABLE",
        marketDataAuthority: "UNAVAILABLE",
        instrumentMetadataAuthority: "PARTIAL",
    },
    unavailableFields: ["conditionalOpenOrders", "universeCompleteness", "selectedSymbol"],
    marketSelection: {
        status: "NO_EXECUTABLE_SYMBOL",
        selectionStatus: "NO_EXECUTABLE_SYMBOL",
        stage: "CHALLENGE",
        selectedSymbol: null,
        universeCompleteness: "UNKNOWN",
        universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0,
        universeCountIsVerifiedEmpty: false,
        accountInstrumentAuthority: "UNAVAILABLE",
        accountInstrumentReasons: ["ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE"],
        propRuleAuthority: "UNAVAILABLE",
        propRuleReason: "PROP_RULE_AUTHORITY_UNAVAILABLE",
        marketDataSource: "BYBIT_DEMO_PUBLIC",
        marketDataAvailable: false,
        marketDataAuthority: "UNAVAILABLE",
        marketDataReason: "BYBIT_DEMO_PUBLIC_MARKET_DATA_SOURCE_UNAVAILABLE",
        marketDataCompatibility: "UNKNOWN",
        liquidityStatus: "NOT_EVALUATED",
        mmEntryLocked: true,
        orderAuthority: false,
        executionAuthority: "NONE",
        requiresExecutionTimeRevalidation: true,
        fallbackApplied: false,
        microEdgeStatus: "NO_EXECUTABLE_SYMBOL",
        microEdgeOrderSent: false,
        reasons: ["UNIVERSE_COMPLETENESS_UNKNOWN", "MM_ENTRY_LOCKED", "PROP_AUTHORITY_UNAVAILABLE", "LIQUIDITY_NOT_EVALUATED"],
    },
    safety: {
        orderAuthority: false,
        executionAuthority: "NONE",
        mutationCallCount: 0,
        orderCallCount: 0,
        productionImpact: "NONE",
        notLiveObservation: true,
    },
    ...overrides,
});

test("valid saved snapshot is labelled not-live with provider and account context", () => {
    const model = buildHyroSavedSnapshotModel(projection());
    assert.equal(model.availability, "AVAILABLE");
    assert.equal(model.dataSource, "SAVED_SNAPSHOT");
    assert.equal(model.notLiveObservation, true);
    assert.equal(model.provider, "HYROTRADER");
    assert.equal(model.accountContext.accountType, "PROP");
    assert.equal(model.accountContext.identityVerified, true);
    assert.equal(model.observedAtUtc, "2026-11-28T07:02:20.883Z");
    assert.equal(model.freshness.className, "HISTORICAL_SNAPSHOT");
    assert.equal(model.stageMetrics.equity.value, "24999.834525573635");
    assert.equal(model.stageMetrics.currentLoss.value, "0.165474426365");
    assert.equal(formatSnapshotValue(model.stageMetrics.equity), "24999.834525573635 USDT");
});

test("unknown completeness and unavailable authorities are preserved, not zeroed", () => {
    const model = buildHyroSavedSnapshotModel(projection());
    assert.equal(model.completeness.conditionalOpenOrders, "UNKNOWN");
    assert.equal(model.completeness.universe, "UNKNOWN");
    assert.equal(model.completeness.accountInstrumentAuthority, "UNAVAILABLE");
    assert.equal(model.completeness.propRuleAuthority, "UNAVAILABLE");
    assert.equal(model.completeness.marketDataAuthority, "UNAVAILABLE");
    assert.equal(model.marketSelection.selectedSymbol, null);
    assert.equal(model.marketSelection.universeInstrumentCount, 0);
    assert.equal(model.marketSelection.universeCountIsVerifiedEmpty, false);
    assert.equal(model.marketSelection.liquidityStatus, "NOT_EVALUATED");
    assert.equal(model.marketSelection.mmEntryLocked, true);
    assert.equal(model.marketSelection.orderAuthority, false);
    assert.equal(model.safety.executionAuthority, "NONE");
});

test("currency units come only from the source contract; unknown currency is explicit", () => {
    assert.equal(formatSnapshotValue({ value: "10", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" }), "10 USDT");
    assert.equal(formatSnapshotValue({ value: "10", currency: "UNKNOWN" }), "10 (CURRENCY UNKNOWN)");
    assert.equal(formatSnapshotValue({ value: "10" }), "10 (CURRENCY UNKNOWN)");
    assert.equal(formatSnapshotValue(null), "未確認");
});

test("invalid or cross-provider snapshots are rejected without fallback", () => {
    for (const [overrides, reason] of [
        [{ dataSource: "LIVE" }, "SNAPSHOT_SOURCE_REJECTED"],
        [{ notLiveObservation: false }, "SNAPSHOT_NOT_LIVE_REJECTED"],
        [{ provider: "KUCOIN" }, "SNAPSHOT_PROVIDER_MISMATCH"],
        [{ schemaVersion: "v0" }, "SNAPSHOT_VERSION_UNSUPPORTED"],
        [{ observedAtUtc: null }, "SNAPSHOT_TIMESTAMP_INVALID"],
        [{ accountContext: { ...projection().accountContext, identityVerified: false } }, "SNAPSHOT_TARGET_UNVERIFIED"],
    ]) {
        const model = buildHyroSavedSnapshotModel(projection(overrides));
        assert.equal(model.availability, "UNAVAILABLE");
        assert.equal(model.reason, reason);
    }
});

test("saved snapshots never carry execution authority", () => {
    for (const overrides of [
        { marketSelection: { ...projection().marketSelection, selectedSymbol: "BTCUSDT" } },
        { marketSelection: { ...projection().marketSelection, orderAuthority: true } },
        { marketSelection: { ...projection().marketSelection, executionAuthority: "ORDER" } },
        { safety: { ...projection().safety, orderAuthority: true } },
        { safety: { ...projection().safety, executionAuthority: "ORDER" } },
    ]) {
        const model = buildHyroSavedSnapshotModel(projection(overrides));
        assert.equal(model.availability, "UNAVAILABLE");
        assert.equal(model.reason, "SNAPSHOT_EXECUTION_AUTHORITY_REJECTED");
    }
});

test("model does not leak raw identifiers present in a hostile payload", () => {
    const hostile = projection({
        accountId: "acc_FIXTURE000000000000000000000000",
        accountContext: {
            ...projection().accountContext,
            accountId: "acc_FIXTURE000000000000000000000000",
        },
        trialFingerprint: "0123456789abcdef",
        token: "secret-token",
    });
    const rendered = JSON.stringify(buildHyroSavedSnapshotModel(hostile));
    assert.doesNotMatch(rendered, /acc_FIXTURE000000000000000000000000/);
    assert.doesNotMatch(rendered, /0123456789abcdef/);
    assert.doesNotMatch(rendered, /secret-token/);
});

test("a valid immutable acc_ account id in accountContext is preserved", () => {
    const model = buildHyroSavedSnapshotModel(projection({
        accountContext: {
            ...projection().accountContext,
            accountId: "acc_30000000000040008000000000000006",
        },
    }));
    assert.equal(model.accountContext.accountId, "acc_30000000000040008000000000000006");
});

test("a non-pattern account id in accountContext is dropped (fail-closed)", () => {
    for (const bad of [
        "acc_FIXTURE000000000000000000000000",
        "acc_3000000000004000800000000000000G", // non-hex char
        "acct_30000000000040008000000000000006",
        "ACC_30000000000040008000000000000006",
        "",
        null,
    ]) {
        const model = buildHyroSavedSnapshotModel(projection({
            accountContext: { ...projection().accountContext, accountId: bad },
        }));
        assert.equal(model.accountContext.accountId, null, `dropped: ${String(bad)}`);
    }
});

test("snapshot-to-AMS projection keeps selection blocked and read-only", () => {
    const status = snapshotToAmsStatus(buildHyroSavedSnapshotModel(projection()));
    assert.equal(status.availability, "SAVED_SNAPSHOT");
    assert.equal(status.activeSymbol, null);
    assert.equal(status.providerSelection.provider, "HYROTRADER");
    assert.equal(status.providerSelection.dataSource, "SAVED_SNAPSHOT");
    assert.equal(status.providerSelection.notLiveObservation, true);
    assert.equal(status.providerSelection.selectedSymbol, null);
    assert.equal(status.providerSelection.orderAuthority, false);
    assert.equal(status.providerSelection.mmEntryLocked, true);
    assert.equal(status.providerSelection.executionVenue, "BYBIT_DEMO");
    assert.equal(status.providerSelection.officialReadVenue, "HYRO_MCP");
    assert.equal(status.providerSelection.propPhase, "CHALLENGE");
    assert.equal(status.providerSelection.stageType, "evaluation");
    assert.equal(status.providerSelection.universeStatus, "UNKNOWN_UNIVERSE");
    assert.equal(status.providerSelection.universeInstrumentCount, 0);
    assert.equal(status.providerSelection.universeCountIsVerifiedEmpty, false);
    assert.equal(status.providerSelection.freshnessStatus, "HISTORICAL_FRESH");
    assert.equal(status.providerSelection.snapshotSha256, "fc92370a6d3e2a9d0eff6a83670782a7777d615e217660ac49f82b2108fff513");
    assert.equal(status.switch.state, "UNAVAILABLE");
    assert.ok(status.switch.reasonCodes.includes("MM_ENTRY_LOCKED"));
    assert.equal(snapshotToAmsStatus({ availability: "UNAVAILABLE" }), null);
});
