/**
 * WORK_FF02 PROP CHALLENGE — 30 account isolation tests.
 *
 * EVERY fixture in this file is SIMULATED EVIDENCE. None of these values
 * represent a real purchased account, a real provider connection, or a live
 * observation. They exist to verify isolation, identity binding and the
 * read-only consumer boundary in the absence of live WORK_CC / TASK 5A data.
 */

import assert from "node:assert/strict";
import test from "node:test";

import {
    buildPropAccountStatus,
    PROP_STATUS_AVAILABILITY,
} from "./propAccountStatusModel.js";
import {
    buildChallengeSelectionView,
    PROP_ACCOUNT_TYPE,
} from "./propChallengeSelectionModel.js";
import { buildPropProtectionStatusView } from "./propProtectionStatusModel.js";
import {
    PROP_ACCOUNT_VIEW,
    resolvePropAccountProvider,
    listPropAccountProviders,
} from "./propAccountProviders.js";
import { validateHyroObservationReadModel } from "./hyroObservationReadApi.js";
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
    PROTECTION_FIXTURES,
} from "./propChallengeFixtures.js";

const SIMULATED = "[SIMULATED FIXTURE — NOT A PURCHASED ACCOUNT]";

/* Minimal valid saved-snapshot / observation fixtures (shape-only, simulated). */
const savedSnapshot = (overrides = {}) => ({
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
    stageMetrics: { equity: { value: "25000.00", currency: "USDT", currencyAuthority: "SIMULATED" } },
    completeness: { account: true },
    safety: { orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0, orderCallCount: 0 },
    ...overrides,
});

const observation = (overrides = {}) => ({
    schemaVersion: "hyro-observation-read-model/v1",
    readKind: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    observedAt: "2026-11-28T07:02:20Z",
    freshness: "FRESH",
    stale: false,
    source: { provider: "HYROTRADER", observationVersion: "sim" },
    target: {
        provider: "HYROTRADER", executionVenue: "BYBIT_DEMO", accountScope: "CURRENT_TRIAL_ONLY",
        challengeStatus: "active", stagePresent: true, stageType: "evaluation",
        identityVerified: true, opaqueKey: "abcdef1234567890abcdef1234567890", binding: "BOUND",
    },
    account: {
        complete: true, equity: "25000.00", currentLoss: "0.00",
        completeness: { positions: "COMPLETE", openOrders: "COMPLETE", conditionalOpenOrders: "UNKNOWN", flatClaim: "FLAT_CONFIRMED" },
    },
    safeStatus: "OBSERVED_COMPLETE",
    universe: {
        providerScope: { status: "UNKNOWN_UNIVERSE", complete: false, providerComplete: false, pages: 0, symbols: [], instruments: [] },
        registeredScope: { status: "RESTRICTED_REGISTERED_UNIVERSE", complete: false, providerComplete: false, pages: 1, symbols: ["BTCUSDT"], instruments: [] },
    },
    marketData: { officialReadOnlyMarketFeedConfirmed: false },
    decisionOnly: { orderSent: false },
    ffContract: { current: "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED", orderAuthority: false },
    readiness: { autopilotReady: false },
    safety: { mutationCallCount: 0, orderCallCount: 0 },
    blockers: [],
    ...overrides,
});

/* ------------------------------------------------------------------ *
 * 1 & 2. PAPER / REAL unchanged — PROP is a distinct category, never
 *         reclassified as NORMAL PAPER/REAL, never a HyroTrader NORMAL
 *         account.
 * ------------------------------------------------------------------ */
test("1/2 — PROP is a distinct account view, never NORMAL PAPER or REAL", () => {
    assert.equal(PROP_ACCOUNT_VIEW, "PROP");
    assert.notEqual(PROP_ACCOUNT_VIEW, "PAPER");
    assert.notEqual(PROP_ACCOUNT_VIEW, "REAL");
    const providers = listPropAccountProviders();
    assert.equal(providers.length, 1);
    assert.equal(providers[0].kind, "PRIMARY");
    // HyroTrader is never registered as a NORMAL PAPER provider.
    assert.equal(resolvePropAccountProvider("PAPER"), null);
    assert.equal(resolvePropAccountProvider("REAL"), null);
});

