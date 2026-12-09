import test from "node:test";
import assert from "node:assert/strict";

import {
    PROBE_TIMEOUT_MS,
    READ_TIMEOUT_MS,
    classifyDevelopmentCommandFailure,
    describeDevelopmentCommandFailure,
    getAgentRuntimeStatus,
    getDevelopmentCommandOverview,
    getTasks,
    timeoutForEndpoint,
} from "./developmentCommandClient.js";

test("cheap reads and expensive probes get different request budgets", () => {
    assert.ok(PROBE_TIMEOUT_MS > READ_TIMEOUT_MS);
    // The Supervisor snapshot can hold the backend for several seconds while
    // this panel loads; the read budget must stay above that contention window.
    assert.ok(READ_TIMEOUT_MS >= 15_000);
    assert.equal(timeoutForEndpoint("/api/development-command/agent-runtime/status"), PROBE_TIMEOUT_MS);
    assert.equal(timeoutForEndpoint("/api/development-command/real-agent-acceptance/status"), PROBE_TIMEOUT_MS);
    assert.equal(timeoutForEndpoint("/api/development-command/sandbox-acceptance"), PROBE_TIMEOUT_MS);
    assert.equal(timeoutForEndpoint("/api/development-command/overview"), READ_TIMEOUT_MS);
    assert.equal(timeoutForEndpoint("/api/development-command/development-tasks"), READ_TIMEOUT_MS);
    // Query strings must not change the classification.
    assert.equal(timeoutForEndpoint("/api/development-command/tasks?limit=20"), READ_TIMEOUT_MS);
});

test("a timeout is distinguishable from an HTTP error and an expired session", async () => {
    const slowFetch = (url, request) => new Promise((resolve, reject) => {
        request.signal.addEventListener("abort", () => {
            const error = new Error("aborted");
            error.name = "AbortError";
            reject(error);
        });
    });

    await assert.rejects(
        getDevelopmentCommandOverview({ fetchImpl: slowFetch, timeoutMs: 10 }),
        (error) => {
            assert.equal(error.code, "TIMEOUT");
            assert.equal(classifyDevelopmentCommandFailure(error), "TIMEOUT");
            return true;
        },
    );

    await assert.rejects(
        getDevelopmentCommandOverview({
            fetchImpl: async () => new Response("<html>bad gateway</html>", { status: 500 }),
        }),
        (error) => {
            assert.equal(error.code, "HTTP_ERROR");
            assert.equal(error.status, 500);
            assert.equal(classifyDevelopmentCommandFailure(error), "HTTP");
            return true;
        },
    );

    await assert.rejects(
        getDevelopmentCommandOverview({
            fetchImpl: async () => Response.json({ detail: { status: "INTERNAL" } }, { status: 502 }),
        }),
        (error) => {
            // A server-declared status is preserved, but the failure is still
            // classified as an HTTP error (never as a timeout or auth failure).
            assert.equal(error.code, "INTERNAL");
            assert.equal(classifyDevelopmentCommandFailure(error), "HTTP");
            return true;
        },
    );

    await assert.rejects(
        getTasks({ operatorView: true, fetchImpl: async () => Response.json({}, { status: 401 }) }),
        (error) => {
            assert.equal(error.code, "UNAUTHENTICATED");
            assert.equal(classifyDevelopmentCommandFailure(error), "AUTH");
            return true;
        },
    );
});

test("a caller abort is reported as CANCELLED, not as a timeout", async () => {
    const controller = new AbortController();
    const slowFetch = (url, request) => new Promise((resolve, reject) => {
        request.signal.addEventListener("abort", () => {
            const error = new Error("aborted");
            error.name = "AbortError";
            reject(error);
        });
    });

    const pending = getAgentRuntimeStatus({ fetchImpl: slowFetch, signal: controller.signal, timeoutMs: 5_000 });
    controller.abort();
    await assert.rejects(pending, (error) => {
        assert.equal(error.code, "CANCELLED");
        assert.equal(classifyDevelopmentCommandFailure(error), "CANCELLED");
        return true;
    });
});

test("failure descriptions name the failure kind so a timeout is not shown as a generic error", () => {
    assert.match(describeDevelopmentCommandFailure({ code: "TIMEOUT", message: "Request timed out." }), /タイムアウト/);
    assert.match(describeDevelopmentCommandFailure({ code: "UNAUTHENTICATED", message: "no" }), /認証エラー/);
    assert.match(
        describeDevelopmentCommandFailure({ code: "HTTP_ERROR", status: 502, message: "bad gateway" }),
        /HTTPエラー \(HTTP 502\)/,
    );
    assert.match(describeDevelopmentCommandFailure({ code: "NETWORK_ERROR", message: "down" }), /接続エラー/);
});
