import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
    HYRO_PRETRADE_MAX_AGE_MS,
    hasHyroPretradeProjection,
    hyroPretradeFreshness,
    isHyroPretradeReadyState,
    pretradeReadItemStatuses,
    validateHyroPretrade,
} from "./hyroTrialPretradeApi.js";
import { deriveHyroSettingsRevision } from "./hyroTrialOperatorFeature.js";

const now = Date.now();

const projection = (overrides = {}) => ({
    state: "READY",
    readStatus: "SUCCESS",
    source: "HYRO_OFFICIAL_MCP_READ_PREVIEW_ONLY",
    observedAt: new Date(now - 10_000).toISOString(),
    ageSeconds: 10,
    stale: false,
    target: {
        account: "対象Trial（ID非表示・完全一致確認済み）",
        accountVerified: true,
        stage: "EVALUATION",
        expiry: "2026-11-19T00:00:00+00:00",
        expiryStatus: "CONFIRMED",
        expirySource: "OFFICIAL",
        key: "0123456789abcdef0123456789abcdef",
        binding: "BOUND",
    },
    read: {
        challenge: { status: "active", stageType: "EVALUATION" },
        stage: { type: "EVALUATION" },
        metrics: { currentLoss: "0", currentDrawdown: "0" },
        positions: [],
        openOrders: [],
        instrument: { symbol: "BTCUSDT", minOrderQty: "0.001" },
        preview: { referencePrice: "50000", estimatedNotional: "50" },
    },
    order: {
        symbol: "BTCUSDT", side: "BUY", type: "MARKET", leverage: "1x",
        quantity: "0.001", estimatedNotional: "50 USDT", maximumSubmissions: 1,
    },
    containment: {
        lossMonitoringThreshold: "25 USDT (NOT GUARANTEED)",
        monitoringDeadline: "30 seconds",
        cancel: "SAME_ORDER_LINK_ID_MAX_ONCE",
        close: "ONE_WAY_EXPOSURE_REDUCE_ONLY_MAX_ONCE",
        fill: "UNKNOWN",
    },
    preOrderValidity: {
        status: "PASS",
        targetMatches: true,
        challengeActive: true,
        stageConfirmed: true,
        riskConfirmed: true,
        instrumentConfirmed: true,
        positionsComplete: true,
        ordersComplete: true,
        expiryStatus: "CONFIRMED",
        hardReasons: [],
        unknownReasons: [],
    },
    orderAuthority: "BLOCKED",
    blockers: [],
    individualBlockers: {},
    toolCalls: "get_challenge,get_stage_metrics",
    mutationCalls: 0,
    orderCalls: 0,
    ...overrides,
});

test("pretrade projection is bounded to the accepted order and termination scope", () => {
    const result = validateHyroPretrade(projection());
    assert.equal(result.state, "READY");
    assert.equal(result.order.symbol, "BTCUSDT");
    assert.equal(result.order.side, "BUY");
    assert.equal(result.order.type, "MARKET");
    assert.equal(result.order.leverage, "1x");
    assert.equal(result.order.maximumSubmissions, 1);
    assert.equal(result.orderCalls, 0);
    assert.equal(result.mutationCalls, 0);
    assert.equal(isHyroPretradeReadyState(result.state), true);
    assert.equal(isHyroPretradeReadyState("READY_SAMPLE"), true);
    assert.equal(isHyroPretradeReadyState("BLOCKED"), false);
});

test("freshness: stale projection stays displayable but is never order-ready", () => {
    assert.equal(hyroPretradeFreshness(projection(), now).fresh, true);
    const old = projection({ observedAt: new Date(now - HYRO_PRETRADE_MAX_AGE_MS - 1_000).toISOString() });
    assert.equal(hyroPretradeFreshness(old, now).fresh, false);
    assert.equal(hyroPretradeFreshness({ observedAt: "not-a-date" }, now).fresh, false);
    // An unparseable timestamp still fails closed.
    assert.equal(validateHyroPretrade(projection({ observedAt: "not-a-date" })), null);
    // A stale but valid projection is shown with its original observedAt and a
    // truthful stale flag; order authority stays closed.
    const stale = validateHyroPretrade(old);
    assert.notEqual(stale, null);
    assert.equal(stale.stale, true);
    assert.equal(stale.observedAt, old.observedAt);
    assert.equal(stale.target.key, "0123456789abcdef0123456789abcdef");
    assert.equal(stale.order.symbol, "BTCUSDT");
    assert.equal(stale.orderAuthority, "BLOCKED");
});

