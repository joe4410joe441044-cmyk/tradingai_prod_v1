import assert from "node:assert/strict";
import test from "node:test";

import { buildPropProtectionStatusView } from "./propProtectionStatusModel.js";
import {
    PROTECTION_APPLIED_ENTRY_BLOCK,
    PROTECTION_APPLIED_POSITION,
    PROTECTION_APPLIED_SAFE,
    PROTECTION_APPLIED_WARNING,
    PROTECTION_NOT_APPLIED,
    PROTECTION_STOPPED,
} from "./propChallengeFixtures.js";

test("null / absent read model projects NOT_APPLIED, never SAFE or PROTECTED", () => {
    const view = buildPropProtectionStatusView(null);
    assert.equal(view.runtime.runtimeApplicationStatus, "NOT_APPLIED");
    assert.equal(view.summary.status, "NOT_APPLIED");
    assert.equal(view.summary.failClosed, true);
    assert.equal(view.runtime.protectionEnabled, null);
});

test("unbound WORK_DD shape projects NOT_APPLIED with accountContext UNVERIFIED", () => {
    const view = buildPropProtectionStatusView(PROTECTION_NOT_APPLIED);
    assert.equal(view.runtime.runtimeApplicationStatus, "NOT_APPLIED");
    assert.equal(view.runtime.evaluationStatus, "NOT_CONFIGURED");
    assert.equal(view.runtime.accountContext, "UNVERIFIED");
    assert.equal(view.accountRuntimeState.warningStatus, "UNKNOWN");
});

test("applied runtime separates the four authority classes", () => {
    const view = buildPropProtectionStatusView(PROTECTION_APPLIED_SAFE);
    assert.equal(view.runtime.runtimeApplicationStatus, "APPLIED");
    assert.equal(view.runtime.protectionEnabled, true);
    assert.equal(view.runtime.protectionConfigRevision, 3);
    // Official contract rule (trusted limits) is separate from user bands.
    assert.equal(view.officialContractRule.trustedDailyLimit, 4);
    assert.equal(view.userConfigured.daily.stop, 3.6);
    assert.equal(view.summary.status, "PROTECTION_APPLIED");
});

test("WARNING state is projected from the read model, never inferred", () => {
    const view = buildPropProtectionStatusView(PROTECTION_APPLIED_WARNING);
    assert.equal(view.accountRuntimeState.warningStatus, "WARNING");
    assert.equal(view.userConfigured.daily.state, "WARNING");
    assert.equal(view.accountRuntimeState.entryBlockStatus, "ALLOWED");
});

test("ENTRY BLOCK state is projected distinctly from warning", () => {
    const view = buildPropProtectionStatusView(PROTECTION_APPLIED_ENTRY_BLOCK);
    assert.equal(view.accountRuntimeState.entryBlockStatus, "BLOCKED");
    assert.equal(view.userConfigured.daily.state, "ENTRY_BLOCKED");
});

test("POSITION PROTECTION state is projected distinctly", () => {
    const view = buildPropProtectionStatusView(PROTECTION_APPLIED_POSITION);
    assert.equal(view.accountRuntimeState.positionProtectionStatus, "ACTIVE");
    assert.equal(view.accountRuntimeState.exposure, "OPEN");
    assert.equal(view.accountRuntimeState.protectiveExitState, "PROTECTIVE_CLOSE_SUCCEEDED");
});

test("STOP / release / restart state is projected and restart eligibility is explicit", () => {
    const view = buildPropProtectionStatusView(PROTECTION_STOPPED);
    assert.equal(view.accountRuntimeState.stopReason, "DAILY_LOSS_STOP");
    assert.equal(view.accountRuntimeState.stopTriggeredAt, "2026-11-28T06:30:00Z");
    assert.equal(view.accountRuntimeState.releaseCondition, "NEXT_UTC_DAY_RESET");
    assert.equal(view.accountRuntimeState.restartEligible, false);
});

test("unknown enum values fail closed to UNKNOWN", () => {
    const view = buildPropProtectionStatusView({
        runtimeApplicationStatus: "APPLIED",
        warningStatus: "SOMETHING_NEW",
        entryBlockStatus: "MAYBE",
    });
    assert.equal(view.accountRuntimeState.warningStatus, "UNKNOWN");
    assert.equal(view.accountRuntimeState.entryBlockStatus, "UNKNOWN");
});
