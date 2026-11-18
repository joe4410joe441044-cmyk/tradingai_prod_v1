import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
    HYRO_PRETRADE_MAX_AGE_MS,
    hyroPretradeFreshness,
    isHyroPretradeReadyState,
    validateHyroPretrade,
} from "./hyroTrialPretradeApi.js";
import { deriveHyroSettingsRevision } from "./hyroTrialOperatorFeature.js";

const now = Date.now();

const projection = (overrides = {}) => ({
    state: "READY",
    source: "HYRO_OFFICIAL_MCP_READ_PREVIEW_ONLY",
    observedAt: new Date(now - 10_000).toISOString(),
    ageSeconds: 10,
    stale: false,
    target: {
        account: "対象Trial（ID非表示・完全一致確認済み）",
        accountVerified: true,
        stage: "EVALUATION",
        expiry: "2026-11-19T00:00:00+00:00",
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
    blockers: [],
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

test("freshness expires after five minutes and invalid timestamps fail closed", () => {
    assert.equal(hyroPretradeFreshness(projection(), now).fresh, true);
    const old = projection({ observedAt: new Date(now - HYRO_PRETRADE_MAX_AGE_MS - 1_000).toISOString() });
    assert.equal(hyroPretradeFreshness(old, now).fresh, false);
    assert.equal(hyroPretradeFreshness({ observedAt: "not-a-date" }, now).fresh, false);
    assert.equal(validateHyroPretrade(old), null);
});

test("out-of-scope, secret-bearing, or mutating projections are rejected", () => {
    assert.equal(validateHyroPretrade(projection({ mutationCalls: 1 })), null);
    assert.equal(validateHyroPretrade(projection({ orderCalls: 1 })), null);
    assert.equal(validateHyroPretrade(projection({ debug: { trialPublicId: "secret" } })), null);
    assert.equal(validateHyroPretrade(projection({
        order: { ...projection().order, side: "SELL" },
    })), null);
    assert.equal(validateHyroPretrade(projection({
        order: { ...projection().order, maximumSubmissions: 2 },
    })), null);
    assert.equal(validateHyroPretrade(projection({
        target: { ...projection().target, accountVerified: false },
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
