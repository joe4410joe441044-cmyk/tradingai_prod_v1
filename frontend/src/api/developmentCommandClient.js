import {
    CSRF_TOKEN_HEADER,
    readCsrfToken,
} from "../features/auth/operatorAuth.js";

const OVERVIEW_ENDPOINT = "/api/development-command/overview";
const TASKS_ENDPOINT = "/api/development-command/tasks";
const AGENT_STATUS_ENDPOINT = "/api/development-command/agent-status";
const RUNTIME_SWEEP_ENDPOINT = "/api/development-command/integrations/runtime-sweep";
const RUNTIME_EVIDENCE_ENDPOINT = "/api/development-command/integrations/runtime-evidence";
const RUNTIME_RECONCILIATION_ENDPOINT = "/api/development-command/integrations/runtime-reconciliation";
const SANDBOX_ACCEPTANCE_ENDPOINT = "/api/development-command/sandbox-acceptance";
const AGENT_RUNTIME_STATUS_ENDPOINT = "/api/development-command/agent-runtime/status";
const BUDGET_STATUS_ENDPOINT = "/api/development-command/budget/status";
const WORKSTREAM_COORDINATION_ENDPOINT = "/api/development-command/workstream-coordination";
const REAL_AGENT_ACCEPTANCE_ENDPOINT = "/api/development-command/real-agent-acceptance/status";
const OPERATOR_APPROVAL_STATUS_ENDPOINT = "/api/development-command/operator-approval/status";
const OPERATOR_APPROVAL_ENDPOINT = "/api/development-command/operator-approval";
const HANDOFF_ENDPOINT = "/api/development-command/handoff";
const BC_INGESTION_STATUS_ENDPOINT = "/api/development-command/bc-ingestion/status";
const DEVELOPMENT_TASKS_ENDPOINT = "/api/development-command/development-tasks";

// DC-13B: two budgets, because two very different kinds of read share this
// client. Cheap registry/queue reads must fail fast; the probe endpoints run
// real OS/subprocess checks server-side (now bounded and cached) and are
// allowed a longer budget so the page does not report a false failure while
// the backend is still verifying. Neither budget fabricates a result.
//
// The Supervisor page loads `/api/supervisor/snapshot` alongside this panel,
// and that handler can hold the process for several seconds (measured 6-9s in
// production). DC reads are <10ms when the process is idle but were measured
// up to 7.5s while the snapshot was computing, so the read budget must sit
// above that contention or the panel would report a false TIMEOUT for a
// request the backend answered correctly.
export const READ_TIMEOUT_MS = 15_000;
export const PROBE_TIMEOUT_MS = 25_000;

// Endpoints that run real host/subprocess probes server-side (bounded and
// cached there); they get the probe budget so a genuine verification is not
// reported as a failure.
const PROBE_ENDPOINTS = new Set([
    "/api/development-command/agent-status",
    "/api/development-command/agent-runtime/status",
    "/api/development-command/real-agent-acceptance/status",
    "/api/development-command/sandbox-acceptance",
    "/api/development-command/budget/status",
    "/api/development-command/integrations/runtime-evidence",
    "/api/development-command/integrations/runtime-reconciliation",
]);

export function timeoutForEndpoint(endpoint) {
    const path = String(endpoint ?? "").split("?")[0];
    return PROBE_ENDPOINTS.has(path) ? PROBE_TIMEOUT_MS : READ_TIMEOUT_MS;
}

export class DevelopmentCommandStatusError extends Error {
    constructor(code, message, status = 0) {
        super(message);
        this.name = "DevelopmentCommandStatusError";
        this.code = code;
        this.status = status;
    }
}

/**
 * Classify a client failure so the UI can distinguish a timeout from an HTTP
 * error from an expired operator session instead of showing one generic
 * "unavailable" message.
 */
export function classifyDevelopmentCommandFailure(error) {
    const code = error?.code ?? "UNKNOWN";
    if (code === "TIMEOUT") return "TIMEOUT";
    if (code === "CANCELLED") return "CANCELLED";
    if (code === "UNAUTHENTICATED") return "AUTH";
    if (code === "NETWORK_ERROR" || code === "NETWORK_UNAVAILABLE") return "NETWORK";
    if (typeof error?.status === "number" && error.status >= 400) return "HTTP";
    return "UNKNOWN";
}

