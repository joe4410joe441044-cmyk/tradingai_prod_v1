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
    accountManagementClient,
    resolveAccountManagementClient,
    syntheticAccountManagementClient,
} from "./accountManagementClient.js";
import { REGISTRATION_STATUS } from "./accountManagementModel.js";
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

/* ------------------------------------------------------------------ *
 * Production client transport contract (F-03). Offline `globalThis.fetch`
 * stub — no network, no real registry, no execution authority. Proves the
 * production consumer issues the correct method / path / account binding /
 * CSRF header and classifies ok/error responses without fabricating success.
 * ------------------------------------------------------------------ */

function jsonResponse(body, status = 200) {
    return new Response(JSON.stringify(body), {
        status,
        headers: { "Content-Type": "application/json" },
    });
}

function stubFetch(responder = () => jsonResponse({})) {
    const originalFetch = globalThis.fetch;
    const originalDocument = globalThis.document;
    const calls = [];
    globalThis.fetch = async (url, options) => {
        calls.push({ url, options });
        return responder({ url, options });
    };
    return {
        calls,
        restore() {
            globalThis.fetch = originalFetch;
            globalThis.document = originalDocument;
        },
    };
}

const TEST_ACCOUNT_ID = NEW_TRIAL_ACCOUNT.accountSummary.accountId;

test("production client resolution returns the fail-closed canonical client (not synthetic)", () => {
    assert.equal(resolveAccountManagementClient({ isolatedPreview: false }), accountManagementClient);
    assert.equal(resolveAccountManagementClient({ isolatedPreview: true }), syntheticAccountManagementClient);
});

test("production listAccounts GETs the list path with same-origin credentials", async () => {
    const fetch = stubFetch(() => jsonResponse({ accounts: [] }));
    try {
        const result = await accountManagementClient.listAccounts();
        assert.equal(fetch.calls.length, 1);
        assert.equal(fetch.calls[0].url, ACCOUNT_REGISTRY_LIST_PATH);
        assert.equal(fetch.calls[0].options.method, "GET");
        assert.equal(fetch.calls[0].options.credentials, "same-origin");
        assert.equal(result.ok, true);
        assert.deepEqual(result.accounts, []);
    } finally {
        fetch.restore();
    }
});

test("production listAccounts fails closed when the payload omits an accounts array", async () => {
    const fetch = stubFetch(() => jsonResponse({ ok: true }));
    try {
        const result = await accountManagementClient.listAccounts();
        assert.equal(result.ok, false);
        assert.equal(result.code, "ACCOUNT_REGISTRY_UNAVAILABLE");
    } finally {
        fetch.restore();
    }
});

test("production listAccounts fails closed on a thrown transport error", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => {
        throw new Error("network down");
    };
    try {
        const result = await accountManagementClient.listAccounts();
        assert.equal(result.ok, false);
        assert.equal(result.code, "ACCOUNT_REGISTRY_NETWORK_FAILED");
    } finally {
        globalThis.fetch = originalFetch;
    }
});

test("production register POSTs the register path with draft body, idempotency key and CSRF header", async () => {
    const fetch = stubFetch(() => jsonResponse({ status: "REGISTERED" }));
    globalThis.document = { cookie: "tradingai_csrf=csrf-token-123" };
    try {
        const draft = { account_type: "PROP", prop_phase: "FREE_TRIAL" };
        const result = await accountManagementClient.register(draft, { registrationRequestId: "reg_1" });

        assert.equal(fetch.calls.length, 1);
        assert.equal(fetch.calls[0].url, ACCOUNT_REGISTRY_REGISTER_PATH);
        assert.equal(fetch.calls[0].options.method, "POST");
        assert.equal(fetch.calls[0].options.credentials, "same-origin");
        assert.equal(fetch.calls[0].options.headers["X-TradingAI-CSRF"], "csrf-token-123");
        assert.equal(fetch.calls[0].options.headers["Content-Type"], "application/json");

        const body = JSON.parse(fetch.calls[0].options.body);
        assert.equal(body.account_type, "PROP");
        assert.equal(body.registration_request_id, "reg_1");
        assert.equal(result.ok, true);
        assert.equal(result.classification, REGISTRATION_STATUS.UNVERIFIED);
    } finally {
        fetch.restore();
    }
});

test("production register surfaces a duplicate-account conflict without escalation", async () => {
    const fetch = stubFetch(() => jsonResponse({ error: { code: "DUPLICATE_ACCOUNT" } }, 409));
    try {
        const result = await accountManagementClient.register({ account_type: "PROP" });
        assert.equal(result.ok, false);
        assert.equal(result.status, 409);
        assert.equal(result.code, "DUPLICATE_ACCOUNT");
        assert.equal(result.classification, REGISTRATION_STATUS.DUPLICATE_ACCOUNT);
    } finally {
        fetch.restore();
    }
});

test("production verify POSTs the verify path bound to the account id", async () => {
    const fetch = stubFetch(() => jsonResponse({ code: "ACCOUNT_VERIFICATION_UNAVAILABLE" }, 503));
    try {
        const result = await accountManagementClient.verify(TEST_ACCOUNT_ID);
        assert.equal(fetch.calls[0].url, ACCOUNT_REGISTRY_VERIFY_PATH);
        assert.equal(fetch.calls[0].options.method, "POST");
        const body = JSON.parse(fetch.calls[0].options.body);
        assert.equal(body.account_id, TEST_ACCOUNT_ID);
        assert.equal(result.ok, false);
        assert.equal(result.status, 503);
        assert.equal(result.code, "ACCOUNT_VERIFICATION_UNAVAILABLE");
    } finally {
        fetch.restore();
    }
});

