import assert from "node:assert/strict";
import test from "node:test";

import {
    buildHyroObservationView,
    formatAge,
    universeScopeLabel,
} from "./hyroObservationViewModel.js";

function model(overrides = {}) {
    return {
        observedAt: "2026-11-28T01:13:46.830056Z",
        ageSeconds: 5400,
        freshness: "STALE",
        stale: true,
        notLiveObservation: true,
        source: { observationVersion: "cc-hyro-universe-observation/v0.1", evidenceSha256: "c3e194fbf518f16b" },
        target: {
            provider: "HYRO", executionVenue: "HYRO_MCP", accountScope: "CURRENT_TRIAL_ONLY",
            challengeStatus: "active", stagePresent: true, stageType: "evaluation",
            identityVerified: true, opaqueKey: "2fd1a9aa347b5ee5",
        },
        account: {
            equity: "24999.834525573635", currentLoss: "0.165474426365",
            violationCount: 0, positionCount: 0, openOrderCount: 0,
            completeness: {
                positions: "COMPLETE", openOrders: "COMPLETE",
                conditionalOpenOrders: "UNCONFIRMED_NOT_CALLED", flatClaim: "FLAT_CONFIRMED",
            },
        },
        universe: {
            accountEligibilityIsNotListing: true,
            btcPresentInProviderList: false, btcPresentInRegisteredList: true,
            scopeNote: "provider list is not automatically complete",
            providerScope: { status: "UNKNOWN_UNIVERSE", symbols: [], instruments: [] },
            registeredScope: {
                status: "RESTRICTED_REGISTERED_UNIVERSE", symbols: ["BTCUSDT"],
                instruments: [{ symbol: "BTCUSDT", contractType: "LinearPerpetual", venue: "HYRO_MCP" }],
            },
        },
        marketData: { dataVenue: "UNKNOWN", executionVenue: "HYRO_MCP", liveEligibility: "UNKNOWN_BLOCKED", officialReadOnlyMarketFeedConfirmed: false, producerKindsImplemented: ["SYNTHETIC"], snapshotTaken: false, reason: "NO_FEED" },
        decisionOnly: { status: "DATA_UNAVAILABLE", reason: "NO_RANKABLE_MARKET", orderSent: false, signal: null, sizing: null },
        ffContract: { current: "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED", atObservation: "ABSENT_PROPOSAL_ONLY", orderAuthority: false, contractVersion: "work-ff-02-provider-selection/v1" },
        readiness: { autopilotReady: false, liveMarketFeedConnected: false, liveEligibility: "UNKNOWN_BLOCKED", microEdgeMM: "SYNTHETIC_ONLY_NOT_LIVE_READY", reason: "NO_FEED" },
        safety: { mutationCallCount: 0, orderCallCount: 0, productionImpact: "NONE" },
        blockers: ["NO_CONFIRMED_LIVE_MARKET_FEED"],
        ...overrides,
    };
}

test("renders stale snapshot with explicit non-live disclaimer", () => {
    const view = buildHyroObservationView(model());
    assert.equal(view.freshnessText, "STALE（古い観測）");
    assert.match(view.ageText, /時間/);
    assert.equal(view.badge, "閲覧専用 / 取得済みスナップショット");
    assert.match(view.disclaimer, /現在の残高・FLAT・注文適格性として扱いません/);
    assert.equal(view.notLiveObservation, true);
});

test("unknown provider scope is not shown as zero symbols", () => {
    const view = buildHyroObservationView(model());
    assert.match(view.universe.providerScope.label, /UNKNOWN_UNIVERSE/);
    assert.match(view.universe.providerScope.label, /範囲不明/);
    assert.match(view.universe.providerScope.symbolsText, /0銘柄とは判定しません/);
    assert.doesNotMatch(view.universe.providerScope.symbolsText, /^0$/);
});

test("restricted registered scope keeps BTCUSDT and does not claim eligibility", () => {
    const view = buildHyroObservationView(model());
    assert.match(view.universe.registeredScope.label, /RESTRICTED_REGISTERED_UNIVERSE/);
    assert.equal(view.universe.registeredScope.symbolsText, "BTCUSDT");
    assert.equal(view.universe.accountEligibilityIsNotListing, true);
});

test("unconfirmed conditional orders are never shown as zero", () => {
    const view = buildHyroObservationView(model());
    assert.equal(view.account.conditionalOrdersUnconfirmed, true);
    assert.match(view.account.conditionalOrdersState, /未確認/);
    assert.match(view.account.conditionalOrdersState, /0件と断定しません/);
});

test("FF contract shows present/not-integrated and autopilot not ready", () => {
    const view = buildHyroObservationView(model());
    assert.match(view.ffContract.label, /存在/);
    assert.match(view.ffContract.label, /未統合/);
    assert.equal(view.ffContract.orderAuthority, false);
    assert.equal(view.readiness.autopilotText, "自動運転 未準備");
    assert.equal(view.readiness.liveConnectedText, "live市場データ 未接続");
    assert.equal(view.readiness.microEdgeMM, "SYNTHETIC_ONLY_NOT_LIVE_READY");
});

test("missing instrument fields render as UNKNOWN and decimals are preserved", () => {
    const view = buildHyroObservationView(model());
    assert.equal(view.account.equityText, "24999.834525573635");
    const instrument = view.universe.instruments[0];
    assert.equal(instrument.symbol, "BTCUSDT");
    assert.equal(instrument.category, "未確認");
    assert.equal(instrument.contractMultiplier, "未確認");
    assert.equal(instrument.takerFee, "未確認");
});

test("formatAge formats ranges", () => {
    assert.equal(formatAge(5), "5秒前");
    assert.equal(formatAge(125), "2分前");
    assert.equal(formatAge(5400), "1時間30分前");
    assert.equal(formatAge(-1), "未確認");
});

test("universeScopeLabel handles missing scope", () => {
    assert.equal(universeScopeLabel(null).isUnknown, true);
});