export const FAILURE_LABEL = {
    TIMEOUT: "タイムアウト",
    AUTH: "認証エラー",
    HTTP: "HTTPエラー",
    NETWORK: "接続エラー",
    CANCELLED: "キャンセル",
    UNKNOWN: "不明なエラー",
};

export function describeDevelopmentCommandFailure(error) {
    const kind = classifyDevelopmentCommandFailure(error);
    const status = typeof error?.status === "number" && error.status >= 400 ? ` (HTTP ${error.status})` : "";
    return `${FAILURE_LABEL[kind]}${status}: ${error?.message ?? ""}`.trim();
}

async function requestJson(endpoint, { signal, timeoutMs = timeoutForEndpoint(endpoint), fetchImpl = globalThis.fetch, method = "GET", body = null } = {}) {
    if (typeof fetchImpl !== "function") {
        throw new DevelopmentCommandStatusError("NETWORK_UNAVAILABLE", "Development Command API is unavailable.");
    }
    const controller = new AbortController();
    const abortFromCaller = () => controller.abort(signal?.reason);
    signal?.addEventListener("abort", abortFromCaller, { once: true });
    const timer = globalThis.setTimeout(() => controller.abort("timeout"), timeoutMs);

    const headers = { Accept: "application/json" };
    const isMutation = method !== "GET" && method !== "HEAD" && method !== "OPTIONS";
    if (isMutation) {
        const csrfToken = readCsrfToken();
        if (csrfToken) {
            headers[CSRF_TOKEN_HEADER] = csrfToken;
        }
        if (body !== null) {
            headers["Content-Type"] = "application/json";
        }
    }

    try {
        const response = await fetchImpl(endpoint, {
            method,
            credentials: "same-origin",
            headers,
            body: body !== null ? JSON.stringify(body) : undefined,
            signal: controller.signal,
        });
        const parsed = await response.json().catch(() => null);
        if (!response.ok) {
            const detail = parsed && typeof parsed === "object" ? parsed.detail : null;
            const status = detail && typeof detail === "object" ? detail.status : null;
            const message = detail && typeof detail === "object" && detail.message
                ? detail.message
                : detail && typeof detail === "string"
                    ? detail
                    : "Development Command request failed.";
            const fallbackCode = response.status === 401 || response.status === 403
                ? "UNAUTHENTICATED"
                : response.status >= 500
                    ? "HTTP_ERROR"
                    : "INVALID_RESPONSE";
            throw new DevelopmentCommandStatusError(
                status || fallbackCode,
                message,
                response.status,
            );
        }
        return parsed;
    } catch (error) {
        if (error instanceof DevelopmentCommandStatusError) throw error;
        if (controller.signal.aborted) {
            const code = signal?.aborted ? "CANCELLED" : "TIMEOUT";
            throw new DevelopmentCommandStatusError(code, code === "CANCELLED" ? "Request cancelled." : "Request timed out.");
        }
        throw new DevelopmentCommandStatusError("NETWORK_ERROR", "Development Command status is unavailable.");
    } finally {
        globalThis.clearTimeout(timer);
        signal?.removeEventListener("abort", abortFromCaller);
    }
}

export async function getDevelopmentCommandOverview(options) {
    return requestJson(OVERVIEW_ENDPOINT, options);
}

export async function getTasks({
    status, limit, offset, operatorView, workstreamId, createdFrom, createdThrough, ...options
} = {}) {
    const query = new URLSearchParams();
    for (const [key, value] of Object.entries({
        status, limit, offset, operator_view: operatorView, workstream_id: workstreamId,
        created_from: createdFrom, created_through: createdThrough,
    })) {
        if (value !== undefined && value !== "") query.set(key, value);
    }
    return requestJson(query.size ? `${TASKS_ENDPOINT}?${query}` : TASKS_ENDPOINT, options);
}

