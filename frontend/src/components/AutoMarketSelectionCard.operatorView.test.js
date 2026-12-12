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

const transformCard = async ({ stubReact = false } = {}) => {
    const sourceUrl = new URL("./AutoMarketSelectionCard.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".ams-card-g5-"));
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
    return { module: await import(`${pathToFileURL(output).href}?test=ams-g5-${stubReact}`), temporary };
};

const walk = (node, visit) => {
    if (node === null || node === undefined || typeof node === "boolean") return;
    if (Array.isArray(node)) { node.forEach((child) => walk(child, visit)); return; }
    if (typeof node !== "object") return;
    if (typeof node.type === "function") {
        // Expand local presentational components (Accordion / Field / PrimaryCard)
        // so their rendered host elements are visible to the walker.
        walk(node.type(node.props), visit);
        return;
    }
    visit(node);
    if (node.props) walk(node.props.children, visit);
};

const findByTestId = (tree, testId) => {
    let found = null;
    walk(tree, (node) => {
        if (!found && node.props && node.props["data-testid"] === testId) found = node;
    });
    return found;
};

const criticalStatus = {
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
        marketEligibleCount: 7, marketRejectedCount: 113,
        executionEligibleCount: 1, executionRejectedCount: 6,
        capitalEligibleCount: 1, capitalRejectedCount: 6,
        equity: "7.9184", availableCapital: "7.9184", riskPercent: "0.5",
        riskBudget: "0.0396", effectiveLeverage: "1",
        selectedCandidate: {
            symbol: "DYMUSDT", minimumQuantity: "1", minimumOrderNotional: "0.6",
            estimatedLoss: "0.006", requiredMargin: "0.6", availableMargin: "7.9184",
            marginSufficient: true, riskBudgetSufficient: true, liquidityStatus: "SUFFICIENT",
            rejectionReason: null,
        },
        candidates: [
            { symbol: "DYMUSDT", rank: 1, marketEligible: true, executionEligible: true,
                eligibility: "ELIGIBLE", minimumQuantity: "1", minimumOrderNotional: "0.6",
                estimatedLoss: "0.006", requiredMargin: "0.6", marginSufficient: true,
                riskBudgetSufficient: true, liquidityStatus: "SUFFICIENT", rejectionReason: null },
            { symbol: "ETHUSDT", rank: 2, marketEligible: true, executionEligible: false,
                minimumOrderNotional: "60", requiredMargin: "60", liquidityStatus: "SUFFICIENT",
                rejectionReason: "MINIMUM_NOTIONAL_EXCEEDS_CAPITAL" },
        ],
        reasonCodes: [], orderAuthority: false,
    },
    freshness: { universe: "FRESH", scanner: "FRESH", ranking: "FRESH", mm: "FRESH" },
};

