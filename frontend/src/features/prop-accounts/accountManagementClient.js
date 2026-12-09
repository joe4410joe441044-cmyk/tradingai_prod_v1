/**
 * WORK FF02 — ACCOUNT MANAGEMENT consumer client (read/registration boundary).
 *
 * The canonical Account Registry is owned by WORK CC (`backend/accounts/*`).
 * FF02 consumes it through an explicitly documented interface boundary only.
 * The production endpoints are NOT yet wired, so the production-facing client
 * fails closed (CONNECTION_UNAVAILABLE / NOT_IMPLEMENTED) rather than
 * fabricating a successful registration.
 *
 * The synthetic client exists ONLY for the isolated preview and tests. It never
 * issues external authenticated requests and never mutates a real registry.
 */

import { authenticatedControlRequest } from "../auth/operatorAuth.js";
import { classifyRegistrationResult, REGISTRATION_STATUS } from "./accountManagementModel.js";
import { ACCOUNT_MANAGEMENT_FIXTURES } from "./accountManagementFixtures.js";

/* Documented consumer interface boundary (WORK CC ownership). */
export const ACCOUNT_REGISTRY_LIST_PATH = "/api/accounts/registry/list";
export const ACCOUNT_REGISTRY_REGISTER_PATH = "/api/accounts/registry/register";
export const ACCOUNT_REGISTRY_VERIFY_PATH = "/api/accounts/registry/verify";
export const ACCOUNT_REGISTRY_REFRESH_PATH = "/api/accounts/registry/refresh";
export const ACCOUNT_DISCOVERY_PATH = "/api/accounts/registry/discover";
export const ACCOUNT_REGISTRY_DETAIL_PATH = "/api/accounts/registry/detail";
export const ACCOUNT_REGISTRY_LIFECYCLE_PATH = "/api/accounts/registry/lifecycle";
export const ACCOUNT_REGISTRY_UNIVERSE_PATH = "/api/accounts/registry/universe";
export const ACCOUNT_REGISTRY_CONTEXT_PATH = "/api/accounts/registry/context";

export const ACCOUNT_MANAGEMENT_CAPABILITY = Object.freeze({
    MANUAL_REGISTRATION: "IMPLEMENTED_NOT_WIRED",
    VERIFIED_REGISTRATION: "IMPLEMENTED_NOT_WIRED",
    ACCOUNT_LISTING: "IMPLEMENTED_NOT_WIRED",
    ACCOUNT_DISCOVERY: "PROVIDER_CAPABILITY_UNVERIFIED",
    LIFECYCLE_AUTHORITY: "IMPLEMENTED_NOT_WIRED",
    CREDENTIAL_REFERENCE_BINDING: "IMPLEMENTED_NOT_WIRED",
    ACCOUNT_OBSERVATION: "EXTERNAL_DEPENDENCY",
});

const unavailable = (code) => Object.freeze({ ok: false, status: 0, code });

async function post(path, body, { signal } = {}) {
    try {
        const response = await authenticatedControlRequest(path, {
            method: "POST",
            headers: { Accept: "application/json", "Content-Type": "application/json" },
            body: JSON.stringify(body ?? {}),
            signal,
        });
        let payload = null;
        try { payload = await response.json(); } catch { payload = null; }
        if (response.ok) {
            return { ok: true, status: response.status, ...(payload ?? {}) };
        }
        return {
            ok: false,
            status: response.status,
            code: payload?.error?.code ?? payload?.code ?? "REGISTRATION_FAILED",
        };
    } catch {
        return { ok: false, status: 0, code: "NETWORK_FAILED" };
    }
}

async function get(path, { signal } = {}) {
    try {
        const response = await authenticatedControlRequest(path, {
            method: "GET",
            headers: { Accept: "application/json" },
            signal,
        });
        let payload = null;
        try { payload = await response.json(); } catch { payload = null; }
        if (response.ok) {
            return { ok: true, status: response.status, ...(payload ?? {}) };
        }
        return {
            ok: false,
            status: response.status,
            code: payload?.error?.code ?? payload?.code ?? "REGISTRY_UNAVAILABLE",
        };
    } catch {
        return { ok: false, status: 0, code: "NETWORK_FAILED" };
    }
}

/* Build a query-string path without encoding surprises: `account_id` is the
 * only supported parameter and is always safe to append. */
function withAccountId(path, accountId) {
    return `${path}?account_id=${encodeURIComponent(accountId)}`;
}

/**
 * Production-facing client. The canonical endpoints are not wired in the FF02
 * baseline, so every call fails closed. When WORK CC exposes the registry
 * HTTP contract, only the path constants above need to change.
 */