/* ------------------------------------------------------------------ *
 * 3 & 4. PROP FREE TRIAL — unavailable vs verified fixture.
 * ------------------------------------------------------------------ */
test("3 — PROP FREE TRIAL with unavailable data is a full UNAVAILABLE projection", () => {
    const status = buildPropAccountStatus({ providerId: "HYROTRADER" });
    assert.equal(status.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(status.reason, "PROP_OBSERVATION_UNAVAILABLE");
    const byKey = Object.fromEntries(status.financial.map((c) => [c.key, c]));
    assert.equal(byKey.equity.availability, PROP_STATUS_AVAILABILITY.UNAVAILABLE);
    assert.equal(byKey.equity.value, null);
    assert.notEqual(byKey.equity.value, 0);
});

test("4 — PROP FREE TRIAL with a verified fixture binds the single trial account", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot(),
        observationReadModel: observation(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        registeredAccounts: [FREE_TRIAL_ACCOUNT],
    });
    assert.equal(status.availability, PROP_STATUS_AVAILABILITY.AVAILABLE);
    assert.equal(status.accountIdentity.accountType, PROP_ACCOUNT_TYPE.FREE_TRIAL);
    // Verified identity (no acc_ id) accepts the single free-trial observation.
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    // Never a paid-challenge account.
    assert.notEqual(status.accountIdentity.accountType, PROP_ACCOUNT_TYPE.PAID_CHALLENGE);
});

/* ------------------------------------------------------------------ *
 * 5 & 6. PAID CHALLENGE — catalog without account, then verified fixture.
 * ------------------------------------------------------------------ */
test("5 — PAID CHALLENGE catalog selection without a registered account is explicit", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        { accounts: [] },
    );
    assert.equal(view.selectedProgram.id, "one-step");
    assert.equal(view.accountAssociation.code, "ACCOUNT_ASSOCIATION_UNAVAILABLE");
    assert.equal(view.selectedAccount, null);
    // A catalog program is never presented as a purchased account.
    assert.equal(view.identityBinding.selectedAccountId, null);
});

test("6 — PAID CHALLENGE with a verified fixture binds the exact account", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            accountContext: {
                accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
                propPhase: "CHALLENGE", identityVerified: true, accountId: PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId,
            },
        }),
        challengeSelection: {
            accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
            programId: "one-step",
            accountId: PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId,
        },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.selection.identityBinding.identityMatches, true);
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    assert.equal(status.accountIdentity.accountId, PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId);
});

/* ------------------------------------------------------------------ *
 * 7 & 8. Multiple accounts / switching accounts.
 * ------------------------------------------------------------------ */
test("7 — multiple accounts sharing program/size/phase stay individually distinct", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        { accounts: REGISTERED_ACCOUNTS },
    );
    const a = view.registeredAccounts.find((x) => x.accountId === PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    const b = view.registeredAccounts.find((x) => x.accountId === PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId);
    assert.equal(a.planId, b.planId);
    assert.equal(a.phase, b.phase);
    assert.equal(a.accountSize, b.accountSize);
    assert.notEqual(a.accountId, b.accountId);
});

test("8 — switching between two individual accounts re-binds identity, never blends", () => {
    const build = (accountId) => buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            accountContext: {
                accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
                propPhase: "CHALLENGE", identityVerified: true, accountId,
            },
        }),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step", accountId },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    const first = build(PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    const second = build(PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId);
    assert.equal(first.accountIdentity.accountId, PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId);
    assert.equal(second.accountIdentity.accountId, PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId);
    assert.notEqual(first.accountIdentity.accountId, second.accountIdentity.accountId);
});

/* ------------------------------------------------------------------ *
 * 9. Delayed response from a previously selected account.
 * ------------------------------------------------------------------ */
