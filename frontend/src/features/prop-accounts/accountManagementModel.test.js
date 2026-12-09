import assert from "node:assert/strict";
import test from "node:test";

import {
    ACCOUNT_LIFECYCLE,
    REGISTRATION_STATUS,
    UNIVERSE_COMPLETENESS,
    VERIFICATION_STATUS,
    buildRegistrationRequest,
    buildRegistrationRequestId,
    ccPropPhaseForPhaseId,
    classifyRegistrationResult,
    classifyUniverseCompleteness,
    classifyVerificationResult,
    deriveAccountLifecycle,
    listManagementAccounts,
    normalizeAccountContext,
    normalizeManagementAccount,
    normalizeUniverse,
    normalizeVerificationStatus,
    validateRegistrationInput,
} from "./accountManagementModel.js";
import {
    ACCOUNT_MANAGEMENT_FIXTURES,
    OLD_TRIAL_ACCOUNT,
    NEW_TRIAL_ACCOUNT,
} from "./accountManagementFixtures.js";

const CATALOG = [
    {
        id: "one-step",
        label: "One-Step",
        status: "CURRENT",
        versions: [
            {
                id: "one-nov04",
                label: "One-Step Nov 4",
                phases: [{ id: "challenge" }, { id: "verification" }, { id: "funded" }],
            },
        ],
        sizes: [{ amount: 10000 }, { amount: 25000 }],
    },
];

/* ------------------------------------------------------------------ *
 * Lifecycle derivation (Phase E).
 * ------------------------------------------------------------------ */
test("CC RETIRED maps to ARCHIVED and is never executable", () => {
    const view = deriveAccountLifecycle({ lifecycleState: "RETIRED" });
    assert.equal(view.state, ACCOUNT_LIFECYCLE.ARCHIVED);
    assert.equal(view.executable, false);
    assert.equal(view.authority, "CC_ACCOUNT_LIFECYCLE");
});

test("CC DISABLED maps to DISCONNECTED", () => {
    const view = deriveAccountLifecycle({ lifecycleState: "DISABLED" });
    assert.equal(view.state, ACCOUNT_LIFECYCLE.DISCONNECTED);
    assert.equal(view.executable, false);
});

test("operator-supplied EXPIRED is preserved and not executable", () => {
    const view = deriveAccountLifecycle({
        lifecycleState: "REGISTERED",
        lifecycle: { state: "EXPIRED", authority: "OPERATOR_SUPPLIED" },
    });
    assert.equal(view.state, ACCOUNT_LIFECYCLE.EXPIRED);
    assert.equal(view.executable, false);
});

test("provider-reported ACTIVE is executable", () => {
    const view = deriveAccountLifecycle({
        lifecycleState: "REGISTERED",
        lifecycle: { state: "ACTIVE", authority: "PROVIDER_REPORTED" },
    });
    assert.equal(view.state, ACCOUNT_LIFECYCLE.ACTIVE);
    assert.equal(view.executable, true);
});

test("stale registered account maps to STALE, not EXPIRED", () => {
    const view = deriveAccountLifecycle({ lifecycleState: "REGISTERED", historical: true });
    assert.equal(view.state, ACCOUNT_LIFECYCLE.STALE);
    // Missing observations never imply expiry.
    assert.notEqual(view.state, ACCOUNT_LIFECYCLE.EXPIRED);
});

test("unknown lifecycle without evidence is UNKNOWN, not ACTIVE", () => {
    const view = deriveAccountLifecycle({});
    assert.equal(view.state, ACCOUNT_LIFECYCLE.UNKNOWN);
    assert.equal(view.executable, false);
});

/* ------------------------------------------------------------------ *
 * Old vs new trial isolation (Phase E).
 * ------------------------------------------------------------------ */
test("old expired trial and new trial are distinct registered identities", () => {
    const oldAccount = normalizeManagementAccount(OLD_TRIAL_ACCOUNT);
    const newAccount = normalizeManagementAccount(NEW_TRIAL_ACCOUNT);
    assert.notEqual(oldAccount.accountId, newAccount.accountId);
    assert.equal(oldAccount.lifecycle.state, ACCOUNT_LIFECYCLE.EXPIRED);
    assert.equal(newAccount.lifecycle.state, ACCOUNT_LIFECYCLE.ACTIVE);
    assert.equal(oldAccount.lifecycle.executable, false);
    assert.equal(newAccount.lifecycle.executable, true);
});

