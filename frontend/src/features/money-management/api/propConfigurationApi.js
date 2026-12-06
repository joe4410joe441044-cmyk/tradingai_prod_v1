import { API } from "../../../api/index.js";
import { CSRF_TOKEN_HEADER, readCsrfToken } from "../../auth/operatorAuth.js";

const DEFAULT_TIMEOUT_MS = 10000;
const SAFE_METHODS = Object.freeze(new Set(["GET", "HEAD", "OPTIONS"]));

export const PROP_CONFIGURATION_ERROR_CODE = Object.freeze({
  ABORTED: "ABORTED",
  TIMEOUT: "TIMEOUT",
  NETWORK_ERROR: "NETWORK_ERROR",
  UNAUTHORIZED: "UNAUTHORIZED",
  FORBIDDEN: "FORBIDDEN",
  VALIDATION_ERROR: "VALIDATION_ERROR",
  REVISION_CONFLICT: "REVISION_CONFLICT",
  CORRUPT: "CORRUPT",
  UNAVAILABLE: "UNAVAILABLE",
  INVALID_RESPONSE: "INVALID_RESPONSE",
  UNKNOWN_ERROR: "UNKNOWN_ERROR",
});

const SAFE_MESSAGES = Object.freeze({
  ABORTED: "The request was cancelled.",
  TIMEOUT: "The PROP configuration request timed out.",
  NETWORK_ERROR: "The PROP configuration service could not be reached.",
  UNAUTHORIZED: "Operator authentication is required.",
  FORBIDDEN: "This PROP configuration operation is not permitted.",
  VALIDATION_ERROR: "The submitted PROP configuration is invalid.",
  REVISION_CONFLICT: "The PROP configuration changed on the server.",
  CORRUPT: "The persisted PROP configuration is unreadable.",
  UNAVAILABLE: "The PROP configuration service is unavailable.",
  INVALID_RESPONSE: "The PROP configuration service returned an invalid response.",
  UNKNOWN_ERROR: "The PROP configuration request could not be completed.",
});

export class PropConfigurationDataError extends Error {
  constructor({ code, httpStatus = null, operation, backendCode = null, fields = null }) {
    const safeCode = Object.values(PROP_CONFIGURATION_ERROR_CODE).includes(code)
      ? code
      : PROP_CONFIGURATION_ERROR_CODE.UNKNOWN_ERROR;
    super(SAFE_MESSAGES[safeCode]);
    this.name = "PropConfigurationDataError";
    this.code = safeCode;
    this.httpStatus = httpStatus;
    this.operation = operation;
    this.backendCode = backendCode;
    this.fields = fields;
  }
}

function errorCodeForStatus(status, backendCode) {
  if (status === 401) return PROP_CONFIGURATION_ERROR_CODE.UNAUTHORIZED;
  if (status === 403) return PROP_CONFIGURATION_ERROR_CODE.FORBIDDEN;
  if (status === 409) return PROP_CONFIGURATION_ERROR_CODE.REVISION_CONFLICT;
  if (status === 503 && backendCode === "PROP_CONFIGURATION_CORRUPT") {
    return PROP_CONFIGURATION_ERROR_CODE.CORRUPT;
  }
  if (status === 503) return PROP_CONFIGURATION_ERROR_CODE.UNAVAILABLE;
  if (status === 400 || status === 415 || status === 422) {
    return PROP_CONFIGURATION_ERROR_CODE.VALIDATION_ERROR;
  }
  return PROP_CONFIGURATION_ERROR_CODE.UNKNOWN_ERROR;
}

function parseErrorBody(text) {
  if (typeof text !== "string" || text.length === 0 || text.length > 8192) return null;
  try {
    const parsed = JSON.parse(text);
    if (!parsed || typeof parsed !== "object") return null;
    const error = parsed.error && typeof parsed.error === "object" ? parsed.error : parsed;
    const code = typeof error.code === "string" ? error.code : null;
    const fields = error.fields && typeof error.fields === "object" ? error.fields : null;
    return { backendCode: code, fields };
  } catch {
    return null;
  }
}