test("production verify fails closed to NETWORK_FAILED when the transport throws", async () => {
    const originalFetch = globalThis.fetch;
    globalThis.fetch = async () => {
        throw new Error("offline");
    };
    try {
        const result = await accountManagementClient.verify(TEST_ACCOUNT_ID);
        assert.equal(result.ok, false);
        assert.equal(result.status, 0);
        assert.equal(result.code, "NETWORK_FAILED");
    } finally {
        globalThis.fetch = originalFetch;
    }
});

test("production verify surfaces an unauthorized response without escalation", async () => {
    const fetch = stubFetch(() => jsonResponse({ error: { code: "FORBIDDEN" } }, 403));
    try {
        const result = await accountManagementClient.verify(TEST_ACCOUNT_ID);
        assert.equal(result.ok, false);
        assert.equal(result.status, 403);
        assert.equal(result.code, "FORBIDDEN");
    } finally {
        fetch.restore();
    }
});

test("production refresh POSTs the refresh path bound to the account id", async () => {
    const fetch = stubFetch(() => jsonResponse({ account_id: TEST_ACCOUNT_ID, freshness: "STALE" }));
    try {
        const result = await accountManagementClient.refresh(TEST_ACCOUNT_ID);
        assert.equal(fetch.calls[0].url, ACCOUNT_REGISTRY_REFRESH_PATH);
        assert.equal(fetch.calls[0].options.method, "POST");
        const body = JSON.parse(fetch.calls[0].options.body);
        assert.equal(body.account_id, TEST_ACCOUNT_ID);
        assert.equal(result.ok, true);
    } finally {
        fetch.restore();
    }
});

test("production detail GETs the detail path with the account id query parameter", async () => {
    const fetch = stubFetch(() => jsonResponse({ account: { accountSummary: { accountId: TEST_ACCOUNT_ID } } }));
    try {
        const result = await accountManagementClient.detail(TEST_ACCOUNT_ID);
        assert.equal(fetch.calls[0].url, `${ACCOUNT_REGISTRY_DETAIL_PATH}?account_id=${TEST_ACCOUNT_ID}`);
        assert.equal(fetch.calls[0].options.method, "GET");
        assert.equal(result.ok, true);
    } finally {
        fetch.restore();
    }
});

test("production detail classifies a non-ok registry response with the backend code", async () => {
    const fetch = stubFetch(() => jsonResponse({ error: { code: "ACCOUNT_NOT_FOUND" } }, 404));
    try {
        const result = await accountManagementClient.detail(TEST_ACCOUNT_ID);
        assert.equal(result.ok, false);
        assert.equal(result.status, 404);
        assert.equal(result.code, "ACCOUNT_NOT_FOUND");
    } finally {
        fetch.restore();
    }
});

test("production lifecycle POSTs the lifecycle path with account id and action", async () => {
    const fetch = stubFetch(() => jsonResponse({ status: "UNCHANGED" }));
    try {
        const result = await accountManagementClient.lifecycle(TEST_ACCOUNT_ID, "RETIRE");
        assert.equal(fetch.calls[0].url, ACCOUNT_REGISTRY_LIFECYCLE_PATH);
        assert.equal(fetch.calls[0].options.method, "POST");
        const body = JSON.parse(fetch.calls[0].options.body);
        assert.equal(body.account_id, TEST_ACCOUNT_ID);
        assert.equal(body.action, "RETIRE");
        assert.equal(result.ok, true);
    } finally {
        fetch.restore();
    }
});

test("production universe GETs the universe path with the account id query parameter", async () => {
    const fetch = stubFetch(() => jsonResponse({
        universe: { account_id: TEST_ACCOUNT_ID, completeness: "UNCONFIRMED_NOT_CALLED", symbols: [] },
    }));
    try {
        const result = await accountManagementClient.universe(TEST_ACCOUNT_ID);
        assert.equal(fetch.calls[0].url, `${ACCOUNT_REGISTRY_UNIVERSE_PATH}?account_id=${TEST_ACCOUNT_ID}`);
        assert.equal(fetch.calls[0].options.method, "GET");
        assert.equal(result.ok, true);
    } finally {
        fetch.restore();
    }
});

test("production context GETs the context path and never synthesizes execution authority", async () => {
    const fetch = stubFetch(() => jsonResponse({ accountId: TEST_ACCOUNT_ID, executionAuthority: false }));
    try {
        const result = await accountManagementClient.context(TEST_ACCOUNT_ID);
        assert.equal(fetch.calls[0].url, `${ACCOUNT_REGISTRY_CONTEXT_PATH}?account_id=${TEST_ACCOUNT_ID}`);
        assert.equal(fetch.calls[0].options.method, "GET");
        assert.equal(result.ok, true);
        assert.equal(result.executionAuthority, false);
    } finally {
        fetch.restore();
    }
});

test("production discover fails closed without issuing any request", async () => {
    const fetch = stubFetch();
    try {
        const result = await accountManagementClient.discover();
        assert.equal(fetch.calls.length, 0);
        assert.equal(result.ok, false);
        assert.equal(result.code, "ACCOUNT_DISCOVERY_UNAVAILABLE");
    } finally {
        fetch.restore();
    }
});

test("production GET requests omit the CSRF header", async () => {
    const fetch = stubFetch(() => jsonResponse({ accounts: [] }));
    globalThis.document = { cookie: "tradingai_csrf=csrf-token-123" };
    try {
        await accountManagementClient.listAccounts();
        assert.equal(
            Object.prototype.hasOwnProperty.call(fetch.calls[0].options.headers, "X-TradingAI-CSRF"),
            false,
        );
    } finally {
        fetch.restore();
    }
});