test("expired account is excluded from active listing", () => {
    const active = listManagementAccounts(ACCOUNT_MANAGEMENT_FIXTURES.list, { activeOnly: true });
    const ids = active.map((a) => a.accountId);
    assert.ok(!ids.includes(OLD_TRIAL_ACCOUNT.accountSummary.accountId));
    assert.ok(!ids.includes(ACCOUNT_MANAGEMENT_FIXTURES.archived.accountSummary.accountId));
    assert.ok(ids.includes(NEW_TRIAL_ACCOUNT.accountSummary.accountId));
});

test("archived account is retained and viewable in non-active listing", () => {
    const all = listManagementAccounts(ACCOUNT_MANAGEMENT_FIXTURES.list, { activeOnly: false });
    const archived = all.find((a) => a.lifecycle.state === ACCOUNT_LIFECYCLE.ARCHIVED);
    assert.ok(archived);
    assert.equal(archived.lifecycle.executable, false);
});

/* ------------------------------------------------------------------ *
 * Registration input validation (Phase C).
 * ------------------------------------------------------------------ */
test("FREE TRIAL registration validates without purchased contract metadata", () => {
    const result = validateRegistrationInput({
        accountType: "FREE_TRIAL",
        providerId: "hyrotrader",
        externalAccountRef: "challenge-free-0001",
        accountAlias: "My Trial",
    });
    assert.equal(result.valid, true);
    assert.equal(result.draft.verification, "UNVERIFIED");
    assert.equal(result.draft.programId, null);
});

test("FREE TRIAL registration rejects credential-shaped references", () => {
    const result = validateRegistrationInput({
        accountType: "FREE_TRIAL",
        externalAccountRef: "api_key_abc123secret",
    });
    assert.equal(result.valid, false);
    assert.ok(result.errors.includes("EXTERNAL_ACCOUNT_REFERENCE_INVALID"));
});

test("PAID CHALLENGE registration requires catalog-constrained program/version/size/phase", () => {
    const valid = validateRegistrationInput(
        {
            accountType: "PAID_CHALLENGE",
            externalAccountRef: "challenge-paid-0002",
            programId: "one-step",
            versionId: "one-nov04",
            accountSize: 10000,
            phaseId: "challenge",
        },
        { catalogPrograms: CATALOG },
    );
    assert.equal(valid.valid, true);

    const invalid = validateRegistrationInput(
        {
            accountType: "PAID_CHALLENGE",
            externalAccountRef: "challenge-paid-0003",
            programId: "nonexistent",
            versionId: "one-nov04",
            accountSize: 10000,
            phaseId: "challenge",
        },
        { catalogPrograms: CATALOG },
    );
    assert.equal(invalid.valid, false);
    assert.ok(invalid.errors.includes("CHALLENGE_PROGRAM_UNKNOWN"));
});

test("PAID CHALLENGE registration rejects unknown size", () => {
    const result = validateRegistrationInput(
        {
            accountType: "PAID_CHALLENGE",
            externalAccountRef: "challenge-paid-0004",
            programId: "one-step",
            versionId: "one-nov04",
            accountSize: 999999,
            phaseId: "challenge",
        },
        { catalogPrograms: CATALOG },
    );
    assert.equal(result.valid, false);
    assert.ok(result.errors.includes("ACCOUNT_SIZE_UNKNOWN"));
});

/* ------------------------------------------------------------------ *
 * Registration request building (Phase C).
 * ------------------------------------------------------------------ */
test("FREE TRIAL request maps to CC PROP identity shape with no purchased metadata", () => {
    const draft = validateRegistrationInput({
        accountType: "FREE_TRIAL",
        externalAccountRef: "challenge-free-0001",
        accountAlias: "My Trial",
    }).draft;
    const request = buildRegistrationRequest(draft, { registrationRequestId: "reg_test_1" });
    assert.equal(request.account_type, "PROP");
    assert.equal(request.execution_mode, "EXTERNAL_SIMULATION");
    assert.equal(request.prop_phase, "FREE_TRIAL");
    assert.equal(request.prop_program, "HYROTRADER");
    assert.equal(request.external_binding.binding_key, "challenge-free-0001");
    assert.equal(request.external_binding.status, "UNVERIFIED");
    assert.equal(request.challenge_program, undefined);
    assert.equal(request.account_size, undefined);
});

