/**
 * WORK FF02 — ACCOUNT MANAGEMENT isolated fixtures.
 *
 * Every value here is explicitly labelled SIMULATED / FIXTURE data and is
 * used ONLY by the isolated preview and tests. These are NOT production
 * accounts, NOT purchased accounts, and NOT live observations.
 *
 * The lifecycle evidence below mirrors the operator-supplied defect:
 *   - OLD TRIAL: observed 2026-11-28, historical equity 24,999.83 USDT,
 *     provider-reported loss ~0.17 USDT, challenge ACTIVE/evaluation at
 *     observation time — now EXPIRED (operator-supplied reconciliation,
 *     pending CC lifecycle authority).
 *   - NEW TRIAL: created 2026-12-05, displayed balance 25K USDT, trading days
 *     0/5, profit 0, loss 0, a different external identifier. Presented as a
 *     SEPARATE registered identity; never inherits the old trial's metrics.
 */

export const FIXTURE = Object.freeze({
    simulated: true,
    label: "SIMULATED FIXTURE (NOT A PURCHASED ACCOUNT)",
});

const account = (accountId, { label, phase, externalAccountRef, lifecycle, lifecycleState, alias = null, connection = "CONNECTED_READ_ONLY", verified = true, historical = false, observation = null }) => Object.freeze({
    accountSummary: {
        accountId,
        label,
        accountType: "PROP",
        program: "HYROTRADER",
        planId: phase === "FREE_TRIAL" ? "free-trial" : "one-step",
        phase,
        currency: "USDT",
        platform: phase === "FREE_TRIAL" ? "HYRO_MCP" : "BYBIT_DEMO",
        environment: "EXTERNAL_SIMULATION",
        externalAccountRef,
        alias,
        ...(phase !== "FREE_TRIAL" ? { contractVersion: "one-nov04", accountSize: 10000 } : {}),
    },
    connection: { state: connection },
    lifecycleState,
    lifecycle,
    verified,
    historical,
    observation: observation ?? (historical
        ? { freshness: "STALE", observedAtUtc: "2026-11-28T07:02:20.883765+00:00" }
        : null),
});

/* OLD (expired) FREE TRIAL — the operator's reported "expired Trial". */
export const OLD_TRIAL_ACCOUNT = account(
    "acc_20000000000040008000000000000002",
    {
        label: "HyroTrader Free Trial — Expired（無料トライアル・失効）",
        phase: "FREE_TRIAL",
        externalAccountRef: "challenge-expired-9f2c0e1a",
        alias: "Old Trial",
        lifecycleState: "REGISTERED",
        lifecycle: {
            state: "EXPIRED",
            authority: "OPERATOR_SUPPLIED",
            observedAt: "2026-12-05T00:00:00Z",
        },
        verified: true,
        historical: true,
    },
);

/* NEW FREE TRIAL — the operator's reported 2026-12-05 trial. */
export const NEW_TRIAL_ACCOUNT = account(
    "acc_20000000000040008000000000000011",
    {
        label: "HyroTrader Free Trial — New（無料トライアル・新規）",
        phase: "FREE_TRIAL",
        externalAccountRef: "challenge-active-7d41b3f2",
        alias: "New Trial",
        lifecycleState: "REGISTERED",
        lifecycle: {
            state: "ACTIVE",
            authority: "OPERATOR_SUPPLIED",
            observedAt: "2026-12-05T00:00:00Z",
        },
        verified: false,
        historical: false,
        connection: "NOT_CONNECTED",
    },
);

/* PAID CHALLENGE fixtures (registered, distinct identities). */
export const PAID_ACCOUNT_A = account(
    "acc_30000000000040008000000000000003",
    {
        label: "HyroTrader One-Step 10K A（フィクスチャ）",
        phase: "CHALLENGE",
        externalAccountRef: "paid-a-1f20ab",
        alias: "Paid A",
        lifecycleState: "REGISTERED",
        lifecycle: { state: "ACTIVE", authority: "OPERATOR_SUPPLIED", observedAt: "2026-12-05T00:00:00Z" },
        verified: false,
        historical: false,
        connection: "NOT_CONNECTED",
    },
);

export const PAID_ACCOUNT_B = account(
    "acc_30000000000040008000000000000004",
    {
        label: "HyroTrader One-Step 10K B（フィクスチャ）",
        phase: "CHALLENGE",
        externalAccountRef: "paid-b-2a3cde",
        alias: "Paid B",
        lifecycleState: "REGISTERED",
        lifecycle: { state: "ACTIVE", authority: "OPERATOR_SUPPLIED", observedAt: "2026-12-05T00:00:00Z" },
        verified: false,
        historical: false,
        connection: "NOT_CONNECTED",
    },
);

/* An archived (CC RETIRED) account, distinct from an EXPIRED trial. */
export const ARCHIVED_ACCOUNT = account(
    "acc_30000000000040008000000000000009",
    {
        label: "HyroTrader One-Step 10K Archived（フィクスチャ・保管）",
        phase: "CHALLENGE",
        externalAccountRef: "paid-archived-0e9d",
        alias: "Archived Paid",
        lifecycleState: "RETIRED",
        lifecycle: null,
        verified: true,
        historical: true,
        connection: "NOT_CONNECTED",
    },
);

export const ACCOUNT_MANAGEMENT_FIXTURES = Object.freeze({
    list: Object.freeze([
        OLD_TRIAL_ACCOUNT,
        NEW_TRIAL_ACCOUNT,
        PAID_ACCOUNT_A,
        PAID_ACCOUNT_B,
        ARCHIVED_ACCOUNT,
    ]),
    oldTrial: OLD_TRIAL_ACCOUNT,
    newTrial: NEW_TRIAL_ACCOUNT,
    paidA: PAID_ACCOUNT_A,
    paidB: PAID_ACCOUNT_B,
    archived: ARCHIVED_ACCOUNT,
});
