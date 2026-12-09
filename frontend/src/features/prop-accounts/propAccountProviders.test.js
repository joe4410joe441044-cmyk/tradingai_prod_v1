import assert from "node:assert/strict";
import test from "node:test";

import {
    PROP_ACCOUNT_PROVIDERS,
    TEST_ONLY_PROP_ACCOUNT_PROVIDERS,
    PROP_CAPABILITY,
    isTestOnlyProvider,
    listPropAccountProviders,
    providerSupports,
    resolvePropAccountProvider,
} from "./propAccountProviders.js";

test("registry exposes HyroTrader as the sole primary provider", () => {
    const providers = Object.values(PROP_ACCOUNT_PROVIDERS);
    assert.equal(providers.length, 1);
    const hyro = providers[0];
    assert.equal(hyro.id, "HYROTRADER");
    assert.equal(hyro.kind, "PRIMARY");
    assert.equal(hyro.executionAuthority, "NONE");
    assert.equal(hyro.orderAuthority, false);
    assert.equal(hyro.notLiveObservation, true);
});

test("registry exposes a test-only secondary fixture, clearly labeled", () => {
    const fixtures = Object.values(TEST_ONLY_PROP_ACCOUNT_PROVIDERS);
    assert.equal(fixtures.length, 1);
    const fixture = fixtures[0];
    assert.equal(fixture.id, "DEMO_PROP_FIXTURE");
    assert.equal(fixture.kind, "TEST_ONLY");
    assert.equal(fixture.fixture, true);
    assert.equal(fixture.executionAuthority, "NONE");
});

test("resolvePropAccountProvider resolves primary and fixture, rejects unknown", () => {
    assert.equal(resolvePropAccountProvider("HYROTRADER")?.id, "HYROTRADER");
    assert.equal(resolvePropAccountProvider("DEMO_PROP_FIXTURE")?.id, "DEMO_PROP_FIXTURE");
    assert.equal(resolvePropAccountProvider("UNKNOWN_PROVIDER"), null);
    assert.equal(resolvePropAccountProvider(null), null);
    assert.equal(resolvePropAccountProvider(42), null);
});

test("isTestOnlyProvider distinguishes fixture from production providers", () => {
    assert.equal(isTestOnlyProvider("DEMO_PROP_FIXTURE"), true);
    assert.equal(isTestOnlyProvider("HYROTRADER"), false);
    assert.equal(isTestOnlyProvider("UNKNOWN_PROVIDER"), false);
});

test("providerSupports reflects capability flags, never assumes support", () => {
    assert.equal(providerSupports("HYROTRADER", PROP_CAPABILITY.FINANCIAL_STATUS), true);
    assert.equal(providerSupports("HYROTRADER", PROP_CAPABILITY.LAST_POSITION_EVENT), false);
    assert.equal(providerSupports("DEMO_PROP_FIXTURE", PROP_CAPABILITY.CONDITIONAL_ORDERS), false);
    assert.equal(providerSupports("UNKNOWN_PROVIDER", PROP_CAPABILITY.FINANCIAL_STATUS), false);
});

test("listPropAccountProviders excludes test fixtures by default", () => {
    const defaults = listPropAccountProviders();
    assert.deepEqual(defaults.map((p) => p.id), ["HYROTRADER"]);

    const withFixture = listPropAccountProviders({ includeTestOnly: true });
    assert.deepEqual(withFixture.map((p) => p.id), ["HYROTRADER", "DEMO_PROP_FIXTURE"]);
});
