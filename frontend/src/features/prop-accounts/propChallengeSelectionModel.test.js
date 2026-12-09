import assert from "node:assert/strict";
import test from "node:test";

import {
    accountTypeForPropPhase,
    buildChallengeSelectionView,
    listAccountTypes,
    listProgramsForAccountType,
    normalizeChallengeSelection,
    normalizeRegisteredAccount,
    PROP_ACCOUNT_TYPE,
    FREE_TRIAL_PROGRAM_ID,
} from "./propChallengeSelectionModel.js";
import {
    FREE_TRIAL_ACCOUNT,
    PAID_CHALLENGE_ACCOUNT_A,
    PAID_CHALLENGE_ACCOUNT_B,
    PAID_CHALLENGE_ACCOUNT_VERIFIED,
    PAID_CHALLENGE_ACCOUNT_HISTORICAL,
    PAID_CHALLENGE_ACCOUNT_FUNDED,
    REGISTERED_ACCOUNTS,
    VERIFIED_FREE_TRIAL_IDENTITY,
    VERIFIED_PAID_IDENTITY,
} from "./propChallengeFixtures.js";

test("account type mapping: FREE_TRIAL and evaluation/funded phases map distinctly", () => {
    assert.equal(accountTypeForPropPhase("FREE_TRIAL"), PROP_ACCOUNT_TYPE.FREE_TRIAL);
    assert.equal(accountTypeForPropPhase("CHALLENGE"), PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
    assert.equal(accountTypeForPropPhase("VERIFICATION"), PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
    assert.equal(accountTypeForPropPhase("FUNDED"), PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
    assert.equal(accountTypeForPropPhase("UNKNOWN"), null);
    assert.equal(accountTypeForPropPhase("BOGUS"), null);
});

test("account type list exposes exactly FREE TRIAL and PAID CHALLENGE", () => {
    const types = listAccountTypes();
    assert.deepEqual(types.map((t) => t.id), [PROP_ACCOUNT_TYPE.FREE_TRIAL, PROP_ACCOUNT_TYPE.PAID_CHALLENGE]);
});

test("FREE TRIAL exposes one pseudo-program with no catalog hierarchy", () => {
    const programs = listProgramsForAccountType(PROP_ACCOUNT_TYPE.FREE_TRIAL);
    assert.equal(programs.length, 1);
    assert.equal(programs[0].id, FREE_TRIAL_PROGRAM_ID);
    assert.ok(!programs[0].versions);
});

test("PAID CHALLENGE exposes the WORK_DD catalog programs with versions and sizes", () => {
    const programs = listProgramsForAccountType(PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
    const ids = programs.map((p) => p.id);
    assert.ok(ids.includes("core"));
    assert.ok(ids.includes("one-step"));
    assert.ok(ids.includes("two-step"));
    assert.ok(ids.includes("instant"));
    assert.ok(ids.includes("zero-step"));
    const oneStep = programs.find((p) => p.id === "one-step");
    assert.ok(Array.isArray(oneStep.versions) && oneStep.versions.length >= 2);
    assert.ok(Array.isArray(oneStep.sizes) && oneStep.sizes.length > 0);
});

test("PAID CHALLENGE catalog selection without a registered account is explicit", () => {
    const view = buildChallengeSelectionView({ accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" });
    assert.equal(view.selectedProgram.id, "one-step");
    assert.equal(view.selectedVersion.id, "public-current");
    assert.equal(view.accountAssociation.status, "UNAVAILABLE");
    assert.equal(view.accountAssociation.code, "ACCOUNT_ASSOCIATION_UNAVAILABLE");
    assert.equal(view.registeredAccounts.length, 0);
    // Catalog entries are never presented as purchased accounts.
    assert.equal(view.selectedAccount, null);
});

test("PAID CHALLENGE resolves legacy contract version and rules", () => {
    const view = buildChallengeSelectionView({
        accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
        programId: "one-step",
        versionId: "one-nov04",
        accountSize: 10000,
        phaseId: "challenge",
    });
    assert.equal(view.selectedVersion.id, "one-nov04");
    assert.equal(view.contractRules.dailyLoss.value, 4);
    assert.equal(view.contractRules.maximumLoss.value, 6);
    assert.equal(view.contractRules.profitTarget.value, 10);
    assert.equal(view.selectedSize.amount, 10000);
});

test("multiple accounts sharing program/size/phase remain individually selectable", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step", accountId: PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId },
        { accounts: REGISTERED_ACCOUNTS },
    );
    assert.equal(view.registeredAccounts.length, REGISTERED_ACCOUNTS.length - 1, "FREE TRIAL account is scoped out of PAID CHALLENGE");
    assert.ok(!view.registeredAccounts.some((acc) => acc.phase === "FREE_TRIAL"));
    assert.equal(view.selectedAccount.accountId, PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    // A and B share program/size/phase but are distinct by account id.
    const a = view.registeredAccounts.find((acc) => acc.accountId === PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    const b = view.registeredAccounts.find((acc) => acc.accountId === PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId);
    assert.notEqual(a.accountId, b.accountId);
    assert.equal(a.planId, b.planId);
    assert.equal(a.phase, b.phase);
});

test("selecting an unknown account id does not fall back to another account", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step", accountId: "acc_99999999999940008000000000000099" },
        { accounts: REGISTERED_ACCOUNTS },
    );
    assert.equal(view.selectedAccount, null);
    assert.equal(view.identityBinding.selectedAccountId, null);
});

test("FREE TRIAL view scopes out PAID CHALLENGE accounts and vice versa", () => {
    const free = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        { accounts: REGISTERED_ACCOUNTS },
    );
    assert.equal(free.registeredAccounts.length, 1);
    assert.equal(free.registeredAccounts[0].phase, "FREE_TRIAL");

    const paid = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        { accounts: REGISTERED_ACCOUNTS },
    );
    assert.ok(paid.registeredAccounts.every((acc) => acc.phase !== "FREE_TRIAL"));
    assert.equal(paid.registeredAccounts.length, REGISTERED_ACCOUNTS.length - 1);
});

test("account id mismatch rejects the observation (no silent fallback)", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step", accountId: PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId },
        { accounts: REGISTERED_ACCOUNTS, verifiedIdentity: VERIFIED_PAID_IDENTITY },
    );
    // Selected A, verified id belongs to the VERIFIED fixture account.
    assert.equal(view.identityBinding.identityMatches, false);
    assert.equal(view.identityBinding.observationAccepted, false);
});