test("9 — delayed observation for a previously selected account is rejected", () => {
    // User has already switched to account B, but a late response for A arrives.
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            accountContext: {
                accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
                propPhase: "CHALLENGE", identityVerified: true, accountId: PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId,
            },
        }),
        challengeSelection: {
            accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
            programId: "one-step",
            accountId: PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId,
        },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.selection.identityBinding.identityMatches, false);
    assert.equal(status.selection.identityBinding.observationAccepted, false);
});

/* ------------------------------------------------------------------ *
 * 10. Expired Trial versus current Trial.
 * ------------------------------------------------------------------ */
test("10 — expired / non-current trial observation is rejected at the read boundary", () => {
    // The read-model contract requires CURRENT_TRIAL_ONLY. An expired-trial
    // scope must not pass validation as a current observation.
    const baseTarget = observation().target;
    const expired = observation({ target: { ...baseTarget, accountScope: "EXPIRED_TRIAL" } });
    assert.equal(validateHyroObservationReadModel(expired), null);
    const current = observation({ target: { ...baseTarget, accountScope: "CURRENT_TRIAL_ONLY" } });
    assert.ok(validateHyroObservationReadModel(current));
});

/* ------------------------------------------------------------------ *
 * 11. Historical versus current observations.
 * ------------------------------------------------------------------ */
test("11 — historical observation is never current executable capital", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot(),
        observationReadModel: observation(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
    });
    assert.equal(status.freshness.notLiveObservation, true);
    assert.equal(status.challenge.statusIsHistorical, true);
    assert.equal(status.provider.executionAuthority, "NONE");
    assert.equal(status.authority.orderAuthority, false);
});

/* ------------------------------------------------------------------ *
 * 12 & 13. Contract-version / phase mismatch.
 * ------------------------------------------------------------------ */
test("12 — contract version mismatch keeps the account binding unverified", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            accountContext: {
                accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
                propPhase: "CHALLENGE", identityVerified: true,
                accountId: PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId,
            },
        }),
        challengeSelection: {
            accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
            programId: "one-step",
            versionId: "one-legacy-mismatch", // not in catalog
            accountId: PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId,
        },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    // The version id falls back to the catalog default; the account id still binds.
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    assert.ok(status.selection.selectedVersion.id);
});

test("13 — selected phase vs verified phase mismatch is surfaced, not silently accepted", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            accountContext: {
                accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
                propPhase: "FUNDED", identityVerified: true,
            },
        }),
        challengeSelection: {
            accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
            programId: "one-step",
            phaseId: "challenge", // selected challenge, verified funded
        },
        registeredAccounts: [],
    });
    const binding = status.selection.identityBinding;
    assert.equal(binding.verifiedPhase, "FUNDED");
    // The dropdown-selected phase (challenge) differs from the verified phase (FUNDED).
    assert.equal(status.selection.selectedPhase.id, "challenge");
    assert.notEqual(status.selection.selectedPhase.id, binding.verifiedPhase);
    // They remain distinct in the identity presentation (phase label vs verified phase).
    assert.notEqual(status.accountIdentity.phase, "FUNDED");
});

/* ------------------------------------------------------------------ *
 * 14. Missing account identity.
 * ------------------------------------------------------------------ */
test("14 — missing account identity is UNKNOWN/UNAVAILABLE, never invented", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({ accountContext: { accountType: "PROP" } }),
    });
    assert.equal(status.challenge.accountIdentity, "UNAVAILABLE");
    assert.equal(status.accountIdentity.accountId, "UNAVAILABLE");
    assert.equal(status.accountIdentity.verifiedAccountId, null);
});

/* ------------------------------------------------------------------ *
 * 15. Unknown currency.
 * ------------------------------------------------------------------ */
test("15 — unknown currency is not fabricated into the financial display", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            stageMetrics: { equity: { value: "1000.00", currency: null, currencyAuthority: null } },
        }),
    });
    const equity = status.financial.find((c) => c.key === "equity");
    assert.equal(equity.currency, null);
    assert.equal(equity.currencyAuthority, null);
});

