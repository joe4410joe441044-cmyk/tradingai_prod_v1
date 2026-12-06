import assert from "node:assert/strict";
import test from "node:test";

import {
    resolveActiveRulesDisplay,
    resolveModeDisplay,
    resolveRuntimeMetric,
} from "./moneyManagementControlCenterModel.js";

test("active rules show zero only after a successful empty fetch", () => {
    assert.equal(resolveActiveRulesDisplay({
        configuration: { enabled: false },
    }).value, "未取得");
    assert.equal(resolveActiveRulesDisplay({
        configuration: { enabled: false, authority: { effectiveRules: [] } },
    }).value, "0");
    assert.equal(resolveActiveRulesDisplay({
        configuration: { enabled: true, authority: { effectiveRules: ["dailyLoss"] } },
    }).value, "1");
});

test("active rules distinguish missing data from a failed fetch and never reuse PROP counts", () => {
    assert.equal(resolveActiveRulesDisplay().value, "未取得");
    assert.equal(resolveActiveRulesDisplay({ configurationFailed: true }).value, "UNKNOWN");
    assert.equal(resolveActiveRulesDisplay({
        isProp: true,
        configuration: { authority: { effectiveRules: ["dailyLoss"] } },
    }).value, "未取得");
});

test("mode display stays single unless runtime and reported modes differ", () => {
    assert.deepEqual(resolveModeDisplay("PAPER", "PAPER").items.map((item) => item.value), ["PAPER"]);
    assert.equal(resolveModeDisplay("PAPER", "PAPER").mismatch, false);
    const mismatch = resolveModeDisplay("PAPER", "LIVE");
    assert.equal(mismatch.mismatch, true);
    assert.deepEqual(mismatch.items.map((item) => item.label), ["RUNTIME MODE", "REPORTED MODE"]);
    assert.equal(resolveModeDisplay(undefined, null).items[0].value, "UNKNOWN");
});

test("runtime metrics keep a real zero and do not invent a value while disconnected", () => {
    assert.equal(resolveRuntimeMetric(false, 0, "USDT"), "未取得");
    assert.equal(resolveRuntimeMetric(true, 0, "USDT"), "0 USDT");
    assert.equal(resolveRuntimeMetric(true, null, "USDT"), "未取得");
});