export const accountManagementClient = Object.freeze({
    capability: ACCOUNT_MANAGEMENT_CAPABILITY,

    async listAccounts({ signal } = {}) {
        try {
            const response = await authenticatedControlRequest(ACCOUNT_REGISTRY_LIST_PATH, {
                method: "GET",
                headers: { Accept: "application/json" },
                signal,
            });
            let payload = null;
            try { payload = await response.json(); } catch { payload = null; }
            if (response.ok && Array.isArray(payload?.accounts)) {
                return { ok: true, status: response.status, accounts: payload.accounts };
            }
            return unavailable(payload?.error?.code ?? "ACCOUNT_REGISTRY_UNAVAILABLE");
        } catch {
            return unavailable("ACCOUNT_REGISTRY_NETWORK_FAILED");
        }
    },

    async register(draft, { registrationRequestId, signal } = {}) {
        const result = await post(ACCOUNT_REGISTRY_REGISTER_PATH, {
            ...draft,
            ...(registrationRequestId ? { registration_request_id: registrationRequestId } : {}),
        }, { signal });
        return {
            ...result,
            classification: classifyRegistrationResult(result),
        };
    },

    async verify(accountId, { signal } = {}) {
        return post(ACCOUNT_REGISTRY_VERIFY_PATH, { account_id: accountId }, { signal });
    },

    async refresh(accountId, { signal } = {}) {
        return post(ACCOUNT_REGISTRY_REFRESH_PATH, { account_id: accountId }, { signal });
    },

    async detail(accountId, { signal } = {}) {
        return get(withAccountId(ACCOUNT_REGISTRY_DETAIL_PATH, accountId), { signal });
    },

    async lifecycle(accountId, action, { signal } = {}) {
        return post(ACCOUNT_REGISTRY_LIFECYCLE_PATH, { account_id: accountId, action }, { signal });
    },

    async universe(accountId, { signal } = {}) {
        return get(withAccountId(ACCOUNT_REGISTRY_UNIVERSE_PATH, accountId), { signal });
    },

    async context(accountId, { signal } = {}) {
        return get(withAccountId(ACCOUNT_REGISTRY_CONTEXT_PATH, accountId), { signal });
    },

    async discover() {
        // Discovery is not a verified provider capability. Never fabricate a
        // discovery response; fail closed to unavailable.
        return unavailable("ACCOUNT_DISCOVERY_UNAVAILABLE");
    },
});

/* ------------------------------------------------------------------ *
 * Synthetic client — isolated preview / test only. Fixture-backed, no
 * network, no mutation. Demonstrates the registration workflow shape.
 * ------------------------------------------------------------------ */

const clone = (value) => JSON.parse(JSON.stringify(value));

