import test from "node:test";
import assert from "node:assert/strict";
import { getTask, getTasks, rejectOperatorApproval, submitTask } from "./developmentCommandClient.js";

const instruction = "  差分の確認をお願いします。\n<script>文字列</script>  ";
const options = {
    taskType: "GIT_STATUS_AUDIT", workstreamId: "DC", executionMode: "DIRECT_READONLY",
    submissionKey: "2c01ba1c-79c8-4176-9e54-73f17d957461", instruction,
};

test("submission preserves Japanese text and the deduplication key with CSRF protection", async (context) => {
    const previous = globalThis.document;
    globalThis.document = { cookie: "tradingai_csrf=test-token" };
    context.after(() => { globalThis.document = previous; });
    const received = [];
    const fetchImpl = async (url, request) => {
        received.push(JSON.parse(request.body));
        assert.equal(url, "/api/development-command/tasks");
        assert.equal(request.method, "POST");
        assert.equal(request.credentials, "same-origin");
        assert.equal(request.headers["X-TradingAI-CSRF"], "test-token");
        return Response.json({ task_id: "test" });
    };
    await submitTask({ ...options, fetchImpl });
    await submitTask({ ...options, fetchImpl });
    assert.deepEqual(received[0], received[1]);
    assert.equal(received[0].instruction, instruction);
    assert.equal(received[0].submission_key, options.submissionKey);
});

test("operator history and detail use protected queries and pagination", async () => {
    const calls = [];
    const fetchImpl = async (url) => {
        calls.push(new URL(url, "https://example.test"));
        return Response.json({});
    };
    await getTasks({ operatorView: true, limit: 20, offset: 20, status: "COMPLETED",
        workstreamId: "DC", createdFrom: "2026-12-09", fetchImpl });
    await getTask("id/one", { operatorView: true, fetchImpl });
    assert.deepEqual(Object.fromEntries(calls[0].searchParams), {
        operator_view: "true", limit: "20", offset: "20", status: "COMPLETED",
        workstream_id: "DC", created_from: "2026-12-09",
    });
    assert.equal(calls[1].pathname, "/api/development-command/tasks/id%2Fone");
    assert.equal(calls[1].searchParams.get("operator_view"), "true");
});

test("an expired session or submission error does not trigger a retry", async () => {
    let calls = 0;
    const fetchImpl = async () => {
        calls += 1;
        return Response.json({ detail: { status: "UNAUTHENTICATED" } }, { status: 401 });
    };
    await assert.rejects(submitTask({ ...options, fetchImpl }), { code: "UNAUTHENTICATED", status: 401 });
    assert.equal(calls, 1);
});

test("reject addresses the selected task without granting or starting a task", async () => {
    await rejectOperatorApproval("dc/abc", {}, {
        fetchImpl: async (url, request) => {
            assert.equal(url, "/api/development-command/operator-approval/dc%2Fabc/reject");
            assert.equal(request.method, "POST");
            return Response.json({ OPERATOR_APPROVAL_STATUS: "APPROVAL_REJECTED" });
        },
    });
});