export async function getTask(taskId, { operatorView = false, ...options } = {}) {
    const query = operatorView ? "?operator_view=true" : "";
    return requestJson(`${TASKS_ENDPOINT}/${encodeURIComponent(taskId)}${query}`, options);
}

export async function submitTask({
    taskType, target, agent, model, instruction, workstreamId, executionMode, submissionKey, ...options
}) {
    return requestJson(TASKS_ENDPOINT, {
        ...options,
        method: "POST",
        body: {
            task_type: taskType, target: target ?? null, agent: agent ?? null, model: model ?? null,
            instruction, workstream_id: workstreamId, execution_mode: executionMode,
            submission_key: submissionKey,
        },
    });
}

export async function cancelTask(taskId, options = {}) {
    return requestJson(`${TASKS_ENDPOINT}/${encodeURIComponent(taskId)}/cancel`, {
        ...options,
        method: "POST",
        body: {},
    });
}

export async function getAgentStatus(options) {
    return requestJson(AGENT_STATUS_ENDPOINT, options);
}

export async function getRuntimeSweep(options) {
    return requestJson(RUNTIME_SWEEP_ENDPOINT, options);
}

export async function getRuntimeEvidence(options) {
    return requestJson(RUNTIME_EVIDENCE_ENDPOINT, options);
}

export async function getRuntimeReconciliation(options) {
    return requestJson(RUNTIME_RECONCILIATION_ENDPOINT, options);
}

export async function getBcIngestionStatus(options) {
    return requestJson(BC_INGESTION_STATUS_ENDPOINT, options);
}

export async function getSandboxAcceptance(options) {
    return requestJson(SANDBOX_ACCEPTANCE_ENDPOINT, options);
}

export async function getAgentRuntimeStatus(options) {
    return requestJson(AGENT_RUNTIME_STATUS_ENDPOINT, options);
}

export async function getBudgetStatus(options) {
    return requestJson(BUDGET_STATUS_ENDPOINT, options);
}

export async function getWorkstreamCoordination(options) {
    return requestJson(WORKSTREAM_COORDINATION_ENDPOINT, options);
}

export async function getRealAgentAcceptance(options) {
    return requestJson(REAL_AGENT_ACCEPTANCE_ENDPOINT, options);
}

export async function getOperatorApprovalStatus({ taskId, ...options } = {}) {
    const query = taskId ? `?task_id=${encodeURIComponent(taskId)}` : "";
    return requestJson(`${OPERATOR_APPROVAL_STATUS_ENDPOINT}${query}`, options);
}

export async function requestOperatorApproval(taskId, { taskType = "READ_ONLY_SOURCE_AUDIT", workstreamId = "DC" } = {}, options = {}) {
    return requestJson(`${OPERATOR_APPROVAL_ENDPOINT}/${encodeURIComponent(taskId)}/request`, {
        ...options,
        method: "POST",
        body: { task_type: taskType, workstream_id: workstreamId },
    });
}

export async function grantOperatorApproval(taskId, { approvedModel, budgetPolicy = null, expiresAt = null, approvedProvider = "deepseek" } = {}, options = {}) {
    return requestJson(`${OPERATOR_APPROVAL_ENDPOINT}/${encodeURIComponent(taskId)}/grant`, {
        ...options,
        method: "POST",
        body: {
            approved_provider: approvedProvider,
            approved_model: approvedModel,
            task_type: "READ_ONLY_SOURCE_AUDIT",
            budget_policy: budgetPolicy,
            expires_at: expiresAt,
        },
    });
}

export async function rejectOperatorApproval(taskId, { reason = "" } = {}, options = {}) {
    return requestJson(`${OPERATOR_APPROVAL_ENDPOINT}/${encodeURIComponent(taskId)}/reject`, {
        ...options,
        method: "POST",
        body: { reason },
    });
}

export async function getHandoff(options) {
    return requestJson(HANDOFF_ENDPOINT, options);
}

export async function getDevelopmentTasks(options) {
    return requestJson(DEVELOPMENT_TASKS_ENDPOINT, options);
}
