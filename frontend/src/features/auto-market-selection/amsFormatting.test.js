import assert from "node:assert/strict";
import test from "node:test";

import {
    AVAILABLE_LABELS,
    bilingualBoolean,
    displayOrDash,
    displayOrUnavailable,
    formatCapital,
    formatCount,
    formatMoney,
    formatPercent,
    formatQuantity,
    formatScore,
    formatSignedDelta,
    roundDecimalString,
    YES_NO_LABELS,
} from "./amsFormatting.js";

// Work FF-03-R1 (R1-09): every helper is display-only. Nothing here may change
// a ranking score, an eligibility decision, a risk budget or an order quantity.

test("ranking scores render at four decimals without float corruption", () => {
    assert.equal(formatScore("0.9184000000000000000000000001"), "0.9184");
    assert.equal(formatScore("0.79"), "0.7900");
    assert.equal(formatScore("0.91845"), "0.9185");
    assert.equal(formatScore("1"), "1.0000");
    assert.equal(formatScore(null), "UNAVAILABLE");
    assert.equal(formatScore(""), "UNAVAILABLE");
    assert.equal(formatScore("not-a-number"), "UNAVAILABLE");
});

test("score deltas keep their sign so a lower-ranked candidate is visible", () => {
    assert.equal(formatSignedDelta("0"), "0.0000");
    assert.equal(formatSignedDelta("0.01"), "+0.0100");
    assert.equal(formatSignedDelta("-0.01"), "-0.0100");
    assert.equal(formatSignedDelta(null), "UNAVAILABLE");
});

test("capital keeps currency precision and never becomes a fake zero", () => {
    assert.equal(formatCapital("7.9184"), "7.9184");
    assert.equal(formatCapital("1000"), "1000.00");
    assert.equal(formatCapital(0), "0.00");
    assert.equal(formatCapital(null), "UNAVAILABLE");
    assert.equal(formatCapital(undefined), "UNAVAILABLE");
    assert.equal(formatMoney("12.3456"), "12.35");
});

test("small minimum notionals keep significant digits", () => {
    // A 0.00042 minimum notional must not collapse into "0.00".
    assert.equal(formatQuantity("0.00042"), "0.00042");
    assert.equal(formatQuantity("0.02"), "0.02");
    assert.equal(formatQuantity("5"), "5.00");
    assert.equal(formatQuantity(0), "0");
    assert.equal(formatQuantity(null), "UNAVAILABLE");
});

test("percentages use two to four decimals", () => {
    assert.equal(formatPercent("0.5"), "0.50");
    assert.equal(formatPercent("0.1250"), "0.125");
    assert.equal(formatPercent("100"), "100.00");
    assert.equal(formatPercent(null), "UNAVAILABLE");
});

test("booleans are translated, never rendered raw", () => {
    assert.equal(bilingualBoolean(true, YES_NO_LABELS), "YES / はい");
    assert.equal(bilingualBoolean(false, YES_NO_LABELS), "NO / いいえ");
    assert.equal(bilingualBoolean(null, YES_NO_LABELS), "UNAVAILABLE / 不明");
    assert.equal(bilingualBoolean(true, AVAILABLE_LABELS), "AVAILABLE / 利用可");
    assert.equal(bilingualBoolean(false, AVAILABLE_LABELS), "UNAVAILABLE / 利用不可");
});

test("counts distinguish zero from unknown", () => {
    assert.equal(formatCount(0), "0");
    assert.equal(formatCount(3), "3");
    assert.equal(formatCount(null), "UNAVAILABLE");
    assert.equal(formatCount(undefined), "UNAVAILABLE");
});

test("dash and unavailable helpers never invent a value", () => {
    assert.equal(displayOrDash(null), "—");
    assert.equal(displayOrDash(0), "0");
    assert.equal(displayOrUnavailable(""), "UNAVAILABLE");
    assert.equal(displayOrUnavailable("BTCUSDT"), "BTCUSDT");
});

test("rounding is string based, so 28-digit engine values survive display", () => {
    assert.equal(roundDecimalString("0.1234567890123456789012345678", 4), "0.1235");
    assert.equal(roundDecimalString("-0.00005", 4), "-0.0001");
    assert.equal(roundDecimalString("5", 0), "5");
    assert.equal(roundDecimalString("abc", 4), null);
});
