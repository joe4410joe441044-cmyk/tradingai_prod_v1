import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

/**
 * Work FF-03 — Market Selection card UI acceptance.
 *
 * The card is rendered from the real model + component sources.  Nothing here
 * mutates an account, a mode, the BOT state or an order: the card is a
 * read-only projection.
 */

const directory = dirname(fileURLToPath(import.meta.url));
const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;

const loadCard = async ({ stubReact = false } = {}) => {
    const sourceUrl = new URL("./AutoMarketSelectionCard.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".ams-card-ff03-"));
    const output = join(temporary, "AutoMarketSelectionCard.mjs");
    const modelUrl = pathToFileURL(join(directory,
        "../features/auto-market-selection/autoMarketSelectionModel.js")).href;
    let code = transformed.code
        .replace('from "../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelUrl}";`);
    if (stubReact) {
        const reactStub = moduleUrl(`
export function useState(initial){
    const store = globalThis.__AMS_HOOK_STORE__;
    const index = globalThis.__AMS_HOOK_INDEX__;
    if (store[index] === undefined) store[index] = initial;
    globalThis.__AMS_HOOK_INDEX__ = index + 1;
    return [store[index], (value) => { store[index] = typeof value === "function" ? value(store[index]) : value; }];
}`);
        code = code.replace('from "react";', `from "${reactStub}";`);
    }
    await writeFile(output, code);
    return { module: await import(`${pathToFileURL(output).href}?test=ams-ff03-${stubReact}`), temporary };
};

const baseStatus = {
    selectionMode: "MANUAL",
    activeSymbol: null,
    requestedSymbol: null,
    topCandidate: { symbol: "BLURUSDT", score: "0.81" },
    autoRuntime: { mode: "MANUAL", runtimeState: "OBSERVING", status: "IDLE", reasonCodes: [] },
    scanner: { status: "READY", universeCount: 512, evaluatedCount: 8, eligibleCount: 8, rejectedCount: 0 },
    ranking: { status: "RANKED_CANDIDATES_AVAILABLE", rankedCount: 8 },
    switch: { state: "IDLE", reasonCodes: [] },
    reasons: [],
    capitalEligibility: { status: "ELIGIBLE", availableCapital: "1000", riskBudget: "5" },
    executionEligibility: {
        availability: "AVAILABLE", status: "SELECTED", marketStatus: "ELIGIBLE",
        marketTopSymbol: "BTCUSDT", selectedSymbol: "BLURUSDT", fallbackApplied: true,
        selectedCandidate: { symbol: "BLURUSDT" }, candidates: [], orderAuthority: false,
        reasonCodes: ["MIN_NOTIONAL_UNMET"],
    },
    freshness: { universe: "FRESH", scanner: "FRESH", ranking: "FRESH", mm: "FRESH" },
};

const explanation = {
    subject: "TOP_CANDIDATE_PREVIEW",
    subjectSymbol: "BLURUSDT",
    summary: "BLURUSDT is the highest execution-eligible candidate at rank 2 (score 0.79); fallback applied because a higher-ranked market was not execution eligible (BTCUSDT: MIN_NOTIONAL_UNMET) (preview only — not the active instrument)",
    components: [
        { key: "ranking_score", label: { en: "RANKING SCORE", ja: "ランキングスコア" }, value: "0.79", available: true, stage: "MARKET_RANKING", provenance: "CANDIDATE_RANKING_ENGINE", reasonCodes: [] },
        { key: "spreadScore", label: { en: "SPREAD SCORE", ja: "スプレッドスコア" }, value: null, available: false, stage: "MARKET_RANKING", provenance: "CANDIDATE_RANKING_ENGINE", reasonCodes: [] },
    ],
    stages: [
        { stage: "MARKET_RANKING", outcome: "PASS", detail: "8 ranked", reasonCodes: [] },
        { stage: "EXECUTION_ELIGIBILITY", outcome: "PASS", detail: "SELECTED", reasonCodes: [] },
        { stage: "MICROSTRUCTURE_EDGE", outcome: "NOT_EVALUATED", detail: "DOWNSTREAM_OF_SELECTION", reasonCodes: [] },
    ],
    structured: {
        status: "SELECTED",
        selectedSymbol: "BLURUSDT",
        eligibilityChecks: [{ check: "MARKET_DATA_SOURCE", outcome: "AVAILABLE", detail: "KUCOIN_FUTURES_PUBLIC" }],
        rejectionReasons: ["MIN_NOTIONAL_UNMET"],
    },
    diagnostics: {
        provider: "KUCOIN_FUTURES", accountId: null, universeRevision: null,
        marketDataVenue: "KUCOIN_FUTURES_PUBLIC", marketDataStatus: "AVAILABLE",
        selectionMode: "MANUAL", microstructureEdge: "DOWNSTREAM_OF_SELECTION",
        rankingProvenance: { cycleId: "rank-1" }, scannerProvenance: { cycleId: "scan-1" },
    },
    reasonCodes: [],
    evaluationId: "evt-ff03",
    evaluatedAt: "2026-12-12T08:15:00Z",
    deterministic: true,
    llmRequired: false,
    orderAuthority: false,
};

const comparison = {
    anchorSymbol: "BLURUSDT",
    anchorRole: "FALLBACK_SELECTED",
    rows: [
        { rank: 1, symbol: "BTCUSDT", score: "0.81", scoreDifference: "0.02", marketEligible: true, executionEligible: false, selectionStatus: "EXECUTION_INELIGIBLE", reasonCodes: ["MIN_NOTIONAL_UNMET"], isSelected: false, isMarketTop: true, isFallback: false },
        { rank: 2, symbol: "BLURUSDT", score: "0.79", scoreDifference: "0.00", marketEligible: true, executionEligible: true, selectionStatus: "FALLBACK_SELECTED", reasonCodes: [], isSelected: true, isMarketTop: false, isFallback: true },
    ],
    fallbackCandidates: [
        { rank: 3, symbol: "ETHUSDT", score: "0.75", scoreDifference: "-0.04", marketEligible: true, executionEligible: true, selectionStatus: "EXECUTION_ELIGIBLE", reasonCodes: [], isSelected: false, isMarketTop: false, isFallback: false },
    ],
    similarMarkets: {
        status: "UNAVAILABLE", method: "RANKING_FEATURE_VECTOR_V1",
        observations: 3, minimumObservations: 5, windowSeconds: null,
        evidenceScope: "SINGLE_CYCLE", reasonCodes: ["SIMILARITY_EVIDENCE_INSUFFICIENT"],
        correlationAvailable: false, items: [],
    },
    totalCandidates: 8,
    returned: 2,
    truncated: true,
    limit: 5,
    reasonCodes: [],
    readOnly: true,
    mutatesSelection: false,
    orderAuthority: false,
};

const history = {
    events: [
        {
            eventId: "evt-1", kind: "PREVIEW", evaluatedAt: "2026-12-12T08:15:00Z",
            recordedAt: "2026-12-12T08:15:01Z", selectedSymbol: "BLURUSDT",
            previousSymbol: null, changeReason: null, fallbackReason: "FALLBACK_APPLIED",
            noSelectionReason: null, selectionMode: "MANUAL", reasonCodes: [],
        },
        {
            eventId: "evt-0", kind: "SELECTION_CHANGE", evaluatedAt: "2026-12-12T08:00:00Z",
            recordedAt: "2026-12-12T08:00:01Z", selectedSymbol: "ETHUSDT",
            previousSymbol: "BTCUSDT", changeReason: "BTCUSDT->ETHUSDT", fallbackReason: null,
            noSelectionReason: null, selectionMode: "AUTO",
            reasonCodes: ["LIQUIDITY_INSUFFICIENT"],
        },
    ],
};

const universe = {
    provider: "KUCOIN_FUTURES",
    scope: "RESTRICTED",
    instrumentCount: 512,
    evaluatedInstrumentCount: 8,
    marketEligibleCount: 8,
    eligibleCandidateCount: null,
    marketDataVenue: "KUCOIN_FUTURES_PUBLIC",
    marketDataStatus: "AVAILABLE",
    evaluatedAt: "2026-12-12T08:15:00Z",
    assetClasses: ["CRYPTOCURRENCY_FUTURES"],
};

const ff03Status = {
    ...baseStatus,
    selectionExplanation: explanation,
    candidateComparison: comparison,
    selectionHistory: history,
    providerUniverse: universe,
    providerResolution: { status: "RESOLVED", reasonCodes: [] },
    selectionExplanationSource: "DERIVED_FROM_SELECTION_EVIDENCE",
    providerSelection: {
        status: "SELECTED", selectedSymbol: "BLURUSDT", provider: "KUCOIN_FUTURES",
        stage: "NORMAL", reasonCodes: [], orderAuthority: false,
    },
};

const render = async (status, { expand = false } = {}) => {
    if (!expand) {
        const { module, temporary } = await loadCard();
        try {
            return renderToStaticMarkup(createElement(module.default, { status, collapsible: true }));
        } finally {
            await rm(temporary, { recursive: true, force: true });
        }
    }
    globalThis.__AMS_HOOK_STORE__ = [];
    globalThis.__AMS_HOOK_INDEX__ = 0;
    const { module, temporary } = await loadCard({ stubReact: true });
    try {
        globalThis.__AMS_HOOK_INDEX__ = 0;
        let tree = module.default({ status, collapsible: true });
        for (let index = 0; index < 8; index += 1) globalThis.__AMS_HOOK_STORE__[index] = true;
        globalThis.__AMS_HOOK_INDEX__ = 0;
        tree = module.default({ status, collapsible: true });
        return renderToStaticMarkup(createElement(({ children }) => children, null, tree.props.children));
    } finally {
        delete globalThis.__AMS_HOOK_STORE__;
        delete globalThis.__AMS_HOOK_INDEX__;
        await rm(temporary, { recursive: true, force: true });
    }
};

test("FF03 default card stays compact and collapsed", async () => {
    const html = await render(ff03Status);
    // Level 1 summary is visible by default.
    assert.ok(html.includes("TOP CANDIDATE PREVIEW / 最有力候補（プレビュー）"));
    assert.ok(html.includes("BLURUSDT"));
    assert.ok(html.includes("SELECTION REASON / 選定理由"));
    assert.ok(html.includes("SELECTION HISTORY / 選定履歴"));
    // Level 2/3 detail is not rendered while collapsed.
    assert.ok(!html.includes("EVALUATION ID / 評価ID"));
    assert.ok(!html.includes("RANKING NEIGHBOURS / 近接銘柄"));
    assert.ok(!html.includes("SIMILAR MARKETS / 類似銘柄"));
    assert.ok(!html.includes("PREVIEW EVALUATIONS ARE NOT SELECTION CHANGES / プレビュー評価は選定変更ではありません"));
});

test("FF03 subject is explicit and never conflated with the active instrument", async () => {
    const html = await render(ff03Status);
    assert.ok(html.includes("TOP CANDIDATE PREVIEW / 最有力候補（プレビュー）"));
    assert.ok(html.includes("NO ACTIVE SYMBOL"));
    assert.ok(html.includes("preview only — not the active instrument"));
});

test("FF03 expanded reason panel shows evidence components and stages", async () => {
    const html = await render(ff03Status, { expand: true });
    const components = html.slice(html.indexOf('data-testid="ams-selection-components"'), html.indexOf('data-testid="ams-selection-stages"'));
    assert.ok(components.includes("RANKING SCORE / ランキングスコア"));
    assert.ok(components.includes("SPREAD SCORE / スプレッドスコア"));
    assert.ok(components.includes("0.79"));
    // A component without evidence is UNAVAILABLE, never 0.
    assert.ok(components.includes("UNAVAILABLE"));
    assert.ok(!/ams-component-value[^>]*>\s*0\s*</.test(components));
    assert.ok(html.includes("MARKET_RANKING"));
    assert.ok(html.includes("MICROSTRUCTURE_EDGE"));
    assert.ok(html.includes("DOWNSTREAM_OF_SELECTION"));
    assert.ok(html.includes("MARKET_DATA_SOURCE"));
});

test("FF03 expanded ranking panel shows neighbours, similarity and fallback", async () => {
    const html = await render(ff03Status, { expand: true });
    assert.ok(html.includes("RANKING NEIGHBOURS / 近接銘柄"));
    assert.ok(html.includes("ams-candidate-comparison"));
    assert.ok(html.includes("NOT EXECUTABLE / 実行不可"));
    assert.ok(html.includes("FALLBACK SELECTED / 次候補採用"));
    assert.ok(html.includes("MIN_NOTIONAL_UNMET"));
    assert.ok(html.includes("0.02"));
    assert.ok(html.includes("SIMILARITY_EVIDENCE_INSUFFICIENT"));
    assert.ok(html.includes("FALLBACK CANDIDATES / 次候補"));
    assert.ok(html.includes("ETHUSDT"));
});

test("FF03 history panel separates preview from selection change", async () => {
    const html = await render(ff03Status, { expand: true });
    assert.ok(html.includes("PREVIEW / プレビュー"));
    assert.ok(html.includes("SELECTION CHANGE / 選定変更"));
    assert.ok(html.includes("BTCUSDT-&gt;ETHUSDT"));
});

test("FF03 provider universe shows real counts and UNAVAILABLE for unknown", async () => {
    const html = await render(ff03Status, { expand: true });
    assert.ok(html.includes("PROVIDER UNIVERSE / 取扱銘柄"));
    assert.ok(html.includes("512"));
    assert.ok(html.includes("EXECUTION ELIGIBLE / 実行適格"));
    assert.ok(html.includes("UNAVAILABLE"));
    assert.ok(html.includes("RESTRICTED"));
});

test("FF03 card renders safely without any FF03 evidence", async () => {
    const html = await render(baseStatus);
    // R1-11: the reason section stays, collapsed and without fabricated detail.
    assert.ok(html.includes("SELECTION REASON / 選定理由"));
    assert.ok(!html.includes("EVALUATION ID / 評価ID"));
    assert.ok(!html.includes("SELECTION HISTORY / 選定履歴"));
    assert.ok(html.includes("SKIP / RESELECT"));
});

test("FF03 long reason codes wrap instead of breaking the layout", async () => {
    const css = await readFile(new URL("../styles/dashboard.css", import.meta.url), "utf8");
    for (const selector of [
        ".ams-selection-summary-text", ".ams-comparison-reason",
        ".ams-history-reasons", ".ams-component-meta",
    ]) {
        const block = css.match(new RegExp(`${selector.replace(".", "\\.")}\\s*\\{[^}]*\\}`));
        assert.ok(block, `${selector} rule must exist`);
        assert.match(block[0], /overflow-wrap:\s*anywhere/, `${selector} must wrap long codes`);
    }
});

test("FF03 card exposes no mutating control other than SKIP / RESELECT", async () => {
    const source = await readFile(new URL("./AutoMarketSelectionCard.jsx", import.meta.url), "utf8");
    // One operator control (SKIP / RESELECT) plus one accordion toggle.  No
    // control can change the instrument, account, mode, BOT state or an order.
    const buttons = source.match(/<button/g) || [];
    assert.equal(buttons.length, 2);
    assert.ok(source.includes('data-testid="auto-market-selection-reselect"'));
    assert.ok(!/fetch\(|axios|XMLHttpRequest/.test(source));
    assert.ok(!/onClick=\{[^}]*setActiveSymbol|onClick=\{[^}]*startBot/.test(source));
    assert.ok(!/localStorage|sessionStorage/.test(source));
});

test("FF03 a rejected candidate's code is never shown as the selected instrument's reason", async () => {
    // Live production shape: GALAUSDT is execution eligible, while the
    // aggregated execution reasons still carry a different candidate's
    // liquidity rejection.  The primary card must not conflate the two.
    const live = {
        ...ff03Status,
        executionEligibility: {
            ...ff03Status.executionEligibility,
            selectedSymbol: "GALAUSDT",
            status: "EXECUTABLE_CANDIDATE_AVAILABLE",
            marketTopSymbol: "GALAUSDT",
            reasonCodes: ["LIQUIDITY_INSUFFICIENT", "MARKET_METADATA_INCOMPLETE"],
            selectedCandidate: { symbol: "GALAUSDT", liquidityStatus: "SUFFICIENT" },
        },
        switch: { state: "IDLE", reasonCodes: [] },
        providerSelection: { status: "UNAVAILABLE", reasonCodes: ["ACCOUNT_IDENTITY_UNAVAILABLE"] },
        topCandidate: { symbol: "GALAUSDT", score: "0.9" },
    };
    const html = await render(live);
    const reasonCard = html.slice(
        html.indexOf('data-testid="auto-market-selection-current-reason"'),
        html.indexOf('data-testid="auto-market-selection-current-reason"') + 600,
    );
    assert.ok(reasonCard.includes("ACCOUNT_IDENTITY_UNAVAILABLE"));
    assert.ok(!reasonCard.includes("LIQUIDITY_INSUFFICIENT"), "rejected candidate code leaked into the current reason");
    assert.ok(reasonCard.includes("SUBJECT / 対象"));
    assert.ok(reasonCard.includes("GALAUSDT"));
    assert.ok(reasonCard.includes("ACCOUNT / PROVIDER / 口座・プロバイダー"));
    // The rejected candidate reasons remain available, explicitly scoped.
    const expanded = await render(live, { expand: true });
    assert.ok(expanded.includes("REJECTED CANDIDATE REASONS / 除外候補の理由"));
    assert.ok(expanded.includes("LIQUIDITY_INSUFFICIENT"));
});

test("FF03 with no executable selection the blocking reason stays primary", async () => {
    const live = {
        ...ff03Status,
        executionEligibility: {
            ...ff03Status.executionEligibility,
            selectedSymbol: null,
            status: "NO_EXECUTABLE_SYMBOL",
            reasonCodes: ["LIQUIDITY_INSUFFICIENT"],
            selectedCandidate: {},
        },
        switch: { state: "IDLE", reasonCodes: [] },
        providerSelection: null,
    };
    const html = await render(live);
    const reasonCard = html.slice(
        html.indexOf('data-testid="auto-market-selection-current-reason"'),
        html.indexOf('data-testid="auto-market-selection-current-reason"') + 600,
    );
    assert.ok(reasonCard.includes("LIQUIDITY_INSUFFICIENT"));
    assert.ok(reasonCard.includes("NO ACTIVE SELECTION / 有効な選定なし"));
});

test("FF03-R1 a complete similarity result with zero matches names the threshold", async () => {
    // Production shape: observations are plentiful, but nothing is within the
    // distance threshold. An empty list labelled AVAILABLE plus an unrelated
    // correlation code told the operator nothing.
    const html = await render({
        ...ff03Status,
        candidateComparison: {
            ...ff03Status.candidateComparison,
            similarMarkets: {
                status: "AVAILABLE", method: "RANKING_FEATURE_VECTOR_V1",
                observations: 346, minimumObservations: 5, matchedCount: 0,
                maximumDistance: "0.25", items: [], correlationAvailable: false,
                evidenceScope: "SINGLE_CYCLE",
                reasonCodes: ["RETURN_CORRELATION_UNAVAILABLE", "NO_SIMILAR_MARKET_WITHIN_THRESHOLD"],
            },
        },
    }, { expand: true });
    assert.ok(html.includes('data-testid="ams-similar-none-in-threshold"'));
    assert.ok(html.includes("距離しきい値内に類似銘柄なし"));
    assert.ok(html.includes("評価 346"));
    assert.ok(html.includes("0.2500"));
    assert.ok(html.includes("MAX DISTANCE / 最大距離"));
});

test("FF03-R1 the ranking header separates the preview candidate from the committed instrument", async () => {
    // Backend shape that actually occurs: the engine selected a candidate and
    // providerSelection repeats it, but no instrument is committed (active null).
    const html = await render({
        ...ff03Status,
        activeSymbol: null,
        providerSelection: { ...ff03Status.providerSelection, selectedSymbol: "GALAUSDT" },
        executionEligibility: {
            ...ff03Status.executionEligibility,
            selectedSymbol: "GALAUSDT",
            marketTopSymbol: "GALAUSDT",
        },
    }, { expand: true });
    assert.ok(html.includes("SELECTED CANDIDATE / 選定候補"));
    assert.ok(html.includes("GALAUSDT · PREVIEW — NOT COMMITTED / プレビュー・未確定"));
    assert.ok(html.includes("ACTIVE INSTRUMENT / 確定銘柄"));
    // The active instrument is empty even though both selections name GALAUSDT.
    assert.ok(html.includes("NO ACTIVE SYMBOL / 確定銘柄なし"));
    assert.ok(!html.includes("EXECUTION SELECTED / 実行選定銘柄"));
});

test("FF03-R1 only the active symbol is a committed instrument", async () => {
    const html = await render({
        ...ff03Status,
        activeSymbol: "BTCUSDT",
        providerSelection: { ...ff03Status.providerSelection, selectedSymbol: "BTCUSDT" },
        executionEligibility: {
            ...ff03Status.executionEligibility,
            selectedSymbol: "GALAUSDT",
            marketTopSymbol: "GALAUSDT",
        },
    }, { expand: true });
    assert.ok(html.includes("ACTIVE INSTRUMENT / 確定銘柄"));
    assert.ok(html.includes("BTCUSDT"));
    assert.ok(html.includes("GALAUSDT"));
    // R1-05: the engine candidate is a *different* instrument from the committed
    // active symbol, so it must be marked as an uncommitted preview.  Suppressing
    // the marker merely because some active symbol exists would present the
    // candidate as committed.
    assert.ok(html.includes("GALAUSDT · PREVIEW — NOT COMMITTED / プレビュー・未確定"));
    assert.ok(!html.includes("BTCUSDT · PREVIEW — NOT COMMITTED"));
});