test("per-item connection status never implies order readiness", () => {
    const fresh = pretradeReadItemStatuses(validateHyroPretrade(projection()).read);
    assert.deepEqual(
        fresh.map((item) => [item.name, item.status]),
        [
            ["challenge", "SUCCESS"], ["stage", "SUCCESS"], ["metrics", "SUCCESS"],
            ["positions", "SUCCESS"], ["openOrders", "SUCCESS"],
            ["instrument", "SUCCESS"], ["preview", "SUCCESS"],
        ],
    );
    const partial = pretradeReadItemStatuses({ challenge: { status: "expired" }, stage: { type: "evaluation" } });
    assert.equal(partial.find((item) => item.name === "challenge").status, "SUCCESS");
    assert.equal(partial.find((item) => item.name === "metrics").status, "UNAVAILABLE");
    assert.equal(partial.find((item) => item.name === "preview").status, "UNAVAILABLE");
});

test("partial read with unknown expiry stays displayable and orders stay blocked", () => {
    const partial = projection({
        state: "PARTIAL",
        readStatus: "PARTIAL",
        target: {
            ...projection().target,
            accountVerified: false,
            expiry: null,
            expiryStatus: "UNCONFIRMED",
            expirySource: "UNKNOWN",
        },
        order: { ...projection().order, quantity: null, estimatedNotional: null },
        blockers: ["HYRO_TRIAL_EXPIRY_UNCONFIRMED"],
        individualBlockers: { expiry: "HYRO_TRIAL_EXPIRY_UNCONFIRMED" },
    });
    const result = validateHyroPretrade(partial);
    assert.equal(result.state, "PARTIAL");
    assert.equal(result.readStatus, "PARTIAL");
    assert.equal(result.target.expiry, null);
    assert.equal(result.target.expiryStatus, "UNCONFIRMED");
    assert.equal(result.order.quantity, null);
    assert.equal(result.orderAuthority, "BLOCKED");
    assert.equal(result.individualBlockers.expiry, "HYRO_TRIAL_EXPIRY_UNCONFIRMED");
    assert.equal(isHyroPretradeReadyState(result.state), false);
});

test("operator expiry input is not treated as confirmed readiness", () => {
    const result = validateHyroPretrade(projection({
        state: "PARTIAL",
        target: {
            ...projection().target,
            expiryStatus: "OPERATOR_INPUT",
            expirySource: "OPERATOR_INPUT",
        },
        blockers: ["HYRO_TRIAL_EXPIRY_OPERATOR_INPUT_NOT_OFFICIAL"],
    }));
    assert.equal(result.target.expiryStatus, "OPERATOR_INPUT");
    assert.equal(result.target.expirySource, "OPERATOR_INPUT");
    assert.equal(isHyroPretradeReadyState(result.state), false);
});

test("unknown official expiry with PASS validity stays displayable and ready", () => {
    const unknownExpiry = projection({
        target: {
            ...projection().target,
            expiry: null,
            expiryStatus: "UNCONFIRMED",
            expirySource: "UNKNOWN",
        },
        preOrderValidity: { ...projection().preOrderValidity, expiryStatus: "UNCONFIRMED" },
    });
    const result = validateHyroPretrade(unknownExpiry);
    assert.equal(result.state, "READY");
    assert.equal(result.target.expiry, null);
    assert.equal(result.target.expiryStatus, "UNCONFIRMED");
    assert.equal(result.target.key, "0123456789abcdef0123456789abcdef");
    assert.equal(result.target.binding, "BOUND");
    assert.equal(result.preOrderValidity.status, "PASS");
    assert.equal(result.orderAuthority, "BLOCKED");
});

test("target binding key is validated and validity output is sanitized", () => {
    assert.equal(validateHyroPretrade(projection({
        target: { ...projection().target, key: "NOT-A-SAFE-KEY" },
    })), null);
    const result = validateHyroPretrade(projection({
        preOrderValidity: {
            status: "BLOCKED",
            targetMatches: true,
            riskConfirmed: false,
            expiryStatus: "UNCONFIRMED",
            hardReasons: [],
            unknownReasons: ["HYRO_RISK_UNCONFIRMED", "raw-message"],
            rawMessage: "must-not-survive",
        },
    }));
    assert.equal(result.preOrderValidity.status, "BLOCKED");
    assert.equal(result.preOrderValidity.riskConfirmed, false);
    assert.deepEqual(result.preOrderValidity.unknownReasons, ["HYRO_RISK_UNCONFIRMED"]);
    assert.equal(JSON.stringify(result).includes("must-not-survive"), false);
});

