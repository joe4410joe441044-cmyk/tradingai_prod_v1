/**
 * WORK_FF02 MARKET INTELLIGENCE & PROP ACCOUNT CONTEXT INTEGRATION
 * — targeted regression coverage (Phase F).
 *
 * Every fixture here is SIMULATED EVIDENCE. None of these values represent a
 * real purchased account, a live provider connection, or executable capital.
 * They verify the display-only account-context boundary between ACCOUNT STATUS
 * and MARKET INTELLIGENCE, and that historical / unverified PROP data never
 * becomes executable market selection.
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
import {
    buildHyroSavedSnapshotModel,
    snapshotToAmsStatus,
} from "./hyroSavedSnapshot.js";
import {
    ACCOUNT_MODE,
    resolveProviderContext,
} from "../market-selection/providerMarketSelection.js";
import {
    FREE_TRIAL_ACCOUNT,
    PAID_CHALLENGE_ACCOUNT_HISTORICAL,
    REGISTERED_ACCOUNTS,
} from "./propChallengeFixtures.js";

const SIMULATED = "[SIMULATED FIXTURE — NOT A PURCHASED ACCOUNT]";

/* Minimal valid free-trial saved snapshot (CURRENT_TRIAL_ONLY, no acc_ id). */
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
    stageMetrics: {
        available: true,
        authority: "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
        equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "SIMULATED" },
        currentLoss: { value: "0.165474426365", currency: "USDT", currencyAuthority: "SIMULATED" },
        violations: 0, positionsCount: 0, openOrdersCount: 0,
    },
    completeness: {
        account: true, positions: "COMPLETE", openOrders: "COMPLETE",
        conditionalOpenOrders: "UNKNOWN", flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE",
        propRuleAuthority: "UNAVAILABLE", accountInstrumentAuthority: "UNAVAILABLE",
        marketDataAuthority: "UNAVAILABLE",
    },
    marketSelection: {
        status: "NO_EXECUTABLE_SYMBOL", selectedSymbol: null, orderAuthority: false, executionAuthority: "NONE",
        universeCompleteness: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0, universeCountIsVerifiedEmpty: false,
        propRuleAuthority: "UNAVAILABLE", accountInstrumentAuthority: "UNAVAILABLE",
        marketDataAvailable: false, marketDataSource: "BYBIT_DEMO_PUBLIC",
        mmEntryLocked: true, requiresExecutionTimeRevalidation: true,
        reasons: ["UNIVERSE_COMPLETENESS_UNKNOWN", "PROP_AUTHORITY_UNAVAILABLE"],
    },
    safety: { orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0, orderCallCount: 0, productionImpact: "NONE" },
    ...overrides,
});

/* ------------------------------------------------------------------ *
 * 1. NORMAL / PROP provider context is distinct and never cross-mapped.
 * ------------------------------------------------------------------ */
test("NORMAL/KuCoin and PROP/HyroTrader provider contexts are distinct", () => {
    const normal = resolveProviderContext(ACCOUNT_MODE.NORMAL);
    const prop = resolveProviderContext(ACCOUNT_MODE.PROP);
    assert.equal(normal.provider, "KUCOIN");
    assert.equal(normal.isProp, false);
    assert.equal(prop.provider, "HYROTRADER");
    assert.equal(prop.isProp, true);
    assert.notEqual(normal.provider, prop.provider);
});

/* ------------------------------------------------------------------ *
 * 2. CURRENT_TRIAL_ONLY scope is NOT a registered individual account
 *    identity. The trial observation is accepted for display but carries
 *    no acc_ id, so it can never bind to a paid-challenge account.
 * ------------------------------------------------------------------ */
test("CURRENT_TRIAL_ONLY is accepted for the single trial, but is not an acc_ account identity", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: buildHyroSavedSnapshotModel(freeTrialSnapshot()),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
        registeredAccounts: [FREE_TRIAL_ACCOUNT],
    });
    const binding = status.selection.identityBinding;
    // Accepted for the single free-trial account (display only)…
    assert.equal(binding.observationAccepted, true);
    // …but no immutable acc_ id exists, so it is NOT an individual identity.
    assert.equal(binding.verifiedAccountId, null);
    assert.equal(binding.selectedAccountId, null);
    // The trial observation must not match a paid account identity.
    const paidView = buildChallengeSelectionView(
        { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step" },
        { accounts: REGISTERED_ACCOUNTS },
    );
    assert.notEqual(paidView.identityBinding.observationAccepted, true);
});

/* ------------------------------------------------------------------ *
 * 3. Missing official universe -> NO_EXECUTABLE_SYMBOL (fail-closed).
 * ------------------------------------------------------------------ */
