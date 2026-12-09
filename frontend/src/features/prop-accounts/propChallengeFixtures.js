/**
 * PROP CHALLENGE INTEGRATION — isolated test fixtures.
 *
 * Every value here is explicitly labelled SIMULATED / FIXTURE data. These are
 * NOT production accounts, NOT purchased accounts, and NOT live observations.
 * They exist only to exercise the selection, identity-binding and protection
 * projections in isolation, and to drive the isolated browser preview.
 */

export const FIXTURE = Object.freeze({
    simulated: true,
    label: "SIMULATED FIXTURE (NOT A PURCHASED ACCOUNT)",
});

/* ------------------------------------------------------------------ *
 * Registered-account fixtures (mirror the WORK_DD AccountIdentity /
 * AccountRegistryRecord public fields without any credential ref).
 * ------------------------------------------------------------------ */

export const FREE_TRIAL_ACCOUNT = Object.freeze({
    accountSummary: {
        accountId: "acc_20000000000040008000000000000002",
        label: "HyroTrader Free Trial（無料トライアル・フィクスチャ）",
        accountType: "PROP",
        program: "HYROTRADER",
        planId: "free-trial",
        phase: "FREE_TRIAL",
        currency: "USDT",
        platform: "HYRO_MCP",
        environment: "EXTERNAL_SIMULATION",
    },
    connection: { state: "CONNECTED_READ_ONLY" },
    verified: true,
    historical: true,
});

const paidBase = (accountId, label, phase, extra = {}) => Object.freeze({
    accountSummary: {
        accountId,
        label,
        accountType: "PROP",
        program: "HYROTRADER",
        planId: "one-step",
        phase,
        currency: "USDT",
        platform: "BYBIT_DEMO",
        environment: "EXTERNAL_SIMULATION",
    },
    connection: { state: "NOT_CONNECTED" },
    ...extra,
});

/* Two distinct accounts sharing the same program (one-step), contract version,
   account size and phase — the exact "not sufficient to identify" case. */
export const PAID_CHALLENGE_ACCOUNT_A = paidBase(
    "acc_30000000000040008000000000000003",
    "HyroTrader One-Step 10K A（フィクスチャ）",
    "CHALLENGE",
    { contractVersion: "one-nov04", accountSize: 10000 },
);

export const PAID_CHALLENGE_ACCOUNT_B = paidBase(
    "acc_30000000000040008000000000000004",
    "HyroTrader One-Step 10K B（フィクスチャ）",
    "CHALLENGE",
    { contractVersion: "one-nov04", accountSize: 10000 },
);

export const PAID_CHALLENGE_ACCOUNT_VERIFIED = paidBase(
    "acc_30000000000040008000000000000005",
    "HyroTrader One-Step 10K Verified（フィクスチャ）",
    "CHALLENGE",
    { contractVersion: "one-nov04", accountSize: 10000, verified: true },
);

export const PAID_CHALLENGE_ACCOUNT_HISTORICAL = paidBase(
    "acc_30000000000040008000000000000006",
    "HyroTrader One-Step 10K Historical（フィクスチャ）",
    "CHALLENGE",
    { contractVersion: "one-nov04", accountSize: 10000, historical: true },
);

export const PAID_CHALLENGE_ACCOUNT_FUNDED = paidBase(
    "acc_30000000000040008000000000000007",
    "HyroTrader One-Step 10K Funded（フィクスチャ）",
    "FUNDED",
    { contractVersion: "public-current", accountSize: 10000 },
);

export const REGISTERED_ACCOUNTS = Object.freeze([
    FREE_TRIAL_ACCOUNT,
    PAID_CHALLENGE_ACCOUNT_A,
    PAID_CHALLENGE_ACCOUNT_B,
    PAID_CHALLENGE_ACCOUNT_VERIFIED,
    PAID_CHALLENGE_ACCOUNT_HISTORICAL,
    PAID_CHALLENGE_ACCOUNT_FUNDED,
]);

/* ------------------------------------------------------------------ *
 * Protection status read-model fixtures (WORK_DD Runtime shape).
 * ------------------------------------------------------------------ */