test("PAID CHALLENGE request maps phase id to CC PropPhase and carries claimed catalog context", () => {
    const draft = validateRegistrationInput(
        {
            accountType: "PAID_CHALLENGE",
            externalAccountRef: "challenge-paid-0002",
            programId: "one-step",
            versionId: "one-nov04",
            accountSize: 10000,
            phaseId: "funded",
        },
        { catalogPrograms: CATALOG },
    ).draft;
    const request = buildRegistrationRequest(draft, { registrationRequestId: "reg_test_2" });
    assert.equal(request.prop_phase, "FUNDED");
    assert.equal(request.challenge_program, "one-step");
    assert.equal(request.contract_version, "one-nov04");
    assert.equal(request.account_size, 10000);
    // Claimed context is never verified identity.
    assert.equal(request.external_binding.status, "UNVERIFIED");
});

test("ccPropPhaseForPhaseId maps challenge/verification/funded", () => {
    assert.equal(ccPropPhaseForPhaseId("challenge"), "CHALLENGE");
    assert.equal(ccPropPhaseForPhaseId("verification"), "VERIFICATION");
    assert.equal(ccPropPhaseForPhaseId("funded"), "FUNDED");
    assert.equal(ccPropPhaseForPhaseId("nonsense"), "UNKNOWN");
});

/* ------------------------------------------------------------------ *
 * Registration result classification (Phase C).
 * ------------------------------------------------------------------ */
test("classifyRegistrationResult distinguishes every outcome", () => {
    assert.equal(classifyRegistrationResult({ status: "VERIFIED" }), REGISTRATION_STATUS.VERIFIED);
    assert.equal(classifyRegistrationResult({ status: "REGISTERED" }), REGISTRATION_STATUS.UNVERIFIED);
    assert.equal(classifyRegistrationResult({ status: "VERIFICATION_PENDING" }), REGISTRATION_STATUS.VERIFICATION_PENDING);
    assert.equal(classifyRegistrationResult({ status: "CONFLICT" }), REGISTRATION_STATUS.DUPLICATE_ACCOUNT);
    assert.equal(classifyRegistrationResult({ code: "IDENTITY_MISMATCH" }), REGISTRATION_STATUS.IDENTITY_MISMATCH);
    assert.equal(classifyRegistrationResult({ code: "UNAVAILABLE" }), REGISTRATION_STATUS.CONNECTION_UNAVAILABLE);
    assert.equal(classifyRegistrationResult({ ok: false, code: "SOMETHING" }), REGISTRATION_STATUS.REGISTRATION_FAILED);
    assert.equal(classifyRegistrationResult(null), REGISTRATION_STATUS.CONNECTION_UNAVAILABLE);
});

/* ------------------------------------------------------------------ *
 * Safe identifiers (Phase C).
 * ------------------------------------------------------------------ */
test("registration request id is safe and unique", () => {
    const a = buildRegistrationRequestId(() => 1000);
    const b = buildRegistrationRequestId(() => 2000);
    assert.ok(/^reg_/.test(a));
    assert.notEqual(a, b);
});

test("normalizeManagementAccount rejects entries without immutable account id", () => {
    assert.equal(normalizeManagementAccount({ accountSummary: { accountId: "not-an-id" } }), null);
    assert.equal(normalizeManagementAccount(null), null);
});

/* ------------------------------------------------------------------ *
 * Provider verification classification (CC verifier contract).
 * ------------------------------------------------------------------ */
test("verification classification separates VERIFIED / NOT_VERIFIED / UNAVAILABLE", () => {
    assert.equal(classifyVerificationResult({ ok: true, status: "VERIFIED" }), VERIFICATION_STATUS.VERIFIED);
    assert.equal(classifyVerificationResult({ ok: false, code: "EXTERNAL_BINDING_UNVERIFIED" }), VERIFICATION_STATUS.NOT_VERIFIED);
    assert.equal(classifyVerificationResult({ ok: false, code: "ACCOUNT_VERIFICATION_UNAVAILABLE" }), VERIFICATION_STATUS.UNAVAILABLE);
    assert.equal(classifyVerificationResult({ ok: false, code: "NETWORK_FAILED" }), VERIFICATION_STATUS.UNAVAILABLE);
    // A missing binding is UNVERIFIED, never a failed match or a verification.
    assert.equal(classifyVerificationResult({ ok: false, code: "EXTERNAL_BINDING_MISSING" }), VERIFICATION_STATUS.UNVERIFIED);
    // A bare status string never promotes to VERIFIED without ok:true.
    assert.notEqual(classifyVerificationResult({ ok: false, status: "VERIFIED" }), VERIFICATION_STATUS.VERIFIED);
    assert.equal(classifyVerificationResult(null), VERIFICATION_STATUS.UNKNOWN);
});

