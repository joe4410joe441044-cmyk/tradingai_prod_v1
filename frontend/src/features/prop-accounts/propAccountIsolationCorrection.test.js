/**
 * WORK_FF02 PROP UI REFINEMENT — account data isolation correction tests.
 *
 * Every fixture here is SIMULATED EVIDENCE. None of these values represent a
 * real purchased account, a real provider connection, or a live observation.
 * They verify that account-specific data (financial / challenge progress /
 * positions / protection) is shown ONLY when the selected account is formally
 * associated with the verified runtime account identity — fail closed.
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
    buildPropAccountStatus,
    PROP_STATUS_AVAILABILITY,
} from "./propAccountStatusModel.js";
import { PROP_ACCOUNT_TYPE } from "./propChallengeSelectionModel.js";
import {
    FREE_TRIAL_ACCOUNT,
    PAID_CHALLENGE_ACCOUNT_A,
    PAID_CHALLENGE_ACCOUNT_B,
    PAID_CHALLENGE_ACCOUNT_VERIFIED,
    PAID_CHALLENGE_ACCOUNT_HISTORICAL,
    REGISTERED_ACCOUNTS,
    PROTECTION_FIXTURES,
} from "./propChallengeFixtures.js";

const SIMULATED = "[SIMULATED FIXTURE — NOT A PURCHASED ACCOUNT]";

/* A free-trial saved snapshot (accountScope CURRENT_TRIAL_ONLY, no acc_ id). */
const freeTrialSnapshot = (overrides = {}) => ({
    schemaVersion: "hyro-saved-snapshot-projection/v1",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    observedAtUtc: "2026-11-28T07:02:20Z",
    provider: "HYROTRADER",
    accountContext: {
        accountType: "PROP", accountScope: "CURRENT_TRIAL_ONLY", propProgram: "HYROTRADER",
        propPhase: "FREE_TRIAL", identityVerified: true,
    },
    freshness: { className: "HISTORICAL_SNAPSHOT", status: "HISTORICAL_FRESH", stale: false },
    stageMetrics: { equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "SIMULATED" } },
    completeness: { account: true, positions: "COMPLETE", openOrders: "COMPLETE", conditionalOpenOrders: "UNKNOWN", flatClaim: "FLAT_CONFIRMED" },
    safety: { orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0, orderCallCount: 0, productionImpact: "NONE" },
    ...overrides,
});

/* A paid-challenge saved snapshot bound to a specific acc_ id. */
const paidSnapshot = (accountId, overrides = {}) => ({
    ...freeTrialSnapshot(),
    accountContext: {
        accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
        propPhase: "CHALLENGE", identityVerified: true, accountId,
    },
    ...overrides,
});

const paidSelection = (accountId) => ({
    accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
    programId: "one-step",
    accountId,
});

const byKey = (cells) => Object.fromEntries(cells.map((c) => [c.key, c]));

test("FREE TRIAL -> unconnected PAID CHALLENGE never leaks the trial equity", () => {
    // The operator repro: switch to an unconnected Hyro Core PAID CHALLENGE.
    // The selected contract is not the verified account identity, so the
    // free-trial equity must not remain visible.
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: freeTrialSnapshot(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "core" },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.selection.identityBinding.observationAccepted, false);
    assert.equal(status.dataGating.observationAccepted, false);
    assert.equal(status.dataGating.status, "OBSERVATION_REJECTED_FAIL_CLOSED");
    const equity = byKey(status.financial).equity;
    assert.equal(equity.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE, "trial equity must not leak");
    assert.equal(equity.value, null);
    assert.equal(status.challenge.challengeStatus, "UNAVAILABLE");
    assert.equal(status.challenge.challengeStage, "UNAVAILABLE");
    assert.equal(status.challenge.currentLoss.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(status.position.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(status.position.flatClaim, "UNAVAILABLE");
});

test("PAID CHALLENGE -> FREE TRIAL restores the verified trial observation", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: freeTrialSnapshot(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        registeredAccounts: [FREE_TRIAL_ACCOUNT],
    });
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    const equity = byKey(status.financial).equity;
    assert.equal(equity.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
    assert.equal(equity.value, "24999.834525573635");
});

