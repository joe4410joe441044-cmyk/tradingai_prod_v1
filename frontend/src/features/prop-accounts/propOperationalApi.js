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

export const PROP_AUTOMATION_STATUS_PATH = "/api/prop-accounts/hyro-automation/status";
export const PROP_AUTOMATION_START_PATH = "/api/prop-accounts/hyro-automation/start";
export const PROP_AUTOMATION_STOP_PATH = "/api/prop-accounts/hyro-automation/stop";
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

async function safePost(path, body, { signal } = {}) {
    try {
        const response = await authenticatedControlRequest(path, {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body ?? {}),
            signal,
        });
        const { status, ok, payload } = await readJson(response);
        return { ok, status, data: payload };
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

export function fetchAutomationStatus(options) {
    return safeGet(PROP_AUTOMATION_STATUS_PATH, options);
}

/**
 * PROP BOT start. Deliberately sends no configuration payload: the backend
 * consumes its own saved revision. A caller cannot smuggle account or sizing
 * overrides through this boundary.
 */
export function startPropAutomation(options) {
    return safePost(PROP_AUTOMATION_START_PATH, {}, options);
}

export function stopPropAutomation(options) {
    return safePost(PROP_AUTOMATION_STOP_PATH, {}, options);
}

/** Backend safe-code extraction for truthful blocker display. */
export function automationErrorCode(result) {
    return result?.data?.error?.code ?? result?.data?.code ?? null;
}