test("missing official universe fails closed to NO_EXECUTABLE_SYMBOL", () => {
    const model = buildHyroSavedSnapshotModel(freeTrialSnapshot());
    const ams = snapshotToAmsStatus(model);
    assert.equal(ams.providerSelection.selectedSymbol, null);
    assert.equal(ams.activeSymbol, null);
    assert.equal(ams.executionEligibility.status, "NO_EXECUTABLE_SYMBOL");
    assert.equal(ams.providerSelection.universeCompleteness, "UNKNOWN");
    assert.equal(ams.providerSelection.universeInstrumentCount, 0);
    assert.equal(ams.providerSelection.universeCountIsVerifiedEmpty, false);
});

/* ------------------------------------------------------------------ *
 * 4. Missing PROP rule authority -> non-executable, never synthesized.
 * ------------------------------------------------------------------ */
test("missing PROP rule authority keeps selection non-executable", () => {
    const model = buildHyroSavedSnapshotModel(freeTrialSnapshot());
    const ams = snapshotToAmsStatus(model);
    assert.equal(ams.providerSelection.propRuleAuthority, "UNAVAILABLE");
    assert.equal(ams.providerSelection.orderAuthority, false);
    assert.equal(ams.providerSelection.executionAuthority, "NONE");
    assert.equal(ams.providerSelection.mmEntryLocked, true);
    assert.equal(ams.executionEligibility.orderAuthority, false);
});

/* ------------------------------------------------------------------ *
 * 5. Historical equity is never promoted into executable capital.
 * ------------------------------------------------------------------ */
test("historical equity is never executable capital or market-selection authority", () => {
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: buildHyroSavedSnapshotModel(freeTrialSnapshot()),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL },
    });
    assert.equal(status.freshness.notLiveObservation, true);
    assert.equal(status.provider.executionAuthority, "NONE");
    assert.equal(status.authority.orderAuthority, false);
    const equity = status.financial.find((cell) => cell.key === "equity");
    assert.equal(equity.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
    // The saved-snapshot AMS projection never exposes executable capital.
    const ams = snapshotToAmsStatus(buildHyroSavedSnapshotModel(freeTrialSnapshot()));
    assert.equal(ams.capitalEligibility.status, "UNAVAILABLE");
    assert.equal(ams.executionEligibility.availability, "UNAVAILABLE");
});

/* ------------------------------------------------------------------ *
 * 6. No cross-provider selection leakage: a NORMAL KuCoin symbol is never
 *    substituted for an unverified HyroTrader universe.
 * ------------------------------------------------------------------ */
test("KuCoin NORMAL selection is never substituted for PROP HyroTrader", () => {
    const propContext = resolveProviderContext(ACCOUNT_MODE.PROP);
    const normalContext = resolveProviderContext(ACCOUNT_MODE.NORMAL);
    assert.equal(propContext.accountContextLabel, "PROP / HyroTrader");
    assert.notEqual(propContext.accountContextLabel, normalContext.accountContextLabel);
    // The saved-snapshot AMS projection has no executable symbol to leak.
    const ams = snapshotToAmsStatus(buildHyroSavedSnapshotModel(freeTrialSnapshot()));
    assert.equal(ams.providerSelection.provider, "HYROTRADER");
    assert.equal(ams.providerSelection.selectedSymbol, null);
    assert.equal(ams.executionEligibility.selectedSymbol, null);
});

/* ------------------------------------------------------------------ *
 * 7. A matched historical PAID account still fails closed on missing
 *    universe / rule authority — history is not executable authority.
 * ------------------------------------------------------------------ */
test("matched historical paid account remains non-executable", () => {
    const accountId = PAID_CHALLENGE_ACCOUNT_HISTORICAL.accountSummary.accountId;
    const snapshot = freeTrialSnapshot({
        accountContext: {
            accountType: "PROP", accountScope: "PAID_CHALLENGE", propProgram: "HYROTRADER",
            propPhase: "CHALLENGE", identityVerified: true, accountId,
        },
    });
    const status = buildPropAccountStatus({
        providerId: "HYROTRADER",
        savedSnapshotModel: buildHyroSavedSnapshotModel(snapshot),
        challengeSelection: { accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, programId: "one-step", accountId },
        registeredAccounts: REGISTERED_ACCOUNTS,
    });
    assert.equal(status.selection.identityBinding.observationAccepted, true);
    assert.equal(status.authority.executionAuthority, "NONE");
    assert.equal(status.authority.orderAuthority, false);
    assert.equal(status.accountIdentity.runtimeExecutionAccount, "UNCHANGED_BY_DISPLAY_SELECTION");
    const equity = status.financial.find((cell) => cell.key === "equity");
    assert.equal(equity.availability, PROP_STATUS_AVAILABILITY.HISTORICAL);
});

void SIMULATED;