async function requestJson(url, {
  operation,
  method = "GET",
  payload,
  signal,
  timeoutMs = DEFAULT_TIMEOUT_MS,
  fetchImpl = globalThis.fetch,
} = {}) {
  if (typeof fetchImpl !== "function") {
    throw new PropConfigurationDataError({
      code: PROP_CONFIGURATION_ERROR_CODE.NETWORK_ERROR,
      operation,
    });
  }
  const controller = new AbortController();
  let timedOut = false;
  let timeoutId = null;
  const abortFromCaller = () => controller.abort(signal?.reason);
  if (signal) {
    if (signal.aborted) abortFromCaller();
    else signal.addEventListener("abort", abortFromCaller, { once: true });
  }
  if (timeoutMs !== null) {
    timeoutId = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
  }
  try {
    const csrfToken = SAFE_METHODS.has(method) ? null : readCsrfToken();
    const response = await fetchImpl(url, {
      method,
      headers: {
        Accept: "application/json",
        ...(payload === undefined ? {} : { "Content-Type": "application/json" }),
        ...(csrfToken ? { [CSRF_TOKEN_HEADER]: csrfToken } : {}),
      },
      body: payload === undefined ? undefined : JSON.stringify(payload),
      credentials: "same-origin",
      signal: controller.signal,
    });
    const text = await response.text();
    if (!response.ok) {
      const parsed = parseErrorBody(text);
      const backendCode = parsed?.backendCode ?? null;
      throw new PropConfigurationDataError({
        code: errorCodeForStatus(response.status, backendCode),
        httpStatus: response.status,
        operation,
        backendCode,
        fields: parsed?.fields ?? null,
      });
    }
    if (text.length === 0) {
      throw new PropConfigurationDataError({
        code: PROP_CONFIGURATION_ERROR_CODE.INVALID_RESPONSE,
        httpStatus: response.status,
        operation,
      });
    }
    try {
      return JSON.parse(text);
    } catch {
      throw new PropConfigurationDataError({
        code: PROP_CONFIGURATION_ERROR_CODE.INVALID_RESPONSE,
        httpStatus: response.status,
        operation,
      });
    }
  } catch (error) {
    if (error instanceof PropConfigurationDataError) throw error;
    if (timedOut) {
      throw new PropConfigurationDataError({
        code: PROP_CONFIGURATION_ERROR_CODE.TIMEOUT,
        operation,
      });
    }
    if (signal?.aborted || error?.name === "AbortError") {
      throw new PropConfigurationDataError({
        code: PROP_CONFIGURATION_ERROR_CODE.ABORTED,
        operation,
      });
    }
    throw new PropConfigurationDataError({
      code: PROP_CONFIGURATION_ERROR_CODE.NETWORK_ERROR,
      operation,
    });
  } finally {
    if (timeoutId !== null) clearTimeout(timeoutId);
    signal?.removeEventListener("abort", abortFromCaller);
  }
}

export function getPropProviders(options = {}) {
  return requestJson(API.propConfigurationProviders(), {
    ...options,
    operation: "GET_PROVIDERS",
  });
}

export function getPropChallenges(providerId, options = {}) {
  const query = new URLSearchParams({ providerId: String(providerId) });
  return requestJson(`${API.propConfigurationChallenges()}?${query.toString()}`, {
    ...options,
    operation: "GET_CHALLENGES",
  });
}

export function getPropPhases(providerId, challengeId, options = {}) {
  const query = new URLSearchParams({
    providerId: String(providerId),
    challengeId: String(challengeId),
  });
  return requestJson(`${API.propConfigurationPhases()}?${query.toString()}`, {
    ...options,
    operation: "GET_PHASES",
  });
}

export function getPropConfiguration(
  { providerId, challengeId, phaseId, accountId = "UNLINKED" },
  options = {},
) {
  const query = new URLSearchParams({
    providerId: String(providerId),
    challengeId: String(challengeId),
    phaseId: String(phaseId),
    accountId: String(accountId || "UNLINKED"),
  });
  return requestJson(`${API.propConfigurationConfiguration()}?${query.toString()}`, {
    ...options,
    operation: "GET_CONFIGURATION",
  });
}

export function updatePropConfiguration(payload, options = {}) {
  return requestJson(API.propConfigurationConfiguration(), {
    ...options,
    operation: "UPDATE_CONFIGURATION",
    method: "PUT",
    payload,
  });
}

export function getPropConfigurationStatus(options = {}) {
  return requestJson(API.propConfigurationStatus(), {
    ...options,
    operation: "GET_STATUS",
  });
}