const renderStatic = async (props) => {
    const { module, temporary } = await transformCard();
    try {
        return renderToStaticMarkup(createElement(module.default, props));
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const renderStateful = async (statusOverride = criticalStatus) => {
    globalThis.__AMS_HOOK_STORE__ = [];
    globalThis.__AMS_HOOK_INDEX__ = 0;
    const { module, temporary } = await transformCard({ stubReact: true });
    return {
        module,
        render: () => {
            globalThis.__AMS_HOOK_INDEX__ = 0;
            return module.default({ status: statusOverride, collapsible: true });
        },
        cleanup: async () => {
            delete globalThis.__AMS_HOOK_STORE__;
            delete globalThis.__AMS_HOOK_INDEX__;
            await rm(temporary, { recursive: true, force: true });
        },
    };
};

test("selection control exposes mode, always-on capital safety, and evaluation status", async () => {
    const html = await renderStatic({ status: criticalStatus, collapsible: true });
    for (const expected of [
        "SELECTION CONTROL / 選定コントロール",
        "MARKET MODE / 市場モード", "AUTO",
        "CAPITAL SAFETY / 資金安全", "ALWAYS ON / 常時有効", "NOT OPERATOR-DISABLEABLE",
        "EXECUTION ELIGIBILITY / 実行適格性", "ELIGIBLE",
    ]) {
        assert.ok(html.includes(expected), `selection control must include ${expected}`);
    }
});

test("ESSENTIAL VIEW exposes only primary operator-critical values", async () => {
    const html = await renderStatic({ status: criticalStatus, collapsible: true });
    for (const expected of [
        "ACTIVE SYMBOL / 現在銘柄", "XRPUSDTM",
        "TOP CANDIDATE / 最有力候補 · PREVIEW", "DYMUSDT",
        "EXECUTION ELIGIBILITY / 実行適格性", "ELIGIBLE",
        "AVAILABLE CAPITAL / 利用可能資金", "7.9184",
        "RISK BUDGET / リスク予算", "0.0396",
        "CURRENT REASON / 現在の理由",
        "SKIP / RESELECT", "スキップ / 再選定",
    ]) {
        assert.ok(html.includes(expected), `essential view must include ${expected}`);
    }
});

test("accordions are collapsed by default and hide diagnostic bulk", async () => {
    const html = await renderStatic({ status: criticalStatus, collapsible: true });
    // R1-11: the SELECTION REASON section is always present (collapsed) so a PROP
    // or unavailable account keeps the section instead of losing it silently.
    assert.equal((html.match(/aria-expanded="false"/g) || []).length, 4);
    assert.doesNotMatch(html, /data-testid="auto-market-selection-reason-toggle-panel"/);
    assert.doesNotMatch(html, /data-testid="auto-market-selection-capital-toggle-panel"/);
    assert.doesNotMatch(html, /data-testid="auto-market-selection-ranking-toggle-panel"/);
    assert.doesNotMatch(html, /data-testid="auto-market-selection-diagnostics-toggle-panel"/);
    for (const hidden of [
        "SELECTION MODE", "NEXT REQUESTED SYMBOL", "AUTO RUNTIME MODE",
        "CYCLE STATUS", "CYCLE ID", "REJECTED", "TOP SCORE",
        "REMAINING EXPOSURE", "SYMBOL SWITCH", "LAST CYCLE REASONS",
    ]) {
        assert.ok(!html.includes(hidden), `collapsed accordions must not expose ${hidden}`);
    }
});

test("CAPITAL DETAILS expands to contract constraints, margin and risk evidence", async () => {
    const state = await renderStateful();
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-capital-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-capital-toggle-panel");
        assert.ok(panel, "capital panel must expand");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        for (const expected of [
            "CONTRACT CONSTRAINTS / 契約制約", "MIN VALID QUANTITY", "MINIMUM NOTIONAL", "REQUIRED MARGIN",
            "ESTIMATED RISK &amp; FEES", "ESTIMATED LOSS", "ESTIMATED FEES", "LIQUIDITY STATUS",
            "GLOBAL MM STATUS", "CAPITAL_PROTECTION_STANDARD",
        ]) {
            assert.ok(html.includes(expected), `capital details must include ${expected}`);
        }
    } finally {
        await state.cleanup();
    }
});

test("RANKING expands to ranked candidates, eligibility and rejection reasons", async () => {
    const state = await renderStateful();
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-ranking-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-ranking-toggle-panel");
        assert.ok(panel, "ranking panel must expand");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        for (const expected of [
            "SELECTION RESULT", "MARKET TOP", "SELECTED CANDIDATE",
            "FALLBACK APPLIED", "RANKED CANDIDATES", "1. DYMUSDT", "2. ETHUSDT",
            "EXECUTABLE", "NOT EXECUTABLE", "MINIMUM_NOTIONAL_EXCEEDS_CAPITAL",
        ]) {
            assert.ok(html.includes(expected), `ranking must include ${expected}`);
        }
    } finally {
        await state.cleanup();
    }
});

test("DIAGNOSTICS expands to freshness, MM/liquidity, missing evidence and reasons", async () => {
    const state = await renderStateful();
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-diagnostics-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-diagnostics-toggle-panel");
        assert.ok(panel, "diagnostics panel must expand");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        for (const expected of [
            "LAST EVALUATED", "2026-09-26 22:44:44",
            "SELECTION MODE", "FRESHNESS", "UNIVERSE / 対象市場",
            "GLOBAL MM STATUS", "LIQUIDITY STATUS", "MISSING EVIDENCE",
            "SYMBOL SWITCH", "TECHNICAL REASONS", "LAST CYCLE REASONS",
            "MM_STALE", "ORDER AUTHORITY", "NO — ELIGIBILITY ONLY",
        ]) {
            assert.ok(html.includes(expected), `diagnostics must include ${expected}`);
        }
    } finally {
        await state.cleanup();
    }
});

