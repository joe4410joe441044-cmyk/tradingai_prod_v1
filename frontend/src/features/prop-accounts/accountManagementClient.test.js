import assert from "node:assert/strict";
import test from "node:test";

import {
    ACCOUNT_DISCOVERY_PATH,
    ACCOUNT_REGISTRY_CONTEXT_PATH,
    ACCOUNT_REGISTRY_DETAIL_PATH,
    ACCOUNT_REGISTRY_LIFECYCLE_PATH,
    ACCOUNT_REGISTRY_LIST_PATH,
    ACCOUNT_REGISTRY_REGISTER_PATH,
    ACCOUNT_REGISTRY_REFRESH_PATH,
    ACCOUNT_REGISTRY_UNIVERSE_PATH,
    ACCOUNT_REGISTRY_VERIFY_PATH,
    resolveAccountManagementClient,
    syntheticAccountManagementClient,
} from "./accountManagementClient.js";
import { ACCOUNT_MANAGEMENT_FIXTURES, NEW_TRIAL_ACCOUNT, OLD_TRIAL_ACCOUNT } from "./accountManagementFixtures.js";

/* ------------------------------------------------------------------ *
 * CC formal contract path matching (WORK CC ownership).
 * ------------------------------------------------------------------ */
test("client path constants match the CC registry HTTP contract exactly", () => {
    assert.equal(ACCOUNT_REGISTRY_LIST_PATH, "/api/accounts/registry/list");
    assert.equal(ACCOUNT_REGISTRY_REGISTER_PATH, "/api/accounts/registry/register");
    assert.equal(ACCOUNT_REGISTRY_VERIFY_PATH, "/api/accounts/registry/verify");
    assert.equal(ACCOUNT_REGISTRY_REFRESH_PATH, "/api/accounts/registry/refresh");
    assert.equal(ACCOUNT_REGISTRY_DETAIL_PATH, "/api/accounts/registry/detail");
    assert.equal(ACCOUNT_REGISTRY_LIFECYCLE_PATH, "/api/accounts/registry/lifecycle");
    assert.equal(ACCOUNT_REGISTRY_UNIVERSE_PATH, "/api/accounts/registry/universe");
    assert.equal(ACCOUNT_REGISTRY_CONTEXT_PATH, "/api/accounts/registry/context");
    assert.equal(ACCOUNT_DISCOVERY_PATH, "/api/accounts/registry/discover");
});

/* ------------------------------------------------------------------ *
 * Client resolution (preview fixture vs production fail-closed).
 * ------------------------------------------------------------------ */
test("resolveAccountManagementClient selects the synthetic fixture only for preview", () => {
    assert.equal(resolveAccountManagementClient({ isolatedPreview: true }), syntheticAccountManagementClient);
    assert.notEqual(resolveAccountManagementClient({ isolatedPreview: false }), syntheticAccountManagementClient);
});

/* ------------------------------------------------------------------ *
 * Synthetic client (isolated preview / test only).
 * ------------------------------------------------------------------ */
test("synthetic detail returns an account-scoped record and fails closed on unknown id", async () => {
    const found = await syntheticAccountManagementClient.detail(NEW_TRIAL_ACCOUNT.accountSummary.accountId);
    assert.equal(found.ok, true);
    assert.equal(found.account.accountSummary.accountId, NEW_TRIAL_ACCOUNT.accountSummary.accountId);
    const missing = await syntheticAccountManagementClient.detail("acc_00000000000000000000000000000000");
    assert.equal(missing.ok, false);
    assert.equal(missing.code, "ACCOUNT_NOT_FOUND");
});

test("synthetic verify never fabricates a provider verification", async () => {
    const result = await syntheticAccountManagementClient.verify(NEW_TRIAL_ACCOUNT.accountSummary.accountId);
    assert.equal(result.ok, false);
    assert.equal(result.code, "ACCOUNT_VERIFICATION_UNAVAILABLE");
    const missing = await syntheticAccountManagementClient.verify("acc_00000000000000000000000000000000");
    assert.equal(missing.code, "ACCOUNT_NOT_FOUND");
});

test("synthetic refresh demonstrates the account-scoped contract without acquisition", async () => {
    const stale = await syntheticAccountManagementClient.refresh(OLD_TRIAL_ACCOUNT.accountSummary.accountId);
    assert.equal(stale.ok, true);
    assert.equal(stale.freshness, "STALE");
    assert.ok(stale.observation);
    const fresh = await syntheticAccountManagementClient.refresh(NEW_TRIAL_ACCOUNT.accountSummary.accountId);
    assert.equal(fresh.ok, true);
    assert.equal(fresh.freshness, "NO_OBSERVATION");
    assert.equal(fresh.observation, null);
});

test("synthetic universe is UNCONFIRMED_NOT_CALLED with no fabricated symbols", async () => {
    const result = await syntheticAccountManagementClient.universe(NEW_TRIAL_ACCOUNT.accountSummary.accountId);
    assert.equal(result.ok, true);
    assert.equal(result.universe.completeness, "UNCONFIRMED_NOT_CALLED");
    assert.deepEqual(result.universe.symbols, []);
    assert.equal(result.universe.market_data_venue, "KUCOIN_MARKET_OBSERVATION");
});

test("synthetic context preserves execution authority false and external authority refs", async () => {
    const result = await syntheticAccountManagementClient.context(NEW_TRIAL_ACCOUNT.accountSummary.accountId);
    assert.equal(result.ok, true);
    assert.equal(result.executionAuthority, false);
    assert.equal(result.moneyManagement.authority, "EXTERNAL_DEPENDENCY");
    assert.equal(result.propRules.authority, "EXTERNAL_DEPENDENCY");
    assert.equal(result.accountId, NEW_TRIAL_ACCOUNT.accountSummary.accountId);
});

test("synthetic lifecycle is read-only and reports UNCHANGED", async () => {
    const result = await syntheticAccountManagementClient.lifecycle(NEW_TRIAL_ACCOUNT.accountSummary.accountId, "RETIRE");
    assert.equal(result.ok, true);
    assert.equal(result.status, "UNCHANGED");
    const missing = await syntheticAccountManagementClient.lifecycle("acc_00000000000000000000000000000000", "RETIRE");
    assert.equal(missing.code, "ACCOUNT_NOT_FOUND");
});
