import assert from "node:assert/strict";
import test from "node:test";

import {
    buildHyroObservationView,
    formatAge,
    formatDecimalDisplay,
    formatObservedAtJst,
    formatObservedAtUtc,
    formatQuantityDisplay,
    summarizeBlockers,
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
                instruments: [{
                    symbol: "BTCUSDT", contractType: "LinearPerpetual", venue: "HYRO_MCP",
                    qtyStep: "0.001", minQty: "0.001", maxQty: "1500.000",
                    tickSize: "0.10", minNotional: "5",
                }],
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
    assert.equal(view.freshnessText, "STALE（保存観測が古い）");
    assert.match(view.ageText, /時間/);
    assert.equal(view.badge, "公式取得済み・保存観測（閲覧専用）");
    assert.match(view.disclaimer, /現在の残高・FLAT・注文適格性・接続状態として扱いません/);
    assert.equal(view.notLiveObservation, true);
    assert.match(view.staleNote, /現在の状態ではありません/);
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
    assert.equal(view.account.equityText, "24,999.834525");
    assert.equal(view.technical.rawEquity, "24999.834525573635");
    const instrument = view.universe.instruments[0];
    assert.equal(instrument.symbol, "BTCUSDT");
    assert.equal(instrument.category, "未確認");
    assert.equal(instrument.contractMultiplier, "未確認");
    assert.equal(instrument.takerFee, "未確認");
    assert.equal(instrument.minQtyText, "0.001");
    assert.equal(instrument.maxQtyText, "1,500");
});

test("six NORMAL-parity areas keep data kind, timestamp, main values and missing reasons", () => {
    const view = buildHyroObservationView(model());
    assert.deepEqual(view.sections.map(({ id }) => id), [
        "account-connection",
        "market-selection",
        "strategy-micro-edge",
        "money-management",
        "execution-positions",
        "trading-cycle",
    ]);
    for (const area of view.sections) {
        assert.match(area.dataKind, /保存実観測|合成検証|未確認/);
        assert.match(area.evidence, /観測|検証根拠|根拠/);
        assert.ok(area.metrics.length > 0);
        assert.ok(area.missing.length > 0);
    }
    const execution = view.sections.find(({ id }) => id === "execution-positions");
    assert.match(execution.state, /観測時点/);
    assert.doesNotMatch(execution.state, /現在FLAT/);
    assert.match(execution.note, /取得範囲・完全性が異なります/);
    const money = view.sections.find(({ id }) => id === "money-management");
    assert.match(money.missing.join(" "), /設定連携未実装/);
    assert.match(money.metrics.map(({ label }) => label).join(" "), /観測時点・現在値ではありません/);
    // Historical observations are never presented as the current value.
    assert.equal(view.historical, true);
    assert.equal(view.notCurrentValue, true);
    assert.ok(view.accountIdentity.length > 0);
    const flatMetric = execution.metrics.find(({ label }) => label === "現在のFLAT");
    assert.match(flatMetric.value, /未確認/);
    assert.doesNotMatch(execution.state, /^FLAT確認済み$/);
    const selection = view.sections.find(({ id }) => id === "market-selection");
    const quantity = selection.metrics.find(({ label }) => label.startsWith("契約数量"));
    assert.equal(quantity.value, "0.001 / 1,500");
    assert.doesNotMatch(quantity.value, /^0 \/ 0$/);
});

test("JST is the primary observation time and UTC stays in technical detail", () => {
    const view = buildHyroObservationView(model());
    assert.match(view.observedAtJstText, /JST$/);
    assert.match(view.technical.observedAtUtc, /^2026-11-28 01:13:46/);
    assert.equal(formatObservedAtUtc("2026-11-28T01:13:46.830056Z"), "2026-11-28 01:13:46.830Z");
    assert.match(formatObservedAtJst("2026-11-28T01:13:46.830056Z"), /2026/);
    assert.equal(formatObservedAtUtc("invalid"), "未確認");
});

test("primary blockers are summarized in Japanese with raw codes kept for details", () => {
    const view = buildHyroObservationView(model());
    assert.match(view.primaryBlockers.map(({ label }) => label).join(" "), /ライブ市場データが未接続/);
    assert.deepEqual(view.technical.rawBlockers, ["NO_CONFIRMED_LIVE_MARKET_FEED"]);
    const summary = summarizeBlockers(["PROVIDER_UNIVERSE_UNKNOWN", "PROVIDER_UNIVERSE_UNKNOWN"]);
    assert.equal(summary.length, 1);
    assert.match(summary[0].label, /Provider全銘柄一覧が未取得/);
    assert.equal(summarizeBlockers(null).length, 0);
});

test("amount and quantity formatting keeps precision and never shows non-zero as zero", () => {
    assert.equal(formatDecimalDisplay("24999.834525573635"), "24,999.834525");
    assert.equal(formatDecimalDisplay("0.0000001"), "0.0000001");
    assert.equal(formatDecimalDisplay("-42.000009"), "−42.000009");
    assert.equal(formatDecimalDisplay(null), "未確認");
    assert.equal(formatDecimalDisplay("not-a-number"), "未確認");
    assert.equal(formatQuantityDisplay("0.0004", "0.001"), "0.0004");
    assert.equal(formatQuantityDisplay("12.34567", "0.001"), "12.345");
    assert.notEqual(formatQuantityDisplay("0.0004", "0.001"), "0");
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

test("saved analysis is shown apart from execution evaluation and is not live permission", () => {
    const view = buildHyroObservationView(model({
        savedAnalysis: {
            notLiveObservation: true,
            orderAuthority: false,
            analysisStrategyEvaluated: true,
            strategyEvaluated: false,
            analysisRankingStatus: "RANKED_CANDIDATES_AVAILABLE",
            analysisTopSymbol: "BTCUSDT",
            microEdgeAction: "NO_TRADE",
            microEdgeDecision: "HOLD",
            microEdgeReason: "LIQUIDITY_INSTABILITY",
            executionStatus: "NO_EXECUTABLE_SYMBOL",
            executionRootReasons: ["MM_ENTRY_LOCKED", "PROP_AUTHORITY_UNAVAILABLE"],
            moneyManagementStatus: "NOT_SIZED",
        },
    }));
    assert.equal(view.analysisStrategyEvaluated, true);
    assert.equal(view.strategyEvaluated, false);
    assert.equal(view.orderControlsEnabled, false);
    assert.equal(view.botControlsEnabled, false);
    assert.equal(view.canExecute, "保存済み観測の再読込（GET）のみ");
    const strategy = view.sections.find(({ id }) => id === "strategy-micro-edge");
    assert.equal(strategy.dataKind, "保存実観測");
    assert.match(strategy.state, /取引しない/);
    assert.match(strategy.state, /HOLD/);
    assert.match(strategy.state, /保存時点/);
    assert.match(strategy.note, /取引許可でも現在のライブ状態でもありません/);
    const money = view.sections.find(({ id }) => id === "money-management");
    assert.match(money.state, /資金管理によりエントリー不可/);
    assert.match(money.state, /PROP権限が未確認/);
    const selection = view.sections.find(({ id }) => id === "market-selection");
    assert.match(selection.metrics.map(({ value }) => value).join(" "), /BTCUSDT/);
});