test("out-of-scope, secret-bearing, or mutating projections are rejected", () => {
    assert.equal(validateHyroPretrade(projection({ mutationCalls: 1 })), null);
    assert.equal(validateHyroPretrade(projection({ orderCalls: 1 })), null);
    assert.equal(validateHyroPretrade(projection({ orderAuthority: "ENABLED" })), null);
    assert.equal(validateHyroPretrade(projection({ debug: { trialPublicId: "secret" } })), null);
    assert.equal(validateHyroPretrade(projection({
        order: { ...projection().order, side: "SELL" },
    })), null);
    assert.equal(validateHyroPretrade(projection({
        order: { ...projection().order, maximumSubmissions: 2 },
    })), null);
    assert.equal(validateHyroPretrade(projection({ containment: {} })), null);
    assert.equal(validateHyroPretrade(projection({ blockers: ["HYRO_PREFLIGHT_BLOCKED"] })).blockers[0], "HYRO_PREFLIGHT_BLOCKED");
});

test("settings revision changes with the saved strategy and risk values", () => {
    const base = {
        strategy: "TREND_FOLLOW_SAMPLE",
        riskPerTradePercent: "0.5",
        dailyLossLimitPercent: "3",
        maximumLossPercent: "5",
    };
    assert.equal(deriveHyroSettingsRevision(null), null);
    assert.equal(deriveHyroSettingsRevision(base), deriveHyroSettingsRevision({ ...base }));
    assert.notEqual(deriveHyroSettingsRevision(base), deriveHyroSettingsRevision({ ...base, riskPerTradePercent: "0.7" }));
});

test("operator surface displays the pretrade gate, warnings, and invalidation rules", async () => {
    const [surface, context, feature] = await Promise.all([
        readFile(new URL("../../components/prop-accounts/HyroTrialOperationSurface.jsx", import.meta.url), "utf8"),
        readFile(new URL("../../state/hyro-trial/HyroTrialOperatorContext.jsx", import.meta.url), "utf8"),
        readFile(new URL("./hyroTrialOperatorFeature.js", import.meta.url), "utf8"),
    ]);
    for (const expected of [
        "読み取り事前照会", "対象Trial", "取得時刻", "BTCUSDT", "BUY", "MARKET", "1x",
        "上限100 USDT以内", "新規送信上限", "損失監視閾値", "監視期限",
        "25 USDTの監視閾値は損失額の保証ではありません",
        "hard killや応答不明のcloseでは終了確認が残り得ます",
        "約定未確定はUNKNOWN", "画面準備状態", "外部発注の許可状態", "5分",
        "有効期限", "実注文", "部分成功", "期限切れ", "手入力（公式未確認）",
        "2つだけ", "公式応答による注文前有効性", "算出区別", "UNKNOWN単独では阻害しません",
    ]) {
        assert.match(surface, new RegExp(expected));
    }
    assert.doesNotMatch(surface, /\/api\//);
    assert.match(feature, /fetchHyroPretrade/);
    assert.match(feature, /runReadOnlyPretrade/);
    assert.match(context, /PRETRADE_STATE_EXPIRED/);
    assert.match(context, /setPretrade\(\{ state: "NOT_CHECKED"/);
    assert.match(context, /saveSelectedSettings/);
});

test("read diagnostics expose only safe failure classification fields", () => {
    const result = validateHyroPretrade(projection({
        readDiagnostics: {
            failureStage: "positions",
            failureCodes: { positions: "HYRO_MCP_TOOL_REPORTED_ERROR", raw: "secret" },
            itemsObtained: ["challenge", "raw-id"],
            inventoryVerified: true,
            errorClassifications: {
                positions: {
                    category: "AUTH_SCOPE",
                    confidence: "LOW",
                    evidence: ["MCP_TOOL_IS_ERROR", "MESSAGE_HINT"],
                    rawMessage: "must-not-survive",
                    jsonrpcCode: -32602,
                },
                raw: { category: "AUTH_SCOPE", confidence: "LOW", evidence: [] },
            },
        },
    }));
    assert.deepEqual(result.readDiagnostics, {
        failureStage: "positions",
        inventoryVerified: true,
        itemsObtained: ["challenge"],
        failureCodes: { positions: "HYRO_MCP_TOOL_REPORTED_ERROR" },
        errorClassifications: {
            positions: {
                category: "AUTH_SCOPE",
                confidence: "LOW",
                evidence: ["MCP_TOOL_IS_ERROR", "MESSAGE_HINT"],
                jsonrpcCode: -32602,
                httpStatus: null,
            },
        },
    });
    assert.equal(JSON.stringify(result).includes("must-not-survive"), false);
    assert.equal(result.orderAuthority, "BLOCKED");
});

test("blocked or stale result without a projection is not treated as renderable detail", () => {
    assert.equal(hasHyroPretradeProjection(projection()), true);
    assert.equal(hasHyroPretradeProjection(validateHyroPretrade(projection())), true);
    const blocked = { state: "BLOCKED", blockers: ["HYRO_PRETRADE_UNAVAILABLE"] };
    assert.equal(hasHyroPretradeProjection(blocked), false);
    assert.equal(hasHyroPretradeProjection({ ...blocked, target: {} }), false);
    assert.equal(hasHyroPretradeProjection(null), false);
});
