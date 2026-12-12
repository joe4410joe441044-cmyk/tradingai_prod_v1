import { useCallback, useEffect, useRef, useState } from "react";

import { authenticatedControlRequest } from "../../auth/operatorAuth.js";
import { buildPaperProfileDraft } from "../view/moneyManagementPropPaperProfileModel.js";

const BASE = "/api/prop/paper-profile";

export class PaperProfileRequestError extends Error {
    constructor(message, code = "PROFILE_UNKNOWN_ERROR", fields = {}) {
        super(message);
        this.name = "PaperProfileRequestError";
        this.code = code;
        this.fields = fields && typeof fields === "object" ? fields : {};
    }
}

async function readJson(response) {
    try {
        return await response.json();
    } catch {
        return null;
    }
}

function failureOf(body, status) {
    if (body && typeof body === "object" && body.ok === false) {
        return new PaperProfileRequestError(
            body.message || "The request could not be completed.",
            body.code || "PROFILE_UNKNOWN_ERROR",
            body.fields,
        );
    }
    if (status === 401 || status === 403) {
        return new PaperProfileRequestError(
            "Operator authentication and CSRF token are required.",
            status === 401 ? "UNAUTHORIZED" : "FORBIDDEN",
        );
    }
    return new PaperProfileRequestError(
        `The request failed with HTTP ${status}.`,
        "PROFILE_HTTP_ERROR",
    );
}

export function usePropPaperProfile({ enabled = true } = {}) {
    const [status, setStatus] = useState(null);
    const [capabilities, setCapabilities] = useState(null);
    const [loading, setLoading] = useState(false);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState(null);
    const [feedback, setFeedback] = useState(null);
    const statusRef = useRef(null);

    const applyStatus = useCallback((next) => {
        if (!next || typeof next !== "object") return;
        statusRef.current = next;
        setStatus(next);
        if (next.capabilities) setCapabilities(next.capabilities);
    }, []);

    const refresh = useCallback(async ({ signal } = {}) => {
        setLoading(true);
        try {
            const response = await authenticatedControlRequest(BASE, {
                method: "GET",
                cache: "no-store",
                headers: { Accept: "application/json" },
                signal,
            });
            const body = await readJson(response);
            if (!response.ok) throw failureOf(body, response.status);
            if (signal?.aborted) return null;
            applyStatus(body);
            setError(null);
            return body;
        } catch (caught) {
            if (caught?.name === "AbortError" || signal?.aborted) return null;
            setError(caught instanceof PaperProfileRequestError
                ? caught
                : new PaperProfileRequestError(caught?.message || "PROFILE_READ_FAILED", "PROFILE_READ_FAILED"));
            return null;
        } finally {
            if (!signal?.aborted) setLoading(false);
        }
    }, [applyStatus]);

    const mutate = useCallback(async (path, { method = "POST", payload = {} } = {}) => {
        setBusy(true);
        setFeedback(null);
        try {
            const response = await authenticatedControlRequest(`${BASE}${path}`, {
                method,
                cache: "no-store",
                headers: { Accept: "application/json", "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const body = await readJson(response);
            if (!response.ok) throw failureOf(body, response.status);
            applyStatus(body?.status);
            setError(null);
            return body;
        } catch (caught) {
            const failure = caught instanceof PaperProfileRequestError
                ? caught
                : new PaperProfileRequestError(caught?.message || "PROFILE_REQUEST_FAILED", "PROFILE_REQUEST_FAILED");
            setError(failure);
            return null;
        } finally {
            setBusy(false);
        }
    }, [applyStatus]);

    useEffect(() => {
        if (!enabled) return undefined;
        const controller = new AbortController();
        void refresh({ signal: controller.signal });
        return () => controller.abort();
    }, [enabled, refresh]);

    const revision = () => {
        const current = statusRef.current;
        const value = current?.profileRevision;
        return Number.isInteger(value) && value >= 0 ? value : 0;
    };

    const after = (result, message) => {
        if (result) setFeedback(message(result));
        return result;
    };

    const saveDraft = useCallback(async (form) => after(
        await mutate("/draft", { method: "PUT", payload: { ...buildPaperProfileDraft(form), expectedRevision: revision() } }),
        (result) => `DRAFT SAVED · REV ${result?.status?.profileRevision ?? "?"} · NOT APPLIED TO RUNTIME`,
    ), [mutate]);

    const validate = useCallback(async () => after(
        await mutate("/validate", { payload: { expectedRevision: revision() } }),
        (result) => `VALIDATED · REV ${result?.status?.profileRevision ?? "?"}`,
    ), [mutate]);

    const confirm = useCallback(async () => after(
        await mutate("/confirm", { payload: { expectedRevision: revision() } }),
        (result) => `CONFIRMED · REV ${result?.status?.profileRevision ?? "?"} · NOT YET ACTIVE`,
    ), [mutate]);

    const activate = useCallback(async () => after(
        await mutate("/activate", { payload: { expectedRevision: revision() } }),
        (result) => `ACTIVATED · RUNTIME ${result?.runtimeApplicationStatus ?? "UNKNOWN"}`,
    ), [mutate]);

    const deactivate = useCallback(async () => after(
        await mutate("/deactivate", { payload: { expectedRevision: revision() } }),
        () => "DEACTIVATED · RUNTIME DETACHED",
    ), [mutate]);

    const restart = useCallback(async () => after(
        await mutate("/restart", { payload: { expectedRevision: revision() } }),
        () => "RESTARTED · STOP RELEASE REQUESTED",
    ), [mutate]);

    return {
        status,
        capabilities,
        loading,
        busy,
        error,
        feedback,
        refresh,
        saveDraft,
        validate,
        confirm,
        activate,
        deactivate,
        restart,
    };
}
