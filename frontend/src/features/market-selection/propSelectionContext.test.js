import assert from "node:assert/strict";
import test from "node:test";

import {
    buildPropUnavailableStatus,
    buildPropUnavailableSummaryJa,
    derivePropBlockingReasons,
    findProviderRegistration,
    PROP_PROVIDER_ID,
} from "./propSelectionContext.js";

// Work FF-03-R1 (R1-11): NORMAL and PROP share one logical card. PROP
// differences arrive as data — never as a second UI implementation, never as a
// copied NORMAL balance, never as "NONE REPORTED".

const registration = {
    providerId: "HYROTRADER",
    displayName: "HyroTrader",
    universeScope: "RESTRICTED",
    marketDataVenues: ["BYBIT_DEMO_PUBLIC"],
    compatibleMarketDataVenues: ["KUCOIN_FUTURES_PUBLIC"],
    capabilities: {
        observation: "AVAILABLE",
        instrumentUniverse: "AVAILABLE",
        capitalAuthority: "UNAVAILABLE",
        propRule: "AVAILABLE",
        execution: "UNAVAILABLE",
    },
};

test("the PROP status keeps unavailable capital explicitly unknown, never zero", () => {
    const status = buildPropUnavailableStatus({ registration });
    assert.equal(status.availability, "UNAVAILABLE");
    assert.equal(status.capitalEligibility.availableCapital, null);
    assert.equal(status.capitalEligibility.riskBudget, null);
    assert.equal(status.executionEligibility.availableCapital, null);
    assert.equal(status.executionEligibility.riskBudget, null);
    // A missing PROP balance is not a zero balance (R1-11).
    assert.notEqual(status.capitalEligibility.availableCapital, 0);
});

test("NORMAL execution evidence is never copied into the PROP status", () => {
    const status = buildPropUnavailableStatus({ registration });
    assert.equal(status.executionEligibility.selectedSymbol, null);
    assert.equal(status.executionEligibility.selectedSymbolRole, "NONE");
    assert.deepEqual(status.executionEligibility.candidates, []);
    assert.equal(status.activeSymbol, null);
    assert.equal(status.topCandidate.symbol, undefined);
    assert.equal(status.selectionExplanation, null);
});

test("the authoritative blocking reason replaces an ambiguous NONE REPORTED", () => {
    const status = buildPropUnavailableStatus({ registration });
    assert.ok(status.reasons.length > 0);
    assert.ok(status.reasons.includes("CAPITAL_AUTHORITY_UNAVAILABLE"));
    assert.ok(status.reasons.includes("HYRO_SNAPSHOT_UNAVAILABLE"));
    assert.ok(status.providerSelection.blockingReasonCodes.length > 0);
    assert.equal(status.providerSelection.status, "UNAVAILABLE");
});

test("a declared unavailable capability is reported by name", () => {
    const reasons = derivePropBlockingReasons(registration, { snapshotAvailable: true });
    assert.deepEqual(reasons, ["CAPITAL_AUTHORITY_UNAVAILABLE"]);

    const allMissing = derivePropBlockingReasons(null);
    // No registry evidence is a missing resolution, not proof of invalidity,
    // and the real capability gate is reported first.
    assert.ok(allMissing.includes("PROVIDER_RESOLUTION_UNAVAILABLE"));
    assert.ok(!allMissing.includes("PROVIDER_REGISTRATION_INVALID"));
    assert.equal(allMissing[0], "OFFICIAL_UNIVERSE_UNAVAILABLE");
});

test("PROP never claims order or execution authority", () => {
    const status = buildPropUnavailableStatus({ registration });
    assert.equal(status.executionEligibility.orderAuthority, false);
    assert.equal(status.providerSelection.orderAuthority, false);
    assert.equal(status.providerSelection.executionAuthority, "DISABLED");
});