test("no selected registered account shows unavailable account data but reference rules", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: freeTrialSnapshot(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    // No account selected -> account data unavailable, but contract reference is.
    assert.equal(status.selection.selectedAccount, null);
    assert.equal(status.dataGating.observationAccepted, false);
    assert.equal(status.contractReference.available, true);
    assert.equal(status.contractReference.profitTarget.presentable, true);
    assert.equal(status.contractReference.dailyLossLimit.value, "4");
    assert.equal(status.contractReference.maximumLossLimit.value, "8");
    assert.equal(byKey(status.financial).equity.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
});

test("correctly matched historical account displays historical data with NOT LIVE", () => {
    const accountId = PAID_CHALLENGE_ACCOUNT_HISTORICAL.accountSummary.accountId;
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: paidSnapshot(accountId),
        challengeSelection: paidSelection(accountId),
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.selection.identityBinding.identityMatches, true);
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    const equity = byKey(status.financial).equity;
    assert.equal(equity.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
    assert.equal(equity.value, "24999.834525573635");
    assert.equal(status.freshness.notLiveObservation, true);
});

test("mismatched historical account is rejected (no cross-account fallback)", () => {
    // Verified account id is A; selected account is B. No fallback.
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: paidSnapshot(PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId),
        challengeSelection: paidSelection(PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId),
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.selection.identityBinding.identityMatches, false);
    assert.equal(status.selection.identityBinding.observationAccepted, false);
    assert.equal(byKey(status.financial).equity.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
});

test("delayed response after account switch cannot restore previous account data", () => {
    // A late observation for account A arrives while B is selected.
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: paidSnapshot(PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId),
        challengeSelection: paidSelection(PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId),
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.dataGating.observationAccepted, false);
    assert.equal(byKey(status.financial).equity.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(status.position.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
});

test("multiple accounts sharing identical program/size/phase stay isolated", () => {
    const build = (accountId) => buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: paidSnapshot(accountId),
        challengeSelection: paidSelection(accountId),
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    const a = build(PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    const b = build(PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId);
    assert.equal(a.accountIdentity.accountId, PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    assert.equal(b.accountIdentity.accountId, PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId);
    assert.notEqual(a.accountIdentity.accountId, b.accountIdentity.accountId);
    // Both accept their own observation; neither blends.
    assert.equal(a.selection.identityBinding.observationAccepted, true);
    assert.equal(b.selection.identityBinding.observationAccepted, true);
});

test("missing identity fails closed (no account-specific data)", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: freeTrialSnapshot({ accountContext: { accountType: "PROP" } }),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
    });
    assert.equal(status.selection.identityBinding.observationAccepted, false);
    assert.equal(status.accountIdentity.accountId, "UNAVAILABLE");
});

test("missing protection authority fails closed to NOT_APPLIED when unbound", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: freeTrialSnapshot(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        registeredAccounts: REGISTERED_ACCOUNTS,
        protectionReadModel: PROTECTION_FIXTURES.appliedSafe,
    });
    // Even though a protection read model exists, the unbound account must not
    // show its protection state.
    assert.equal(status.protectionStatus.summary.status, "NOT_APPLIED");
    assert.equal(status.protectionStatus.runtime.runtimeApplicationStatus, "NOT_APPLIED");
});

test("matched account shows protection state from its read model", () => {
    const accountId = PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId;
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: paidSnapshot(accountId),
        challengeSelection: paidSelection(accountId),
        registeredAccounts: REGISTERED_ACCOUNTS,
        protectionReadModel: PROTECTION_FIXTURES.appliedSafe,
    });
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    assert.equal(status.protectionStatus.summary.status, "PROTECTION_APPLIED");
});

test("legacy contract version resolves reference rules without a connected account", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: freeTrialSnapshot(),
        challengeSelection: {
            accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
            programId: "one-step",
            versionId: "one-nov04",
            accountSize: 10000,
        },
        registeredAccounts: [],
    });
    assert.equal(status.contractReference.available, true);
    assert.equal(status.contractReference.dailyLossLimit.value, "4");
    assert.equal(status.contractReference.maximumLossLimit.value, "6");
    assert.equal(status.contractReference.profitTarget.value, "10");
    assert.equal(status.contractReference.contractStatus, "UNVERIFIED");
});

test("PAPER / REAL remain a distinct account view (regression)", () => {
    const status = buildPropAccountStatus({ providerId: "HYROTRADER" });
    assert.equal(status.accountView, "PROP");
    assert.equal(status.authority.orderAuthority, false);
    assert.equal(status.authority.executionAuthority, "NONE");
    assert.equal(status.accountIdentity.runtimeExecutionAccount, "UNCHANGED_BY_DISPLAY_SELECTION");
});

void SIMULATED;