export const PROTECTION_NOT_APPLIED = Object.freeze({
    runtimeApplicationStatus: "NOT_APPLIED",
    evaluationStatus: "NOT_CONFIGURED",
    dataFreshness: "UNKNOWN",
    accountContext: "UNVERIFIED",
});

export const PROTECTION_APPLIED_SAFE = Object.freeze({
    runtimeApplicationStatus: "APPLIED",
    evaluationStatus: "CONFIGURED",
    dataFreshness: "FRESH",
    accountContext: "VERIFIED",
    protectionEnabled: true,
    protectionId: "prot-fixture-1",
    protectionConfigRevision: 3,
    appliedAt: "2026-11-28T07:00:00Z",
    contractVersion: "one-nov04",
    trustedDailyLimit: 4,
    trustedMaximumLimit: 8,
    daily: { stop: 3.6, warning: 3.24, buffer: 0.4, enabled: true, warningEnabled: true, state: "SAFE" },
    maximum: { stop: 7.2, warning: 6.48, buffer: 0.8, enabled: true, warningEnabled: true, state: "SAFE" },
    exitOnStop: true,
    warningStatus: "NONE",
    entryBlockStatus: "ALLOWED",
    positionProtectionStatus: "INACTIVE",
    exposure: "FLAT",
    protectiveExitState: "IDLE",
    stopReason: null,
    stopTriggeredAt: null,
    releaseCondition: null,
    restartEligible: true,
});

export const PROTECTION_APPLIED_WARNING = Object.freeze({
    ...PROTECTION_APPLIED_SAFE,
    warningStatus: "WARNING",
    entryBlockStatus: "ALLOWED",
    daily: { ...PROTECTION_APPLIED_SAFE.daily, state: "WARNING" },
});

export const PROTECTION_APPLIED_ENTRY_BLOCK = Object.freeze({
    ...PROTECTION_APPLIED_SAFE,
    warningStatus: "WARNING",
    entryBlockStatus: "BLOCKED",
    daily: { ...PROTECTION_APPLIED_SAFE.daily, state: "ENTRY_BLOCKED" },
});

export const PROTECTION_APPLIED_POSITION = Object.freeze({
    ...PROTECTION_APPLIED_SAFE,
    positionProtectionStatus: "ACTIVE",
    exposure: "OPEN",
    protectiveExitState: "PROTECTIVE_CLOSE_SUCCEEDED",
});

export const PROTECTION_STOPPED = Object.freeze({
    ...PROTECTION_APPLIED_SAFE,
    warningStatus: "WARNING",
    entryBlockStatus: "BLOCKED",
    positionProtectionStatus: "INACTIVE",
    exposure: "FLAT",
    protectiveExitState: "PROTECTIVE_CLOSE_SUCCEEDED",
    stopReason: "DAILY_LOSS_STOP",
    stopTriggeredAt: "2026-11-28T06:30:00Z",
    releaseCondition: "NEXT_UTC_DAY_RESET",
    restartEligible: false,
    daily: { ...PROTECTION_APPLIED_SAFE.daily, state: "STOPPED" },
});

export const PROTECTION_FIXTURES = Object.freeze({
    notApplied: PROTECTION_NOT_APPLIED,
    appliedSafe: PROTECTION_APPLIED_SAFE,
    appliedWarning: PROTECTION_APPLIED_WARNING,
    appliedEntryBlock: PROTECTION_APPLIED_ENTRY_BLOCK,
    appliedPosition: PROTECTION_APPLIED_POSITION,
    stopped: PROTECTION_STOPPED,
});

/* ------------------------------------------------------------------ *
 * A verified identity (mirrors the observation/saved-snapshot contract).
 * ------------------------------------------------------------------ */

export const VERIFIED_FREE_TRIAL_IDENTITY = Object.freeze({
    accountId: null,
    identityVerified: true,
    propPhase: "FREE_TRIAL",
    accountScope: "CURRENT_TRIAL_ONLY",
});

export const VERIFIED_PAID_IDENTITY = Object.freeze({
    accountId: "acc_30000000000040008000000000000005",
    identityVerified: true,
    propPhase: "CHALLENGE",
    accountScope: "PAID_CHALLENGE",
});
