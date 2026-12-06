import assert from "node:assert/strict";
import test from "node:test";

import {
    latestHistoryMetric,
    overviewMetric,
    remainingLossCapacity,
} from "./moneyManagementOverviewSummary.js";

test("overview metrics prefer fresh runtime values and never treat saved blanks as actuals", () => {
    assert.deepEqual(overviewMetric({ fresh: true, runtimeValue: 1000, historyValue: "900" }), { value: "1000", source: "RUNTIME" });
    assert.deepEqual(overviewMetric({ fresh: false, runtimeValue: 1000, historyValue: "900" }), { value: "900", source: "HISTORICAL" });
    assert.equal(overviewMetric({ fresh: true, runtimeValue: "UNKNOWN" }).value, "未取得");
    assert.equal(overviewMetric({ fresh: false }).value, "未取得");
});

test("history metrics stay empty unless the selected authority loaded successfully", () => {
    const history = {
        authority: "PAPER",
        historyState: "READY",
        history: [{ sequence: 1, metrics: { equity: 10 } }, { sequence: 2, metrics: { equity: 12 } }],
    };
    assert.equal(latestHistoryMetric(history, "PAPER", "equity"), "12");
    assert.equal(latestHistoryMetric(history, "LIVE", "equity"), "未取得");
    assert.equal(latestHistoryMetric({ ...history, historyState: "ERROR" }, "PAPER", "equity"), "未取得");
});

test("remaining loss capacity is shown only when both numbers exist", () => {
    assert.equal(remainingLossCapacity(5, 1.5), "3.5");
    assert.equal(remainingLossCapacity(5, null), "未取得");
    assert.equal(remainingLossCapacity("UNKNOWN", 0), "未取得");
});