test("bare verification status strings normalize without promotion", () => {
    assert.equal(normalizeVerificationStatus("VERIFIED"), VERIFICATION_STATUS.VERIFIED);
    assert.equal(normalizeVerificationStatus("UNVERIFIED"), VERIFICATION_STATUS.UNVERIFIED);
    assert.equal(normalizeVerificationStatus("UNAVAILABLE"), VERIFICATION_STATUS.UNAVAILABLE);
    assert.equal(normalizeVerificationStatus("RE_EVALUATION_REQUIRED"), VERIFICATION_STATUS.RE_EVALUATION_REQUIRED);
    assert.equal(normalizeVerificationStatus("garbage"), VERIFICATION_STATUS.UNKNOWN);
});

/* ------------------------------------------------------------------ *
 * Universe completeness + account context projection (CC contracts).
 * ------------------------------------------------------------------ */
test("universe completeness maps CC enum to actionable presentation", () => {
    assert.deepEqual(classifyUniverseCompleteness("FULL_PROVIDER_SNAPSHOT"), { label: UNIVERSE_COMPLETENESS.FULL, actionable: true });
    assert.deepEqual(classifyUniverseCompleteness("RESTRICTED_REGISTERED_UNIVERSE"), { label: UNIVERSE_COMPLETENESS.VERIFIED_RESTRICTED, actionable: true });
    assert.deepEqual(classifyUniverseCompleteness("PARTIAL_UNIVERSE"), { label: UNIVERSE_COMPLETENESS.PARTIAL, actionable: false });
    assert.deepEqual(classifyUniverseCompleteness("UNCONFIRMED_NOT_CALLED"), { label: UNIVERSE_COMPLETENESS.UNKNOWN, actionable: false });
    assert.deepEqual(classifyUniverseCompleteness(null), { label: UNIVERSE_COMPLETENESS.UNKNOWN, actionable: false });
});

test("universe projection fails closed without a valid account id", () => {
    assert.equal(normalizeUniverse({ symbols: ["BTCUSDT"] }), null);
    assert.equal(normalizeUniverse(null), null);
});

test("universe projection preserves symbols but never fabricates a complete universe", () => {
    const universe = normalizeUniverse({
        account_id: "acc_20000000000040008000000000000011",
        venue: "HYRO_MCP",
        completeness: "UNCONFIRMED_NOT_CALLED",
        symbols: [],
        authority: "UNCONFIRMED",
        market_data_venue: "KUCOIN_MARKET_OBSERVATION",
    });
    assert.equal(universe.completeness, UNIVERSE_COMPLETENESS.UNKNOWN);
    assert.equal(universe.actionable, false);
    assert.deepEqual(universe.symbols, []);
    assert.equal(universe.marketDataVenue, "KUCOIN_MARKET_OBSERVATION");
});

test("account context preserves execution authority false and external MM/prop-rule authority", () => {
    const context = normalizeAccountContext({
        accountId: "acc_20000000000040008000000000000011",
        displayLabel: "Trial",
        executionAuthority: false,
        verification: "UNVERIFIED",
        moneyManagement: { authority: "EXTERNAL_DEPENDENCY", accountId: "acc_20000000000040008000000000000011" },
        propRules: { authority: "EXTERNAL_DEPENDENCY", accountId: "acc_20000000000040008000000000000011" },
    });
    assert.equal(context.executionAuthority, false);
    assert.equal(context.verification, VERIFICATION_STATUS.UNVERIFIED);
    assert.equal(context.moneyManagementAuthority, "EXTERNAL_DEPENDENCY");
    assert.equal(context.propRulesAuthority, "EXTERNAL_DEPENDENCY");
});

test("account context rejects payloads without an immutable account id", () => {
    assert.equal(normalizeAccountContext({ accountId: "not-an-id" }), null);
    assert.equal(normalizeAccountContext(null), null);
});
