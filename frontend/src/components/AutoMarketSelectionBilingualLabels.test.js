import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

const directory = dirname(fileURLToPath(import.meta.url));
const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;

const loadCard = async ({ stubReact = false } = {}) => {
    const sourceUrl = new URL("./AutoMarketSelectionCard.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".ams-card-g6-"));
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
    return { module: await import(`${pathToFileURL(output).href}?test=ams-g6-${stubReact}`), temporary };
};

const status = {
    selectionMode: "AUTO",
    activeSymbol: "XRPUSDTM",
    requestedSymbol: "MEWUSDT",
    topCandidate: { symbol: "DYMUSDT", score: "0.91", spreadScore: "0.8", liquidityScore: "0.7", activityScore: "0.6" },
    autoRuntime: {
        mode: "LIVE_READ_ONLY", runtimeState: "OBSERVING", status: "IDLE",
        cycleId: "ams-cycle-0123456789abcdef0123456789abcdef",
        lastCycleStatus: "COMPLETED_BLOCKED", lastCycleId: "ams-cycle-9",
        evaluatedAt: "2026-09-26 22:44:44",
        reasonCodes: ["MM_STALE", "ELIGIBILITY_STALE", "CAPITAL_INELIGIBLE"],
    },
    scanner: { status: "READY", universeCount: 120, evaluatedCount: 120, eligibleCount: 7, rejectedCount: 113, evaluatedAt: "2026-09-26 22:44:41" },
    ranking: { status: "RANKED_CANDIDATES_AVAILABLE", rankedCount: 7 },
    switch: { state: "IDLE", previousSymbol: "XRPUSDTM", proposedSymbol: "DYMUSDT", committedSymbol: "DYMUSDT", transactionId: "txn-0123456789abcdef", reasonCodes: [] },
    reasons: [],
    capitalEligibility: {
        status: "ELIGIBLE", availableCapital: "7.9184", riskBudget: "0.0396",
        remainingExposure: "0.0000", remainingPositionCapacity: "1",
        mmRegime: "CAPITAL_PROTECTION_STANDARD",
    },
    executionEligibility: {
        availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
        marketTopSymbol: "DYMUSDT", selectedSymbol: "DYMUSDT", fallbackApplied: false,
        equity: "7.9184", availableCapital: "7.9184", riskBudget: "0.0396",
        selectedCandidate: { symbol: "DYMUSDT", minimumOrderNotional: "0.6", requiredMargin: "0.6", liquidityStatus: "SUFFICIENT" },
        candidates: [], orderAuthority: false,
    },
    freshness: { universe: "FRESH", scanner: "FRESH", ranking: "FRESH", mm: "FRESH" },
};

const renderCollapsed = async () => {
    const { module, temporary } = await loadCard();
    try {
        return renderToStaticMarkup(createElement(module.default, { status, collapsible: true }));
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const renderExpanded = async () => {
    globalThis.__AMS_HOOK_STORE__ = [];
    globalThis.__AMS_HOOK_INDEX__ = 0;
    const { module, temporary } = await loadCard({ stubReact: true });
    try {
        globalThis.__AMS_HOOK_INDEX__ = 0;
        let tree = module.default({ status, collapsible: true });
        // Expand every accordion through its own hook.  The number of
        // detail panels is not fixed (Work FF-03 adds panels), so all boolean
        // hooks are opened instead of relying on a fixed index list.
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

test("G6 selection control and primary labels are bilingual", async () => {
    const html = await renderCollapsed();
    for (const label of [
        "AUTO MARKET SELECTION / 自動市場選定",
        "SELECTION CONTROL / 選定コントロール",
        "MARKET MODE / 市場モード",
        "CAPITAL SAFETY / 資金安全", "ALWAYS ON / 常時有効", "NOT OPERATOR-DISABLEABLE / 運用者による無効化不可",
        "EXECUTION ELIGIBILITY / 実行適格性", "READ-ONLY — ELIGIBILITY ONLY / 読み取り専用 — 適格評価のみ",
        "ORDER AUTHORITY / 注文権限", "NO / なし",
        "ACTIVE SYMBOL / 現在銘柄", "TOP CANDIDATE / 最有力候補 · PREVIEW",
        "AVAILABLE CAPITAL / 利用可能資金", "RISK BUDGET / リスク予算",
        "CURRENT REASON / 現在の理由",
        "SKIP / RESELECT", "スキップ / 再選定",
        "CAPITAL DETAILS / 資金詳細", "RANKING / 候補ランキング", "DIAGNOSTICS / 詳細診断",
    ]) assert.ok(html.includes(label), `missing ${label}`);
});

test("G6 collapsed accordions hide the diagnostic labels", async () => {
    const html = await renderCollapsed();
    for (const hidden of ["CONTRACT CONSTRAINTS / 契約制約", "FRESHNESS / 鮮度", "SYMBOL SWITCH / 銘柄切替"]) {
        assert.ok(!html.includes(hidden), `collapsed card must hide ${hidden}`);
    }
});

test("G6 expanded accordion groups are bilingual", async () => {
    const html = await renderExpanded();
    for (const label of [
        "CAPITAL EVIDENCE / 資金証跡", "CONTRACT CONSTRAINTS / 契約制約",
        "ESTIMATED RISK &amp; FEES / 想定リスク・手数料",
        "MIN VALID QUANTITY / 最小有効数量", "MINIMUM NOTIONAL / 最小取引額",
        "REQUIRED MARGIN / 必要証拠金", "AVAILABLE MARGIN / 利用可能証拠金",
        "LIQUIDITY STATUS / 流動性状態", "GLOBAL MM STATUS / グローバルMM状態",
        "SELECTION RESULT / 選定結果", "MARKET TOP / 市場最上位",
        "SELECTED CANDIDATE / 選定候補", "ACTIVE INSTRUMENT / 確定銘柄", "FALLBACK APPLIED / 次候補採用",
        "RANKED CANDIDATES / 候補ランキング",
        "SELECTION MODE / 選定モード", "NEXT REQUESTED SYMBOL / 次回要求銘柄",
        "AUTO RUNTIME MODE / 自動実行モード", "RUNTIME STATE / 実行状態",
        "CYCLE STATUS / サイクル状態", "CYCLE ID / サイクルID",
        "LAST CYCLE STATUS / 前回サイクル状態", "LAST CYCLE ID / 前回サイクルID",
        "SCANNER / スキャナー", "UNIVERSE / 対象市場数", "EVALUATED / 評価済み",
        "ELIGIBLE / 適格", "REJECTED / 除外",
        "TOP SCORE / 最高スコア",
        "FRESHNESS / 鮮度", "MISSING EVIDENCE / 欠落証跡",
        "SYMBOL SWITCH / 銘柄切替", "STATE / 状態", "PREVIOUS / 前回", "PROPOSED / 候補",
        "COMMITTED / 確定", "TRANSACTION / トランザクション", "NEW ENTRIES PAUSED / 新規エントリー停止",
        "TECHNICAL REASONS / 技術的理由", "CURRENT REASONS / 現在の理由",
        "LAST CYCLE REASONS / 前回サイクルの理由", "ORDER AUTHORITY / 注文権限",
        "UNIVERSE / 対象市場", "SCANNER / スキャナー",
    ]) assert.ok(html.includes(label), `missing ${label}`);
});

test("G6 preserves dynamic values and machine identifiers exactly", async () => {
    const html = await renderExpanded();
    for (const value of [
        "XRPUSDTM", "MEWUSDT", "DYMUSDT", "LIVE_READ_ONLY", "CAPITAL_PROTECTION_STANDARD",
        "MM_STALE · ELIGIBILITY_STALE · CAPITAL_INELIGIBLE", "ams-cycle-0123456789abcdef0123456789abcdef",
        "txn-0123456789abcdef", "ELIGIBLE", "RANKED_CANDIDATES_AVAILABLE",
    ]) assert.ok(html.includes(value), `missing preserved value ${value}`);
});

test("G6 labels wrap instead of truncating critical values", async () => {
    const css = await readFile(new URL("../styles/dashboard.css", import.meta.url), "utf8");
    const wrapBlock = css.match(/\.ams-field--wrap \.ams-field-value\s*\{[^}]*\}/);
    assert.ok(wrapBlock, "critical wrap rule must exist");
    assert.match(wrapBlock[0], /white-space:\s*normal/);
    assert.doesNotMatch(wrapBlock[0], /text-overflow:\s*ellipsis/);
    assert.match(css, /\.ams-field-label\s*\{[^}]*white-space:\s*normal/);
});
