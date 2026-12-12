import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

/**
 * Work FF-03-R1 — Market Selection card acceptance (NORMAL / PROP parity,
 * compact default view, Japanese explanation, 4-decimal scores, bounded lists).
 *
 * The card is a read-only projection: these tests assert what an operator can
 * *see*, never that anything may be executed.
 */

const directory = dirname(fileURLToPath(import.meta.url));

const loadCard = async () => {
    const sourceUrl = new URL("./AutoMarketSelectionCard.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".ams-card-r1-"));
    const output = join(temporary, "AutoMarketSelectionCard.mjs");
    const modelUrl = pathToFileURL(join(directory,
        "../features/auto-market-selection/autoMarketSelectionModel.js")).href;
    const code = transformed.code
        .replace('from "../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelUrl}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=ams-r1`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const render = async (props) => {
    const { default: Card } = await loadCard();
    return renderToStaticMarkup(createElement(Card, props));
};

// Accordion panels are collapsed by default; these tests need the expanded
// panels, so useState is stubbed with a store that starts open.
const loadCardExpanded = async () => {
    const sourceUrl = new URL("./AutoMarketSelectionCard.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".ams-card-r1x-"));
    const output = join(temporary, "AutoMarketSelectionCard.mjs");
    const modelUrl = pathToFileURL(join(directory,
        "../features/auto-market-selection/autoMarketSelectionModel.js")).href;
    const reactStub = `data:text/javascript,${encodeURIComponent(`
export function useState(initial){
    const i = globalThis.__AMS_HOOK_INDEX__ || 0;
    globalThis.__AMS_HOOK_INDEX__ = i + 1;
    const store = globalThis.__AMS_HOOK_STORE__ || (globalThis.__AMS_HOOK_STORE__ = []);
    if (store[i] === undefined) store[i] = initial;
    return [store[i], (value) => { store[i] = typeof value === "function" ? value(store[i]) : value; }];
}`)}`;
    const code = transformed.code
        .replace('from "../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelUrl}";`)
        .replace('from "react";', `from "${reactStub}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?stub=${Date.now()}`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const renderExpanded = async (props) => {
    globalThis.__AMS_HOOK_STORE__ = [true, true, true, true, true, true];
    globalThis.__AMS_HOOK_INDEX__ = 0;
    const { default: Card } = await loadCardExpanded();
    return renderToStaticMarkup(createElement(Card, props));
};

const normalStatus = {
    availability: "AVAILABLE",
    selectionMode: "MANUAL",
    activeSymbol: null,
    requestedSymbol: "GALAUSDT",
    topCandidate: { symbol: "GALAUSDT", rankingScore: "0.9184000000000000000000000001" },
    autoRuntime: { mode: "MANUAL", runtimeState: "OBSERVING", status: "IDLE" },
    switch: { state: "IDLE", reasonCodes: [] },
    scanner: { status: "RANKED_CANDIDATES_AVAILABLE", universeCount: 512, evaluatedCount: 512 },
    ranking: { status: "RANKED_CANDIDATES_AVAILABLE", rankedCount: 512, topCandidate: { symbol: "GALAUSDT" } },
    capitalEligibility: { status: "ELIGIBLE", availableCapital: "1000", riskBudget: "5" },
    executionEligibility: {
        availability: "AVAILABLE", status: "NO_EXECUTABLE_SYMBOL",
        marketEligibleCount: 512, marketRejectedCount: 0,
        executionEligibleCount: 3, executionRejectedCount: 509,
        capitalEligibleCount: 3, capitalRejectedCount: 0,
        availableCapital: "1000", riskBudget: "5",
        selectedSymbol: null, candidates: [], candidateListStatus: "EMPTY",
        orderAuthority: false,
    },
    selectionExplanation: {
        subject: "TOP_CANDIDATE_PREVIEW",
        subjectSymbol: "GALAUSDT",
        summary: "GALAUSDT is the highest ranked candidate (score 0.9184) — preview only",
        summaryJa: "市場ランキング1位の候補は GALAUSDT です。スプレッドと流動性の評価が良好ですが、銘柄はまだ確定していません。",
        blockingReasonCodes: [],
    },
    candidateComparison: {
        anchorSymbol: "GALAUSDT",
        anchorRole: "PREVIEW_CANDIDATE",
        rows: [
            { symbol: "GALAUSDT", rank: 1, rankingScore: "0.9184000000000000000000000001",
              scoreDifference: "0", selectionStatus: "EXECUTION_ELIGIBLE", isReference: true,
              isCommitted: false, reasonCodes: [] },
            { symbol: "MEWUSDT", rank: 2, rankingScore: "0.9100", scoreDifference: "-0.0084",
              selectionStatus: "EXECUTION_INELIGIBLE", reasonCodes: ["MIN_NOTIONAL_UNMET"] },
            { symbol: "DYMUSDT", rank: 3, rankingScore: "0.9000", scoreDifference: "-0.0184",
              selectionStatus: "EXECUTION_ELIGIBLE", reasonCodes: [] },
        ],
        similarMarkets: {
            status: "UNAVAILABLE", method: "RANKING_FEATURE_VECTOR_V1", observations: 0,
            minimumObservations: 5, featureNames: [], missingFeatures: ["spreadScore"],
            normalization: "MIN_MAX_WITHIN_CYCLE_0_1",
            reasonCodes: ["SIMILARITY_ANCHOR_FEATURES_INCOMPLETE"],
        },
        fallbackCandidates: [
            { symbol: "DYMUSDT", rank: 3, rankingScore: "0.9000", selectionStatus: "EXECUTION_ELIGIBLE" },
        ],
        totalCandidates: 512, returned: 5, truncated: true,
    },
    freshness: { universe: "FRESH", scanner: "FRESH", ranking: "FRESH", mm: "FRESH" },
    selectionExplanationSource: "DERIVED_FROM_SELECTION_EVIDENCE",
    providerSelection: {
        provider: "KUCOIN_FUTURES", stage: "NORMAL", status: "NO_EXECUTABLE_SYMBOL",
        selectedSymbol: null, reasonCodes: [], orderAuthority: false,
    },
};

const propStatus = {
    availability: "UNAVAILABLE",
    selectionMode: "UNAVAILABLE",
    activeSymbol: null,
    requestedSymbol: null,
    topCandidate: {},
    autoRuntime: { mode: "MANUAL", runtimeState: "UNAVAILABLE", status: "UNAVAILABLE",
        reasonCodes: ["HYRO_SNAPSHOT_UNAVAILABLE", "OFFICIAL_UNIVERSE_UNAVAILABLE"] },
    switch: { state: "UNAVAILABLE", reasonCodes: [] },
    scanner: { status: "UNAVAILABLE" },
    ranking: { status: "UNAVAILABLE" },
    capitalEligibility: { status: "UNAVAILABLE", availableCapital: null, riskBudget: null },
    executionEligibility: {
        availability: "UNAVAILABLE", status: "UNAVAILABLE", selectedSymbol: null,
        candidates: [], candidateListStatus: "UNAVAILABLE", orderAuthority: false,
    },
    reasons: ["HYRO_SNAPSHOT_UNAVAILABLE", "OFFICIAL_UNIVERSE_UNAVAILABLE"],
    freshness: { universe: "UNKNOWN", scanner: "UNKNOWN", ranking: "UNKNOWN", mm: "UNKNOWN" },
    providerSelection: {
        provider: "HYROTRADER", providerDisplayName: "HyroTrader", stage: "PROP",
        accountType: "PROP", status: "UNAVAILABLE", selectedSymbol: null,
        universeStatus: "UNAVAILABLE", universeInstrumentCount: null,
        marketDataSource: "BYBIT_DEMO_PUBLIC", marketDataAvailable: false,
        accountInstrumentAuthority: "UNAVAILABLE", propRuleAuthority: "UNAVAILABLE",
        orderAuthority: false, reasonCodes: ["HYRO_SNAPSHOT_UNAVAILABLE"],
        compatibleMarketDataVenues: ["KUCOIN_FUTURES_PUBLIC"],
        capabilityStatus: { observation: "AVAILABLE", instrumentUniverse: "AVAILABLE",
            capitalAuthority: "AVAILABLE", propRule: "AVAILABLE", execution: "UNAVAILABLE" },
    },
};

test("the default view is compact: every detail section starts collapsed", async () => {
    const html = await render({ status: normalStatus, collapsible: true });
    for (const label of [
        "SELECTION REASON / 選定理由",
        "RANKING / 候補ランキング",
        "CAPITAL DETAILS / 資金詳細",
        "DIAGNOSTICS / 詳細診断",
    ]) {
        assert.ok(html.includes(label), `collapsed card must expose the ${label} toggle`);
    }
    // Detail content is not rendered until expanded.
    assert.ok(!html.includes("RANKING NEIGHBOURS / 近接銘柄"));
    assert.ok(!html.includes("SIMILAR MARKETS / 類似銘柄"));
    assert.ok(!html.includes("CONTRACT CONSTRAINTS / 契約制約"));
});

test("the Japanese explanation is the primary operator sentence", async () => {
    const html = await render({ status: normalStatus, collapsible: true });
    assert.ok(html.includes("市場ランキング1位の候補は GALAUSDT です。"));
    // The English sentence remains available as the secondary line.
    assert.ok(html.includes("GALAUSDT is the highest ranked candidate"));
});

test("ranking scores render at four decimals in the default view", async () => {
    const html = await render({ status: normalStatus, collapsible: true });
    assert.ok(html.includes("0.9184"));
    assert.ok(!html.includes("0.9184000000000000000000000001"));
});

test("a preview candidate is never labelled as a committed selection", async () => {
    const html = await render({ status: normalStatus, collapsible: true });
    assert.ok(html.includes("TOP CANDIDATE / 最有力候補"));
    assert.ok(html.includes("NO ACTIVE SYMBOL"));
    assert.ok(!html.includes("SELECTED SYMBOL / 選定銘柄"));
});

test("PROP uses the same card and keeps every section present", async () => {
    const html = await render({ status: propStatus, collapsible: true });
    assert.ok(html.includes("AUTO MARKET SELECTION / 自動市場選定"));
    assert.ok(html.includes("PROVIDER &amp; MARKET DETAILS / プロバイダー・市場詳細"));
    assert.ok(html.includes("DIAGNOSTICS / 詳細診断"));
    assert.ok(html.includes("HyroTrader"));
});

test("PROP never reports a fabricated zero capital or NORMAL balances", async () => {
    const html = await render({ status: propStatus, collapsible: true });
    assert.ok(html.includes("AVAILABLE CAPITAL / 利用可能資金"));
    assert.ok(!/AVAILABLE CAPITAL \/ 利用可能資金<\/span><strong[^>]*>0/.test(html));
    assert.ok(html.includes("UNAVAILABLE"));
});

test("a known PROP blocker is never rendered as 'NONE REPORTED'", async () => {
    const html = await render({ status: propStatus, collapsible: true });
    assert.ok(!html.includes("NONE REPORTED / 報告なし"));
    assert.ok(html.includes("HYRO_SNAPSHOT_UNAVAILABLE"));
});

test("the card exposes no control other than SKIP / RESELECT", async () => {
    const source = await readFile(new URL("./AutoMarketSelectionCard.jsx", import.meta.url), "utf8");
    assert.ok(source.includes('data-testid="auto-market-selection-reselect"'));
    assert.ok(!/fetch\(|axios|XMLHttpRequest/.test(source));
    assert.ok(!/localStorage|sessionStorage/.test(source));
    assert.ok(!/BOT_START|startBot|placeOrder|submitOrder/.test(source));
});

test("the card preserves order-authority false for both accounts", async () => {
    for (const status of [normalStatus, propStatus]) {
        const html = await render({ status, collapsible: true });
        assert.ok(html.includes("ORDER AUTHORITY / 注文権限"));
        assert.ok(html.includes("NO / なし"));
        assert.ok(!/ORDER AUTHORITY \/ 注文権限<\/span><strong[^>]*>YES/.test(html));
    }
});

test("R1-05/R1-06 a MANUAL account with no committed instrument states the real reason", async () => {
    // Production shape: nothing is blocking, yet no instrument is committed.
    // "NO BLOCKING REASON RECORDED" read like missing evidence; the true reason
    // is the selection mode, which requires an explicit operator commit.
    const html = await render({ status: { ...normalStatus, selectionExplanation: null, reasons: [] } });
    assert.ok(html.includes("AWAITING_OPERATOR_COMMIT_MANUAL_MODE"));
    assert.ok(html.includes("手動モードのため未確定"));
    assert.ok(!html.includes("NO BLOCKING REASON RECORDED"));
});

test("R1-11 the PROP blocker is bilingual and explained in Japanese", async () => {
    const html = await render({ status: propStatus });
    // The reason cell keeps the auditable code AND a Japanese label.
    assert.ok(html.includes("HYRO_SNAPSHOT_UNAVAILABLE · PROP保存スナップショットなし"));
    assert.ok(!html.includes("NONE REPORTED / 報告なし"));
    // A deterministic Japanese explanation is present for the unavailable state.
    assert.ok(html.includes('data-testid="ams-selection-summary-ja"'));
    assert.ok(html.includes("PROP SELECTION / PROP選定"));
    assert.ok(html.includes("HyroTrader接続で公式銘柄ユニバースを取得すると、選定対象が表示されます。"));
});

test("R1-09 an unknown reason code stays visible instead of being guessed", async () => {
    const html = await render({
        status: {
            ...normalStatus,
            selectionExplanation: null,
            providerSelection: { ...normalStatus.providerSelection, status: "UNAVAILABLE", reasonCodes: ["SOME_NEW_CODE_V9"] },
        },
    });
    assert.ok(html.includes("SOME_NEW_CODE_V9"));
});

test("R1-07/R1-10 the compact neighbour table precedes the full ranking", async () => {
    const html = await renderExpanded({
        status: {
            ...normalStatus,
            executionEligibility: {
                ...normalStatus.executionEligibility,
                candidates: [
                    { symbol: "GALAUSDT", rank: 1, marketEligible: true, executionEligible: true, rejectionReason: null },
                    { symbol: "MEWUSDT", rank: 2, marketEligible: true, executionEligible: true, rejectionReason: null },
                ],
            },
        },
    });
    const neighbours = html.indexOf('data-testid="ams-candidate-comparison"');
    const fullList = html.indexOf('data-testid="auto-market-selection-candidates"');
    assert.ok(neighbours > 0, "the nearby comparison table must render");
    assert.ok(fullList > 0, "the full ranking must stay available");
    assert.ok(neighbours < fullList, "nearby candidates must not sit behind the full ranked list");
});

test("R1-10 hundreds of candidates never render as hundreds of cards", async () => {
    const many = Array.from({ length: 40 }, (_, index) => ({
        symbol: `SYM${index}USDT`, rank: index + 1, marketEligible: true,
        executionEligible: true, liquidityStatus: "SUFFICIENT",
        minimumOrderNotional: "1", requiredMargin: "1", rejectionReason: null,
    }));
    const rejected = Array.from({ length: 12 }, (_, index) => ({
        symbol: `REJ${index}USDT`, rank: null, marketEligible: true,
        executionEligible: false, liquidityStatus: "INSUFFICIENT",
        rejectionReason: "LIQUIDITY_INSUFFICIENT",
    }));
    const html = await renderExpanded({
        status: {
            ...normalStatus,
            executionEligibility: { ...normalStatus.executionEligibility, candidates: [...many, ...rejected] },
        },
    });
    const previewList = html.slice(
        html.indexOf('data-testid="auto-market-selection-candidates"'),
        html.indexOf("</ul>", html.indexOf('data-testid="auto-market-selection-candidates"')),
    );
    const visibleCards = (previewList.match(/class="ams-candidate"/g) || []).length;
    assert.ok(visibleCards <= 8, `default view rendered ${visibleCards} candidate cards`);
    // The remainder is reachable through a native disclosure, not a custom control.
    assert.ok(html.includes('data-testid="ams-candidates-more"'));
    assert.ok(html.includes("SHOW ALL RANKED CANDIDATES / 全候補を表示"));
    // Rejected instruments are nested, with a count and a reason summary first.
    const rejectedBlock = html.slice(html.indexOf('data-testid="ams-rejected-instruments"'));
    assert.ok(rejectedBlock.includes("REJECTED INSTRUMENTS / 除外銘柄"));
    assert.ok(rejectedBlock.includes("12"));
    assert.ok(rejectedBlock.includes("LIQUIDITY_INSUFFICIENT"));
});

// R1-07/R1-10 second pass — the nearby comparison is visible without expanding
// anything, while the detailed ranking table stays collapsed.
test("R1-07 the compact nearby strip renders in the default view", async () => {
    const html = await render({ status: normalStatus, collapsible: true });
    assert.ok(html.includes("NEARBY CANDIDATES / 近接候補"));
    assert.ok(html.includes('data-testid="ams-nearby-table"'));
    assert.ok(html.includes('data-testid="ams-nearby-anchor"'));
    assert.ok(html.includes("GALAUSDT"));
    assert.ok(html.includes("MEWUSDT"));
    // Score difference keeps four decimals and never exposes raw precision.
    assert.ok(html.includes("-0.0084"));
    assert.ok(!html.includes("-0.0084000000000000001"));
    // The reference is named as a preview candidate, never as a committed instrument.
    assert.ok(html.includes("PREVIEW CANDIDATE — NOT COMMITTED"));
    assert.ok(!/ams-nearby-row--reference[^]*?SELECTED \/ 選定/.test(html));
});

test("R1-10 the compact strip precedes the collapsible ranking section", async () => {
    const html = await render({ status: normalStatus, collapsible: true });
    const strip = html.indexOf('data-testid="ams-nearby-compact"');
    const rankingToggle = html.indexOf('data-testid="auto-market-selection-ranking-toggle"');
    assert.ok(strip > 0, "the compact strip must render by default");
    assert.ok(rankingToggle > strip, "the compact strip must precede the ranking toggle");
    // The detailed neighbours table is still collapsed, so nothing is duplicated.
    assert.ok(!html.includes("RANKING NEIGHBOURS / 近接銘柄"));
});

test("R1-11 an unavailable account explains the absent nearby comparison", async () => {
    const html = await render({ status: propStatus, collapsible: true });
    assert.ok(html.includes('data-testid="ams-nearby-compact"'));
    assert.ok(html.includes('data-testid="ams-nearby-empty"'));
    assert.ok(html.includes("NO NEARBY CANDIDATE / 近接候補なし"));
    assert.ok(html.includes("HYRO_SNAPSHOT_UNAVAILABLE"));
    // The specific blocker must win over the generic "no comparison" text; the
    // previous disjunction could never fail because its right side was already
    // asserted above.
    assert.ok(!html.includes("NEARBY COMPARISON UNAVAILABLE / 近接比較は利用不可"));
});