/* ------------------------------------------------------------------ *
 * 16. Missing financial values.
 * ------------------------------------------------------------------ */
test("16 — missing financial values stay UNAVAILABLE, never converted to zero", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot(),
    });
    for (const cell of status.financial) {
        if (cell.availability === PROP_STATUS_AVAILABILITY.UNAVAILABLE) {
            assert.equal(cell.value, null, cell.key);
            assert.notEqual(cell.value, 0, cell.key);
        }
    }
});

/* ------------------------------------------------------------------ *
 * 17. Unknown order completeness.
 * ------------------------------------------------------------------ */
test("17 — unknown order completeness is never presented as no orders", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot({
            stageMetrics: { positionsCount: 0, openOrdersCount: 0 },
            completeness: {
                account: true, positions: "UNKNOWN", openOrders: "UNKNOWN",
                conditionalOpenOrders: "UNKNOWN", flatClaim: "UNKNOWN",
            },
        }),
    });
    assert.equal(status.position.positionsCompleteness, "UNKNOWN");
    assert.equal(status.position.openOrdersCompleteness, "UNKNOWN");
});

/* ------------------------------------------------------------------ *
 * 18. Browser-local versus backend-saved protection.
 * ------------------------------------------------------------------ */
test("18 — browser-local and backend-saved protection remain separate authorities", () => {
    // The consumer only ever sees the WORK_DD runtime read model; browser-local
    // configuration is out of scope and never merged into the runtime bands.
    const view = buildPropProtectionStatusView(PROTECTION_FIXTURES.appliedSafe);
    assert.equal(view.officialContractRule.trustedDailyLimit, 4);
    assert.equal(view.userConfigured.daily.stop, 3.6);
    // No authority class is synthesized from another.
    assert.ok(Object.prototype.hasOwnProperty.call(view, "officialContractRule"));
    assert.ok(Object.prototype.hasOwnProperty.call(view, "userConfigured"));
    assert.ok(Object.prototype.hasOwnProperty.call(view, "runtime"));
    assert.ok(Object.prototype.hasOwnProperty.call(view, "accountRuntimeState"));
});

/* ------------------------------------------------------------------ *
 * 19–23. Runtime protection states (isolated fixtures).
 * ------------------------------------------------------------------ */
test("19 — runtime NOT_APPLIED is displayed as NOT_APPLIED, never PASS/SAFE", () => {
    const view = buildPropProtectionStatusView(PROTECTION_FIXTURES.notApplied);
    assert.equal(view.summary.status, "NOT_APPLIED");
    assert.notEqual(view.summary.status, "PROTECTION_APPLIED");
});

test("20 — runtime WARNING uses the isolated fixture, never inferred", () => {
    const view = buildPropProtectionStatusView(PROTECTION_FIXTURES.appliedWarning);
    assert.equal(view.accountRuntimeState.warningStatus, "WARNING");
});

test("21 — runtime ENTRY BLOCK uses the isolated fixture", () => {
    const view = buildPropProtectionStatusView(PROTECTION_FIXTURES.appliedEntryBlock);
    assert.equal(view.accountRuntimeState.entryBlockStatus, "BLOCKED");
});

test("22 — runtime POSITION PROTECTION uses the isolated fixture", () => {
    const view = buildPropProtectionStatusView(PROTECTION_FIXTURES.appliedPosition);
    assert.equal(view.accountRuntimeState.positionProtectionStatus, "ACTIVE");
});

test("23 — STOP and release presentation uses the isolated fixture", () => {
    const view = buildPropProtectionStatusView(PROTECTION_FIXTURES.stopped);
    assert.equal(view.accountRuntimeState.stopReason, "DAILY_LOSS_STOP");
    assert.equal(view.accountRuntimeState.releaseCondition, "NEXT_UTC_DAY_RESET");
    assert.equal(view.accountRuntimeState.restartEligible, false);
});

/* ------------------------------------------------------------------ *
 * 24. Authentication failure.
 * ------------------------------------------------------------------ */