export const syntheticAccountManagementClient = Object.freeze({
    capability: {
        ...ACCOUNT_MANAGEMENT_CAPABILITY,
        MANUAL_REGISTRATION: "OFFLINE_ONLY",
        ACCOUNT_LISTING: "OFFLINE_ONLY",
        LIFECYCLE_AUTHORITY: "OFFLINE_ONLY",
    },

    async listAccounts() {
        return { ok: true, status: 200, accounts: clone(ACCOUNT_MANAGEMENT_FIXTURES.list), source: "IN_MEMORY_FIXTURE" };
    },

    async register(draft) {
        // A fixture registration is accepted only when it looks valid; the
        // returned identity is explicitly an OFFLINE_FIXTURE id, never a real
        // canonical identity.
        if (!draft || draft.account_type !== "PROP" || !draft.prop_phase) {
            return { ok: false, status: 400, code: "INVALID_DOCUMENT", classification: REGISTRATION_STATUS.REGISTRATION_FAILED };
        }
        return {
            ok: true,
            httpStatus: 201,
            status: "REGISTERED",
            classification: REGISTRATION_STATUS.UNVERIFIED,
            identity: {
                schema_version: "tradingai-account-identity/v1",
                account_id: "acc_ffffffffffffffffffffffffffffffff",
                account_type: "PROP",
                execution_mode: "EXTERNAL_SIMULATION",
                execution_venue: "HYRO_MCP",
                lifecycle_state: "REGISTERED",
                revision: 1,
                created_at: "2026-12-05T00:00:00Z",
                updated_at: "2026-12-05T00:00:00Z",
                prop_program: "HYROTRADER",
                prop_phase: draft.prop_phase,
                source: "OFFLINE_FIXTURE",
            },
        };
    },

    async verify(accountId) {
        const record = ACCOUNT_MANAGEMENT_FIXTURES.list.find((a) => a.accountSummary?.accountId === accountId);
        if (!record) return { ok: false, status: 404, code: "ACCOUNT_NOT_FOUND" };
        // No real provider probe exists in the isolated preview; verification
        // is never fabricated, so it fails closed to UNAVAILABLE.
        return { ok: false, status: 503, code: "ACCOUNT_VERIFICATION_UNAVAILABLE", verified: false };
    },

    async refresh(accountId) {
        const record = ACCOUNT_MANAGEMENT_FIXTURES.list.find((a) => a.accountSummary?.accountId === accountId);
        if (!record) return { ok: false, status: 404, code: "ACCOUNT_NOT_FOUND" };
        // Demonstrate the account-scoped refresh contract shape without any
        // real provider acquisition. Historical fixtures surface their saved
        // (stale) observation; unobserved fixtures report NO_OBSERVATION.
        if (record.historical) {
            return {
                ok: true,
                status: 200,
                account_id: accountId,
                freshness: "STALE",
                observation: record.observation ?? null,
                source: "IN_MEMORY_FIXTURE",
            };
        }
        return {
            ok: true,
            status: 200,
            account_id: accountId,
            freshness: "NO_OBSERVATION",
            observation: null,
            source: "IN_MEMORY_FIXTURE",
        };
    },

    async detail(accountId) {
        const record = ACCOUNT_MANAGEMENT_FIXTURES.list.find((a) => a.accountSummary?.accountId === accountId);
        if (!record) return { ok: false, status: 404, code: "ACCOUNT_NOT_FOUND" };
        return { ok: true, status: 200, account: clone(record), source: "IN_MEMORY_FIXTURE" };
    },

    async lifecycle(accountId, action) {
        const record = ACCOUNT_MANAGEMENT_FIXTURES.list.find((a) => a.accountSummary?.accountId === accountId);
        if (!record) return { ok: false, status: 404, code: "ACCOUNT_NOT_FOUND" };
        // Fixture lifecycle is read-only: no mutation is applied, so the
        // response reports UNCHANGED and never alters the fixture list.
        return {
            ok: true,
            account_id: accountId,
            action,
            lifecycle_state: record.lifecycleState ?? "REGISTERED",
            status: "UNCHANGED",
            source: "IN_MEMORY_FIXTURE",
        };
    },

    async universe(accountId) {
        // The isolated preview has no confirmed Hyro instruments; the universe
        // is therefore UNCONFIRMED_NOT_CALLED with no symbols (never fabricated).
        return {
            ok: true,
            status: 200,
            universe: {
                account_id: accountId,
                venue: "HYRO_MCP",
                completeness: "UNCONFIRMED_NOT_CALLED",
                revision: null,
                symbols: [],
                authority: "UNCONFIRMED",
                observed_at: null,
                provider_id: "HYRO_MCP",
                market_data_venue: "KUCOIN_MARKET_OBSERVATION",
                instruments: [],
            },
            source: "IN_MEMORY_FIXTURE",
        };
    },

    async context(accountId) {
        const record = ACCOUNT_MANAGEMENT_FIXTURES.list.find((a) => a.accountSummary?.accountId === accountId);
        if (!record) return { ok: false, status: 404, code: "ACCOUNT_NOT_FOUND" };
        // The integrated context is always read-only and never grants execution
        // authority; MM / PROP rule authority are external dependencies.
        return {
            ok: true,
            status: 200,
            accountId,
            displayLabel: record.accountSummary?.label ?? null,
            accountType: "PROP",
            executionMode: "EXTERNAL_SIMULATION",
            executionVenue: "HYRO_MCP",
            program: "HYROTRADER",
            phase: record.accountSummary?.phase ?? null,
            lifecycleState: record.lifecycleState ?? "REGISTERED",
            verification: record.verified ? "VERIFIED" : "UNVERIFIED",
            executionAuthority: false,
            moneyManagement: { authority: "EXTERNAL_DEPENDENCY", accountId },
            propRules: { authority: "EXTERNAL_DEPENDENCY", accountId },
            source: "IN_MEMORY_FIXTURE",
        };
    },

    async discover() {
        return { ok: false, status: 0, code: "ACCOUNT_DISCOVERY_UNAVAILABLE" };
    },
});

/* Select the client for the active environment. The isolated preview uses the
 * synthetic fixture client; production uses the fail-closed canonical client. */
export function resolveAccountManagementClient({ isolatedPreview = false } = {}) {
    return isolatedPreview ? syntheticAccountManagementClient : accountManagementClient;
}
