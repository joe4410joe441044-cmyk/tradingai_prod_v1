import assert from "node:assert/strict";
import test from "node:test";

import {
    SELECTION_REASON_LABELS,
    describeReason,
    primaryReasonSentenceJa,
    reasonLabel,
    reasonSentenceJa,
} from "./selectionReasonLabels.js";

/**
 * Work FF-03-R1 — bilingual reason labels.
 *
 * Every label is a translation of a code the engine really emits. Nothing here
 * invents a reason, and an unknown code must stay visible.
 */

test("every label carries English and Japanese; blocking codes also carry a sentence", () => {
    for (const [code, label] of Object.entries(SELECTION_REASON_LABELS)) {
        assert.equal(typeof label.en, "string", `${code} needs an English label`);
        assert.equal(typeof label.ja, "string", `${code} needs a Japanese label`);
        assert.ok(label.ja.length > 0);
        // Candidate *statuses* deliberately carry no sentence: a status must
        // never be promoted into the primary blocking-reason sentence.
        assert.ok(
            label.sentence === null || label.sentence.length > 0,
            `${code} needs either a Japanese sentence or an explicit null`,
        );
    }
});

test("a candidate status is labelled without becoming a blocking reason", () => {
    assert.equal(describeReason("EXECUTION_ELIGIBLE"), "EXECUTION_ELIGIBLE · 実行適格");
    assert.equal(describeReason("MARKET_INELIGIBLE"), "MARKET_INELIGIBLE · 市場評価対象外");
    // No sentence means it can never win the primary-reason slot.
    assert.equal(reasonSentenceJa("EXECUTION_ELIGIBLE"), null);
    assert.equal(
        primaryReasonSentenceJa(["EXECUTION_ELIGIBLE", "MARKET_DATA_UNAVAILABLE"]),
        "互換性が確認できる市場観測がないため、市場評価を実行できません。",
    );
});

test("known codes render code plus Japanese label", () => {
    assert.equal(
        describeReason("OFFICIAL_UNIVERSE_UNAVAILABLE"),
        "OFFICIAL_UNIVERSE_UNAVAILABLE · 公式銘柄ユニバース未取得",
    );
    assert.equal(describeReason("executable_candidate_available"), "EXECUTABLE_CANDIDATE_AVAILABLE · 実行可能な候補あり");
});

test("an unknown code is never guessed", () => {
    assert.equal(describeReason("SOME_FUTURE_CODE"), "SOME_FUTURE_CODE");
    assert.equal(reasonLabel("SOME_FUTURE_CODE"), null);
    assert.equal(reasonSentenceJa("SOME_FUTURE_CODE"), null);
    assert.equal(describeReason(""), "");
    assert.equal(describeReason(null), "");
});

test("the primary sentence follows the evidence order", () => {
    assert.match(
        primaryReasonSentenceJa(["UNKNOWN_CODE", "MARKET_DATA_UNAVAILABLE", "OFFICIAL_UNIVERSE_UNAVAILABLE"]),
        /互換性が確認できる市場観測がない/,
    );
    assert.equal(primaryReasonSentenceJa([]), null);
    assert.equal(primaryReasonSentenceJa(null), null);
});

test("the manual-commit reason describes a mode, not missing evidence", () => {
    assert.match(reasonSentenceJa("AWAITING_OPERATOR_COMMIT_MANUAL_MODE"), /手動モード/);
});
