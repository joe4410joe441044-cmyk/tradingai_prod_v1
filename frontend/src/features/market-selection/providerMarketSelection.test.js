import assert from "node:assert/strict";
import test from "node:test";

import {
    ACCOUNT_MODE,
    PROVIDER_CONTEXT,
    blockingReasonLabel,
    executionEligibilityLabel,
    resolveProviderContext,
    selectedSymbolLabel,
    selectionStatusLabel,
} from "./providerMarketSelection.js";

test("resolves NORMAL / KuCoin and PROP / HyroTrader contexts", () => {
    assert.equal(resolveProviderContext(ACCOUNT_MODE.NORMAL), PROVIDER_CONTEXT.NORMAL);
    assert.equal(resolveProviderContext("KUCOIN"), PROVIDER_CONTEXT.NORMAL);
    assert.equal(resolveProviderContext(ACCOUNT_MODE.PROP), PROVIDER_CONTEXT.PROP);
    assert.equal(resolveProviderContext("HYRO"), PROVIDER_CONTEXT.PROP);
    assert.equal(PROVIDER_CONTEXT.NORMAL.accountContextLabel, "NORMAL / KuCoin");
    assert.equal(PROVIDER_CONTEXT.PROP.accountContextLabel, "PROP / HyroTrader");
    assert.equal(PROVIDER_CONTEXT.PROP.isProp, true);
    assert.equal(PROVIDER_CONTEXT.NORMAL.isProp, false);
});

test("derives provider-aware summary labels without fabricating symbols", () => {
    const prop = {
        activeSymbol: null,
        providerSelection: {
            status: "NO_EXECUTABLE_SYMBOL",
            selectedSymbol: null,
        },
        executionEligibility: {
            availability: "UNAVAILABLE",
            status: "NO_EXECUTABLE_SYMBOL",
            reasonCodes: ["MM_ENTRY_LOCKED"],
        },
    };
    assert.equal(selectionStatusLabel(prop), "NO_EXECUTABLE_SYMBOL");
    assert.equal(selectedSymbolLabel(prop), "NO_EXECUTABLE_SYMBOL");
    assert.equal(executionEligibilityLabel(prop), "NO_EXECUTABLE_SYMBOL");
    assert.equal(blockingReasonLabel(prop), "MM_ENTRY_LOCKED");

    assert.equal(selectionStatusLabel(null), "UNAVAILABLE");
    assert.equal(selectedSymbolLabel(null), "NO_EXECUTABLE_SYMBOL");
    assert.equal(executionEligibilityLabel(null), "UNAVAILABLE");
    assert.equal(blockingReasonLabel(null), "NONE REPORTED");
});