test("accordions open and close as independent keyboard-operable disclosures", async () => {
    const state = await renderStateful();
    try {
        let tree = state.render();
        let capital = findByTestId(tree, "auto-market-selection-capital-toggle");
        let ranking = findByTestId(tree, "auto-market-selection-ranking-toggle");
        assert.equal(capital.type, "button");
        assert.equal(capital.props["aria-expanded"], false);
        assert.equal(capital.props["aria-controls"], "ams-capital-details");
        assert.equal(ranking.props["aria-expanded"], false);

        capital.props.onClick();
        tree = state.render();
        capital = findByTestId(tree, "auto-market-selection-capital-toggle");
        ranking = findByTestId(tree, "auto-market-selection-ranking-toggle");
        assert.equal(capital.props["aria-expanded"], true);
        assert.ok(findByTestId(tree, "auto-market-selection-capital-toggle-panel"));
        // independence: ranking stays collapsed
        assert.equal(ranking.props["aria-expanded"], false);
        assert.equal(findByTestId(tree, "auto-market-selection-ranking-toggle-panel"), null);

        capital.props.onClick();
        tree = state.render();
        capital = findByTestId(tree, "auto-market-selection-capital-toggle");
        assert.equal(capital.props["aria-expanded"], false);
        assert.equal(findByTestId(tree, "auto-market-selection-capital-toggle-panel"), null);
    } finally {
        await state.cleanup();
    }
});

test("critical operator values render in full without applying ellipsis", async () => {
    const html = await renderStatic({ status: criticalStatus, collapsible: true });
    for (const value of ["XRPUSDTM", "DYMUSDT"]) {
        assert.ok(html.includes(value), `full value ${value} must render`);
    }
    assert.match(html, /class="ams-primary-value[^"]*"/);
    const css = await readFile(new URL("../styles/dashboard.css", import.meta.url), "utf8");
    const wrapBlock = css.match(/\.ams-field--wrap \.ams-field-value\s*\{[^}]*\}/);
    assert.ok(wrapBlock, "critical wrap rule must exist");
    assert.match(wrapBlock[0], /white-space:\s*normal/);
    assert.match(wrapBlock[0], /text-overflow:\s*clip/);
    assert.doesNotMatch(wrapBlock[0], /text-overflow:\s*ellipsis/);
    const primaryBlock = css.match(/\.ams-primary-value\s*\{[^}]*\}/);
    assert.ok(primaryBlock);
    assert.match(primaryBlock[0], /overflow-wrap:\s*anywhere/);
});

test("long machine identifiers in diagnostics stay single-line but expose the full value via title", async () => {
    const state = await renderStateful();
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-diagnostics-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-diagnostics-toggle-panel");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        assert.ok(html.includes('title="ams-cycle-0123456789abcdef0123456789abcdef"'));
        assert.ok(html.includes('title="txn-0123456789abcdef"'));
    } finally {
        await state.cleanup();
    }
});

test("AUTHORITY: active symbol source, top candidate preview, and SKIP handler are unchanged", async () => {
    const state = await renderStateful();
    try {
        let calls = 0;
        globalThis.__AMS_HOOK_INDEX__ = 0;
        const tree = state.module.default({
            status: criticalStatus,
            collapsible: true,
            onReselect: () => { calls += 1; },
        });
        const reselect = findByTestId(tree, "auto-market-selection-reselect");
        assert.ok(reselect, "SKIP / RESELECT must render in the primary view");
        assert.equal(reselect.props.disabled, false);
        reselect.props.onClick();
        assert.equal(calls, 1);
    } finally {
        await state.cleanup();
    }

    // Active symbol never falls back to requested/top candidate, and the top
    // candidate stays explicitly labeled PREVIEW.
    const fallback = await renderStatic({
        status: { ...criticalStatus, activeSymbol: null },
        collapsible: true,
    });
    assert.match(fallback, /ACTIVE SYMBOL/);
    assert.match(fallback, /TOP CANDIDATE \/ 最有力候補 · PREVIEW/);
    assert.ok(fallback.includes("DYMUSDT"));
    assert.doesNotMatch(fallback, /XRPUSDTM/);
});

test("AUTHORITY: SKIP / RESELECT disabled logic is unchanged", async () => {
    const html = await renderStatic({
        status: { ...criticalStatus, activeSymbol: null },
        collapsible: true,
        onReselect: () => {},
    });
    assert.match(html, /disabled=""/);
    assert.match(html, /NO_ACTIVE_SYMBOL/);
    assert.match(html, /ams-reselect--disabled/);
});