test("matching account id accepts the observation", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step", accountId: PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId },
        { accounts: REGISTERED_ACCOUNTS, verifiedIdentity: VERIFIED_PAID_IDENTITY },
    );
    assert.equal(view.identityBinding.identityMatches, true);
    assert.equal(view.identityBinding.observationAccepted, true);
});

test("FREE TRIAL verified observation is accepted as the single trial account", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        { accounts: [FREE_TRIAL_ACCOUNT], verifiedIdentity: VERIFIED_FREE_TRIAL_IDENTITY },
    );
    assert.equal(view.identityBinding.identityVerified, true);
    assert.equal(view.identityBinding.observationAccepted, true);
});

test("unverified identity rejects the observation even for FREE TRIAL", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        { accounts: [FREE_TRIAL_ACCOUNT], verifiedIdentity: { ...VERIFIED_FREE_TRIAL_IDENTITY, identityVerified: false } },
    );
    assert.equal(view.identityBinding.observationAccepted, false);
});

test("a NEW active trial must not inherit the expired trial's historical observation", () => {
    // Old (historical/expired) and NEW (active) free trials are distinct
    // registered identities. The historical CURRENT_TRIAL_ONLY observation
    // belongs to the expired trial and must never surface as the new trial's data.
    const oldTrial = {
        ...FREE_TRIAL_ACCOUNT,
        historical: true,
        accountSummary: { ...FREE_TRIAL_ACCOUNT.accountSummary, accountId: "acc_20000000000040008000000000000002", label: "Old Expired Trial" },
    };
    const newTrial = {
        ...FREE_TRIAL_ACCOUNT,
        historical: false,
        accountSummary: { ...FREE_TRIAL_ACCOUNT.accountSummary, accountId: "acc_20000000000040008000000000000011", label: "New Active Trial" },
    };

    // Selecting the OLD trial still shows the historical observation.
    const oldView = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL, accountId: oldTrial.accountSummary.accountId },
        { accounts: [oldTrial, newTrial], verifiedIdentity: VERIFIED_FREE_TRIAL_IDENTITY },
    );
    assert.equal(oldView.identityBinding.observationAccepted, true);

    // Selecting the NEW trial fails closed: no data for the new identity.
    const newView = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL, accountId: newTrial.accountSummary.accountId },
        { accounts: [oldTrial, newTrial], verifiedIdentity: VERIFIED_FREE_TRIAL_IDENTITY },
    );
    assert.equal(newView.identityBinding.observationAccepted, false);
    assert.equal(newView.identityBinding.selectedAccountId, newTrial.accountSummary.accountId);
});

test("account type is separate from phase: FREE_TRIAL vs CHALLENGE/FUNDED do not collapse", () => {
    const free = normalizeRegisteredAccount(FREE_TRIAL_ACCOUNT);
    const funded = normalizeRegisteredAccount(PAID_CHALLENGE_ACCOUNT_FUNDED);
    assert.equal(free.phase, "FREE_TRIAL");
    assert.equal(funded.phase, "FUNDED");
    assert.equal(accountTypeForPropPhase(free.phase), PROP_ACCOUNT_TYPE.FREE_TRIAL);
    assert.equal(accountTypeForPropPhase(funded.phase), PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
});

test("registered account normalization rejects non-PROP or missing identity", () => {
    assert.equal(normalizeRegisteredAccount(null), null);
    assert.equal(normalizeRegisteredAccount({ accountSummary: { accountId: "acc_123", label: "x", accountType: "NORMAL", platform: "X" } }), null);
    assert.equal(normalizeRegisteredAccount({ accountSummary: { accountId: "acc_30000000000040008000000000000009", label: "x", accountType: "PROP", platform: "BYBIT_DEMO" } }), null, "missing phase");
});

test("historical account is labelled distinctly from a verified account", () => {
    const historical = normalizeRegisteredAccount(PAID_CHALLENGE_ACCOUNT_HISTORICAL);
    const verified = normalizeRegisteredAccount(PAID_CHALLENGE_ACCOUNT_VERIFIED);
    assert.equal(historical.historical, true);
    assert.equal(verified.verified, true);
});

test("normalizeChallengeSelection never invents an account id", () => {
    const normalized = normalizeChallengeSelection({ accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "two-step" });
    assert.equal(normalized.accountId, null);
    assert.equal(normalized.programId, "two-step");
    assert.equal(normalized.accountType, PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
});
