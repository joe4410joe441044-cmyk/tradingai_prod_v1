/**
 * PROP operational read/mutation boundary.
 *
 * Every function here talks to an EXISTING backend contract. Nothing in this
 * module invents a success state, and nothing here grants execution authority:
 *
 *  - registry reads      GET  /api/accounts/registry/{list,context}
 *  - prop contract reads GET  /api/prop-configuration/{status,configuration}
 *  - automation reads    GET  /api/prop-accounts/hyro-automation/status
 *  - BOT lifecycle       POST /api/prop-accounts/hyro-automation/{start,stop}
 *
 * The BOT lifecycle calls are transport only. The backend service is the
 * authority and fails closed (paper BotManager RUNNING + execution disabled +
 * no unresolved journal + provider capability admission). A 409 here is an
 * expected, truthful outcome and is surfaced as BLOCKED, never as READY.
 */

import { authenticatedControlRequest } from "../auth/operatorAuth.js";
import { API } from "../../api/index.js";

export const ACCOUNT_REGISTRY_LIST_PATH = "/api/accounts/registry/list";
export const ACCOUNT_REGISTRY_CONTEXT_PATH = "/api/accounts/registry/context";

async function readJson(response) {
    let payload = null;
    try {
        payload = await response.json();
    } catch {
        payload = null;
    }
    return { status: response.status, ok: response.ok, payload };
}

/** Reads degrade to `{ ok: false }`; they never throw into render. */
async function safeGet(path, { signal } = {}) {
    try {
        const response = await authenticatedControlRequest(path, {
            method: "GET",
            credentials: "same-origin",
            signal,
        });
        const { status, ok, payload } = await readJson(response);
        return { ok: ok && Boolean(payload), status, data: payload };
    } catch (error) {
        return { ok: false, status: 0, data: null, error: String(error?.message ?? error) };
    }
}

export function fetchRegistryAccounts(options) {
    return safeGet(ACCOUNT_REGISTRY_LIST_PATH, options);
}

export function fetchRegistryContext(accountId, options) {
    if (!accountId) return Promise.resolve({ ok: false, status: 0, data: null });
    const query = new URLSearchParams({ account_id: accountId }).toString();
    return safeGet(`${ACCOUNT_REGISTRY_CONTEXT_PATH}?${query}`, options);
}

export function fetchPropConfigurationStatus(options) {
    return safeGet(API.propConfigurationStatus(), options);
}

export function fetchPropConfiguration({ providerId, challengeId, phaseId, accountId }, options) {
    if (!providerId || !challengeId || !phaseId) {
        return Promise.resolve({ ok: false, status: 0, data: null });
    }
    const query = new URLSearchParams({ providerId, challengeId, phaseId });
    if (accountId) query.set("accountId", accountId);
    return safeGet(`${API.propConfigurationConfiguration()}?${query.toString()}`, options);
}

// This recovery artifact supports account observations only.
const automationUnavailable = async () => ({
    ok: false,
    status: 0,
    data: { code: "HYRO_EXECUTION_NOT_IN_RELEASE" },
});

export function fetchAutomationStatus() {
    return automationUnavailable();
}

export function startPropAutomation() {
    return automationUnavailable();
}

export function stopPropAutomation() {
    return automationUnavailable();
}

/** Backend safe-code extraction for truthful blocker display. */
export function automationErrorCode(result) {
    return result?.data?.error?.code ?? result?.data?.code ?? null;
}