test("AUTHORITY: current reasons remain in the primary view, historical reasons only in diagnostics", async () => {
    const currentStatus = {
        ...criticalStatus,
        switch: { ...criticalStatus.switch, reasonCodes: ["POSITION_NOT_FLAT"] },
        reasons: ["NO_ELIGIBLE_MARKET"],
    };
    const collapsed = await renderStatic({ status: currentStatus, collapsible: true });
    assert.match(collapsed, /CURRENT REASON \/ 現在の理由/);
    assert.ok(collapsed.includes("POSITION_NOT_FLAT"));
    assert.ok(!collapsed.includes("LAST CYCLE REASONS"));
    assert.ok(!collapsed.includes("MM_STALE"));

    const state = await renderStateful();
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-diagnostics-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-diagnostics-toggle-panel");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        assert.match(html, /LAST CYCLE REASONS/);
        assert.ok(html.includes("MM_STALE"));
        assert.ok(html.includes("CURRENT REASONS"));
    } finally {
        await state.cleanup();
    }
});

test("NO BACKEND / NO API CONTRACT CHANGE: reselect route and handler wiring are intact", async () => {
    const apiSource = await readFile(new URL("../api/index.js", import.meta.url), "utf8");
    assert.match(apiSource, /paperAutoReselect:\s*\(\)\s*=>\s*join\("\/runtime\/paper-auto\/reselect"\)/);
    const panelSource = await readFile(new URL("./market-intelligence/AutoMarketSelectionPanel.jsx", import.meta.url), "utf8");
    assert.match(panelSource, /authenticatedControlRequest\(API\.paperAutoReselect\(\),\s*\{\s*method:\s*"POST"\s*\}\)/);
    const cardSource = await readFile(new URL("./AutoMarketSelectionCard.jsx", import.meta.url), "utf8");
    assert.doesNotMatch(cardSource, /from\s+["'][^"']*backend/);
});

const executionOverride = (execution) => ({
    ...criticalStatus,
    executionEligibility: {
        ...criticalStatus.executionEligibility,
        ...execution,
    },
});

test("missing execution counts are UNAVAILABLE, never a fabricated zero", async () => {
    const state = await renderStateful(executionOverride({
        availability: "UNAVAILABLE", status: "UNAVAILABLE", countsAvailable: false,
        marketEligibleCount: 0, marketRejectedCount: 0,
        executionEligibleCount: 0, executionRejectedCount: 0,
        capitalEligibleCount: 0, capitalRejectedCount: 0,
        fallbackApplied: null, candidates: [], candidateListStatus: "UNAVAILABLE",
        selectedCandidate: {},
    }));
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-ranking-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-ranking-toggle-panel");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        assert.match(html, /MARKET ELIGIBLE \/ REJECTED/);
        assert.match(html, /UNAVAILABLE \/ UNAVAILABLE/);
        assert.match(html, /CANDIDATE LIST UNAVAILABLE \/ NOT EVALUATED/);
        assert.doesNotMatch(html, /0 \/ 0/);
        assert.doesNotMatch(html, />YES</);
    } finally {
        await state.cleanup();
    }
});

test("a completed evaluation renders a real zero and NO_EXECUTABLE_SYMBOL without candidates", async () => {
    const state = await renderStateful(executionOverride({
        availability: "AVAILABLE", status: "NO_EXECUTABLE_SYMBOL", countsAvailable: true,
        marketEligibleCount: 0, marketRejectedCount: 0,
        executionEligibleCount: 0, executionRejectedCount: 0,
        capitalEligibleCount: 0, capitalRejectedCount: 0,
        fallbackApplied: false, candidates: [], candidateListStatus: "EMPTY",
        selectedSymbol: null, selectedCandidate: {},
    }));
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-ranking-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-ranking-toggle-panel");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        assert.match(html, /0 \/ 0/);
        assert.match(html, /NO EXECUTABLE CANDIDATE/);
        assert.doesNotMatch(html, /CANDIDATE LIST UNAVAILABLE/);
    } finally {
        await state.cleanup();
    }
});

test("diagnostics expose REAL/PAPER account context and evidence freshness provenance", async () => {
    const status = {
        ...criticalStatus,
        capitalEligibility: {
            ...criticalStatus.capitalEligibility,
            capitalSource: "PAPER_ACCOUNT",
            evaluatedAt: "2026-09-26T22:44:44Z",
            sourceUpdatedAt: "2026-09-24T08:27:33Z",
        },
        executionEligibility: {
            ...criticalStatus.executionEligibility,
            evaluationScope: { accountContext: "PAPER" },
        },
    };
    const state = await renderStateful(status);
    try {
        let tree = state.render();
        findByTestId(tree, "auto-market-selection-diagnostics-toggle").props.onClick();
        tree = state.render();
        const panel = findByTestId(tree, "auto-market-selection-diagnostics-toggle-panel");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, panel.props.children));
        assert.match(html, /ACCOUNT CONTEXT \/ 口座コンテキスト/);
        assert.match(html, /PAPER/);
        assert.match(html, /CAPITAL SOURCE \/ 資金ソース/);
        assert.match(html, /PAPER_ACCOUNT/);
        assert.match(html, /2026-09-24T08:27:33Z/);
    } finally {
        await state.cleanup();
    }
});