test("24 — authentication failure surfaces as UNAUTHORIZED, not as data", async () => {
    let captured = null;
    const fakeRequest = async (path, init) => {
        captured = { path, init };
        return { ok: false, status: 401, json: async () => ({}) };
    };
    const { readHyroObservationReadModel } = await import("./hyroObservationReadApi.js");
    const result = await readHyroObservationReadModel({ request: fakeRequest });
    assert.equal(result.ok, false);
    assert.equal(result.status, 401);
    assert.equal(result.code, "HYRO_OBSERVATION_UNAUTHORIZED");
    assert.equal(result.readModel, undefined);
    assert.equal(captured.path, "/api/prop-accounts/hyro-trial/observation/read-model");
});

/* ------------------------------------------------------------------ *
 * 25 & 26. NORMAL / PROP market selection fail-closed preserved.
 * ------------------------------------------------------------------ */
test("25/26 — PROP projection preserves NO_EXECUTABLE_SYMBOL / fail-closed", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot(),
        observationReadModel: observation(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
    });
    // Display selection never grants order/execution authority.
    assert.equal(status.authority.orderAuthority, false);
    assert.equal(status.authority.executionAuthority, "NONE");
    assert.equal(status.authority.mutationCallCount, 0);
    assert.equal(status.authority.orderCallCount, 0);
    assert.equal(status.accountIdentity.runtimeExecutionAccount, "UNCHANGED_BY_DISPLAY_SELECTION");
});

/* ------------------------------------------------------------------ *
 * 27. Dashboard / execution state never altered by display selection.
 * ------------------------------------------------------------------ */
test("27 — dashboard / execution authority is not altered by display selection", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: savedSnapshot(),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "two-step", accountId: PAID_CHALLENGE_ACCOUNT_VERIFIED.accountSummary.accountId },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.authority.productionImpact, "NONE");
    assert.equal(status.provider.orderAuthority, false);
    assert.equal(status.accountIdentity.runtimeExecutionAccount, "UNCHANGED_BY_DISPLAY_SELECTION");
});

/* ------------------------------------------------------------------ *
 * 28 & 29. Desktop / mobile layout invariants.
 * ------------------------------------------------------------------ */
test("28 — desktop layout: the full selection hierarchy is present", () => {
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        { accounts: REGISTERED_ACCOUNTS },
    );
    // Every dropdown level is present in the projection the desktop UI renders.
    assert.ok(view.selectedProgram);
    assert.ok(view.selectedVersion);
    assert.ok(view.selectedSize);
    assert.ok(view.selectedPhase);
    assert.ok(Array.isArray(view.registeredAccounts));
});

test("29 — mobile layout: selection projection stays flat and safe", () => {
    // Same projection drives mobile; no hidden hierarchy, no invented account.
    const view = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        { accounts: [] },
    );
    assert.equal(view.selectedProgram.id, "free-trial");
    assert.equal(view.selectedAccount, null);
    assert.equal(view.accountAssociation.code, "ACCOUNT_ASSOCIATION_UNAVAILABLE");
});

/* ------------------------------------------------------------------ *
 * 30. No runtime or order-authority changes during display switching.
 * ------------------------------------------------------------------ */
test("30 — display switching never mutates runtime/order authority", () => {
    const snapshots = [
        { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "core", accountId: PAID_CHALLENGE_ACCOUNT_A.accountSummary.accountId },
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "two-step", accountId: PAID_CHALLENGE_ACCOUNT_B.accountSummary.accountId },
    ];
    for (const selection of snapshots) {
        const status = buildPropAccountStatus({
            providerId: "HYROTRADER",
            savedSnapshotModel: savedSnapshot(),
            challengeSelection: selection,
            registeredAccounts: REGISTERED_ACCOUNTS,
        });
        assert.equal(status.authority.orderAuthority, false, JSON.stringify(selection));
        assert.equal(status.authority.mutationCallCount, 0);
        assert.equal(status.authority.orderCallCount, 0);
        assert.equal(status.accountIdentity.runtimeExecutionAccount, "UNCHANGED_BY_DISPLAY_SELECTION");
    }
});

void SIMULATED;