test("the resolved provider name follows the account context, not a hardcoded brand", () => {
    const status = buildPropUnavailableStatus({
        registration: { ...registration, providerId: "FUTURE_PROP", displayName: "Future PROP" },
        providerLabel: "Future PROP",
    });
    assert.equal(status.providerSelection.providerDisplayName, "Future PROP");
    assert.equal(status.providerSelection.accountContextLabel, "Future PROP");
});

test("provider registration is found in the capability matrix by id", () => {
    const matrix = { providers: [{ providerId: "KUCOIN_FUTURES" }, registration] };
    assert.equal(findProviderRegistration(matrix)?.providerId, "HYROTRADER");
    assert.equal(findProviderRegistration(matrix, "KUCOIN_FUTURES")?.providerId, "KUCOIN_FUTURES");
    assert.equal(findProviderRegistration(matrix, "UNKNOWN"), null);
    assert.equal(findProviderRegistration(null), null);
    assert.equal(PROP_PROVIDER_ID, "HYROTRADER");
});

test("shared market observation is described as compatible, not as a native venue", () => {
    const status = buildPropUnavailableStatus({ registration });
    assert.equal(status.providerSelection.marketDataSource, "BYBIT_DEMO_PUBLIC");
    assert.deepEqual(status.providerSelection.compatibleMarketDataVenues, ["KUCOIN_FUTURES_PUBLIC"]);
    // Compatibility is declared, not proven: the data still reports unavailable.
    assert.equal(status.providerSelection.marketDataAvailable, false);
    assert.equal(status.providerUniverse.marketDataStatus, "UNAVAILABLE");
});

test("R1-06/R1-11 the unavailable PROP state explains itself in Japanese", () => {
    const sentence = buildPropUnavailableSummaryJa([
        "HYRO_SNAPSHOT_UNAVAILABLE",
        "OFFICIAL_UNIVERSE_UNAVAILABLE",
    ], "HyroTrader");
    assert.match(sentence, /HyroTraderのPROP口座では、まだ市場選定を実行できません。/);
    assert.match(sentence, /保存済みスナップショット/);
    // The documented next step is named only because the universe really is missing.
    assert.match(sentence, /HyroTrader接続で公式銘柄ユニバースを取得すると/);
});

test("R1-10 the PROP explanation names the resolved provider, not a constant", () => {
    const sentence = buildPropUnavailableSummaryJa([
        "HYRO_SNAPSHOT_UNAVAILABLE",
        "OFFICIAL_UNIVERSE_UNAVAILABLE",
    ], "FutureProp");
    assert.match(sentence, /FuturePropのPROP口座では/);
    assert.match(sentence, /FutureProp接続で公式銘柄ユニバースを取得すると/);
    assert.ok(!sentence.includes("HyroTrader"));
});

test("R1-10 the unavailable status carries the supplied account-context provider", () => {
    const status = buildPropUnavailableStatus({
        registration,
        providerLabel: "FutureProp",
        accountContext: { providerId: "FUTUREPROP", executionVenue: "FUTUREPROP_MCP" },
    });
    assert.equal(status.providerSelection.provider, "FUTUREPROP");
    assert.equal(status.providerUniverse.provider, "FUTUREPROP");
    assert.equal(status.providerResolution.providerId, "FUTUREPROP");

    // Without an account context the account-mode default still applies.
    const fallback = buildPropUnavailableStatus({ registration });
    assert.equal(fallback.providerSelection.provider, PROP_PROVIDER_ID);
});

test("the PROP explanation never claims a market fact", () => {
    const sentence = buildPropUnavailableSummaryJa(["CAPITAL_AUTHORITY_UNAVAILABLE"], "HyroTrader");
    assert.match(sentence, /資金権限/);
    assert.ok(!/流動性|価格|スプレッド/.test(sentence));
    // Unknown codes still produce a sentence that admits the gap.
    assert.match(buildPropUnavailableSummaryJa(["SOMETHING_NEW"]), /証跡が揃っていない/);
});