test("execution eligibility is rendered exactly once in the primary card", async () => {
    const html = await renderStatic({ status: criticalStatus, collapsible: true });
    const occurrences = (html.match(/EXECUTION ELIGIBILITY \/ 実行適格性/g) || []).length;
    assert.equal(occurrences, 1, "execution eligibility must not be duplicated");
    assert.match(html, /ORDER AUTHORITY \/ 注文権限/);
    assert.match(html, /READ-ONLY — ELIGIBILITY ONLY/);
});

test("provider and market details are collapsed and expand independently", async () => {
    const snapshotStatus = {
        ...criticalStatus,
        availability: "SAVED_SNAPSHOT",
        activeSymbol: null,
        providerSelection: {
            provider: "HYROTRADER",
            dataSource: "SAVED_SNAPSHOT",
            notLiveObservation: true,
            observedAtUtc: "2026-11-28T07:02:20.883Z",
            status: "NO_EXECUTABLE_SYMBOL",
            selectedSymbol: null,
            universeCompleteness: "UNKNOWN",
            universeStatus: "UNKNOWN_UNIVERSE",
            universeInstrumentCount: 0,
            universeCountIsVerifiedEmpty: false,
            accountScope: "CURRENT_TRIAL_ONLY",
            propPhase: "CHALLENGE",
            stageType: "evaluation",
            challengeStatus: "active",
            executionVenue: "BYBIT_DEMO",
            officialReadVenue: "HYRO_MCP",
            snapshotSha256: "8d8f209e902316c647d9b8e82aa3e75747fa71c0e2e490640bdde47b36edfa70",
            accountInstrumentAuthority: "UNAVAILABLE",
            propRuleAuthority: "UNAVAILABLE",
            marketDataSource: "BYBIT_DEMO_PUBLIC",
            marketDataAvailable: false,
            liquidityStatus: "NOT_EVALUATED",
            mmEntryLocked: true,
            orderAuthority: false,
            requiresExecutionTimeRevalidation: true,
            reasonCodes: ["UNIVERSE_COMPLETENESS_UNKNOWN"],
        },
        reasons: ["UNIVERSE_COMPLETENESS_UNKNOWN"],
    };
    const state = await renderStateful(snapshotStatus);
    try {
        let tree = state.render();
        assert.equal(findByTestId(tree, "ams-provider-selection"), null);
        const toggle = findByTestId(tree, "auto-market-selection-provider-toggle");
        assert.ok(toggle, "provider disclosure must exist");
        assert.equal(toggle.props["aria-expanded"], false);
        toggle.props.onClick();
        tree = state.render();
        const provider = findByTestId(tree, "ams-provider-selection");
        assert.ok(provider, "provider details must expand");
        const html = renderToStaticMarkup(createElement(({ children }) => children, null, provider.props.children));
        for (const expected of ["ACCOUNT &amp; VENUE", "OFFICIAL READ VENUE", "HYRO_MCP", "UNIVERSE STATUS",
            "UNIVERSE VERIFIED EMPTY", "PROP RULE AUTHORITY", "ORDER AUTHORITY", "NO — READ ONLY"]) {
            assert.ok(html.includes(expected), `provider details must include ${expected}`);
        }
        // Provenance remains in the separate diagnostics disclosure.
        assert.equal(findByTestId(tree, "ams-snapshot-provenance"), null);
        findByTestId(tree, "auto-market-selection-diagnostics-toggle").props.onClick();
        tree = state.render();
        const provenance = findByTestId(tree, "ams-snapshot-provenance");
        assert.ok(provenance, "snapshot provenance must expand under diagnostics");
        const provenanceHtml = renderToStaticMarkup(createElement(({ children }) => children, null, provenance.props.children));
        assert.match(provenanceHtml, /OBSERVED AT \(UTC\)/);
        assert.match(provenanceHtml, /SNAPSHOT SHA256/);
        assert.match(provenanceHtml, /8d8f209e902316c647d9b8e82aa3e75747fa71c0e2e490640bdde47b36edfa70/);
    } finally {
        await state.cleanup();
    }
});
