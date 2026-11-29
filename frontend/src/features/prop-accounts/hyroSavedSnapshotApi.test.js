import assert from "node:assert/strict";
import test from "node:test";

import { fetchHyroSavedSnapshot, HYRO_SAVED_SNAPSHOT_PATH } from "./hyroSavedSnapshotApi.js";

const snapshot = () => ({
    schemaVersion: "hyro-saved-snapshot-projection/v1",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    observedAtUtc: "2026-11-28T07:02:20.883765+00:00",
    provider: "HYROTRADER",
    providerLabel: "HyroTrader",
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
        account: true, positions: "COMPLETE", postsitionsPages: 1, openOrders: "COMPLETE",
        openOrdersPages: 1, conditionalOpenOrders: "UNKNOWN",
        conditionalOpenOrdersSource: "UNCONFIRMED_NOT_CALLED", flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE", universeInstrumentCount: 0,
        universeAccountVerified: false, accountInstrumentAuthority: "UNAVAILABLE",
        propRuleAuthority: "UNAVAILABLE", marketDataAuthority: "UNAVAILABLE",
        instrumentMetadataAuthority: "PARTIAL",
    },
    unavailableFields: ["conditionalOpenOrders"],
    marketSelection: {
        status: "NO_EXECUTABLE_SYMBOL", selectionStatus: "NO_EXECUTABLE_SYMBOL", stage: "CHALLENGE",
        selectedSymbol: null, universeCompleteness: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0, universeCountIsVerifiedEmpty: false,
        accountInstrumentAuthority: "UNAVAILABLE", accountInstrumentReasons: [],
        propRuleAuthority: "UNAVAILABLE", propRuleReason: "PROP_RULE_AUTHORITY_UNAVAILABLE",
        marketDataSource: "BYBIT_DEMO_PUBLIC", marketDataAvailable: false,
        marketDataAuthority: "UNAVAILABLE", marketDataReason: "MARKET_DATA_SOURCE_UNAVAILABLE",
        marketDataCompatibility: "UNKNOWN", liquidityStatus: "NOT_EVALUATED",
        mmEntryLocked: true, orderAuthority: false, executionAuthority: "NONE",
        requiresExecutionTimeRevalidation: true, fallbackApplied: false,
        microEdgeStatus: "NO_EXECUTABLE_SYMBOL", microEdgeOrderSent: false,
        reasons: ["MM_ENTRY_LOCKED"],
    },
    safety: {
        orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0,
        orderCallCount: 0, productionImpact: "NONE", notLiveObservation: true,
    },
});

const withFetch = async (impl) => {
    const original = globalThis.fetch;
    globalThis.fetch = impl;
    try {
        return await fetchHyroSavedSnapshot();
    } finally {
        globalThis.fetch = original;
    }
};

test("saved snapshot client issues a same-origin GET and validates the projection", async () => {
    let observed = null;
    const result = await withFetch(async (path, options) => {
        observed = { path, options };
        return {
            ok: true,
            status: 200,
            json: async () => ({ ok: true, snapshot: snapshot() }),
        };
    });
    assert.equal(observed.path, HYRO_SAVED_SNAPSHOT_PATH);
    assert.equal(observed.options.method, "GET");
    assert.equal(observed.options.credentials, "same-origin");
    assert.equal(observed.options.headers.Accept, "application/json");
    assert.equal(result.ok, true);
    assert.equal(result.snapshot.dataSource, "SAVED_SNAPSHOT");
});

test("saved snapshot client rejects an invalid projection instead of displaying it", async () => {
    const result = await withFetch(async () => ({
        ok: true,
        status: 200,
        json: async () => ({ ok: true, snapshot: { ...snapshot(), provider: "KUCOIN" } }),
    }));
    assert.equal(result.ok, false);
    assert.equal(result.code, "SNAPSHOT_PROVIDER_MISMATCH");
});

test("saved snapshot client surfaces safe error codes and never falls back live", async () => {
    const notFound = await withFetch(async () => ({
        ok: false,
        status: 404,
        json: async () => ({ ok: false, error: { code: "HYRO_SNAPSHOT_NOT_FOUND" } }),
    }));
    assert.equal(notFound.ok, false);
    assert.equal(notFound.code, "HYRO_SNAPSHOT_NOT_FOUND");

    const network = await withFetch(async () => {
        throw new Error("offline");
    });
    assert.equal(network.ok, false);
    assert.equal(network.code, "HYRO_SNAPSHOT_NETWORK_FAILED");
});
