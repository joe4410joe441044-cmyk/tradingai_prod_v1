import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

const directory = dirname(fileURLToPath(import.meta.url));

const loadCard = async () => {
    const sourceUrl = new URL("./AutoMarketSelectionCard.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".ams-card-test-"));
    const output = join(temporary, "AutoMarketSelectionCard.mjs");
    const modelUrl = pathToFileURL(join(directory,
        "../features/auto-market-selection/autoMarketSelectionModel.js")).href;
    const operationModelUrl = pathToFileURL(join(directory,
        "./operation/operationPreparationModel.js")).href;
    const code = transformed.code
        .replace('from "../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelUrl}";`)
        .replace('from "./operation/operationPreparationModel.js";', `from "${operationModelUrl}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=ams-card`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const status = {
    selectionMode: "AUTO",
    activeSymbol: "XRPUSDTM",
    requestedSymbol: "XRPUSDTM",
    topCandidate: { symbol: "ETHUSDT" },
    autoRuntime: {
        mode: "AUTO_PAPER", runtimeState: "OBSERVING", status: "IDLE", cycleId: null,
        lastCycleStatus: "COMPLETED_BLOCKED", lastCycleId: "ams-cycle-9",
        reasonCodes: ["MM_STALE", "ELIGIBILITY_STALE", "CAPITAL_INELIGIBLE"],
    },
    switch: { state: "IDLE", reasonCodes: [] },
    reasons: [],
    capitalEligibility: { status: "ELIGIBLE", mmRegime: "FRESH" },
    freshness: { mm: "FRESH" },
};

test("AUTO card labels last-cycle reasons as historical, not current blockers", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status }));
    assert.match(html, /LAST CYCLE STATUS/);
    assert.match(html, /COMPLETED_BLOCKED/);
    assert.match(html, /LAST CYCLE ID/);
    assert.match(html, /ams-cycle-9/);
    assert.match(html, /LAST CYCLE REASONS/);
    assert.match(html, /MM_STALE · ELIGIBILITY_STALE · CAPITAL_INELIGIBLE/);
    assert.doesNotMatch(html, />REASONS</);
    // current snapshot stays authoritative and untouched
    assert.match(html, /ELIGIBLE/);
    assert.match(html, /FRESH/);
});

test("AUTO card keeps active symbol and top candidate preview separate", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status }));
    assert.match(html, /ACTIVE SYMBOL/);
    assert.match(html, /TOP CANDIDATE \/ 最有力候補 · PREVIEW/);
    assert.match(html, /XRPUSDTM/);
    assert.match(html, /ETHUSDT/);
});

test("AUTO card renders exactly one red SKIP / RESELECT button in the status grid", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status }));
    const matches = html.match(/data-testid="auto-market-selection-reselect"/g);
    assert.equal(matches.length, 1);
    assert.match(html, /SKIP \/ RESELECT/);
    assert.match(html, /class="ams-reselect"/);
    assert.match(html, /ams-reselect-cell/);
});

test("SKIP / RESELECT stays in the essential view, not the header or diagnostics", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status }));
    const headerIndex = html.indexOf('class="ams-card-header"');
    const essentialIndex = html.indexOf('data-testid="auto-market-selection-essential"');
    const detailsIndex = html.indexOf('data-testid="auto-market-selection-details"');
    const reselectIndex = html.indexOf('data-testid="auto-market-selection-reselect"');
    assert.ok(headerIndex !== -1 && essentialIndex !== -1 && detailsIndex !== -1 && reselectIndex !== -1);
    assert.ok(reselectIndex > headerIndex);
    assert.ok(reselectIndex > essentialIndex);
    assert.ok(reselectIndex < detailsIndex);
});

test("SKIP / RESELECT follows LAST EVALUATED in the essential view", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status }));
    const gridIndex = html.indexOf('class="ams-essential-grid"');
    const lastEvaluatedIndex = html.indexOf('>LAST EVALUATED / 最終評価<');
    const reselectIndex = html.indexOf('data-testid="auto-market-selection-reselect"');
    const detailsIndex = html.indexOf('data-testid="auto-market-selection-details"');
    assert.ok(gridIndex !== -1 && lastEvaluatedIndex !== -1 && reselectIndex !== -1 && detailsIndex !== -1);
    assert.ok(lastEvaluatedIndex > gridIndex);
    assert.ok(reselectIndex > lastEvaluatedIndex);
    assert.ok(reselectIndex < detailsIndex);
});

test("AUTO card keeps AVAILABLE and collapse control in the header", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status, collapsible: true }));
    assert.match(html, /AVAILABLE/);
    assert.match(html, /ams-disclosure-icon/);
});

test("AUTO card keeps cycle metadata and the 4-column grid intact", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, { status }));
    assert.match(html, /LAST CYCLE STATUS/);
    assert.match(html, /LAST CYCLE ID/);
    assert.match(html, /LAST EVALUATED/);
    assert.match(html, /ams-symbol-grid/);
});

test("AUTO card disables SKIP / RESELECT without an active symbol", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(
        Card,
        { status: { ...status, activeSymbol: null }, onReselect: () => {} },
    ));
    assert.match(html, /disabled=""/);
    assert.match(html, /NO_ACTIVE_SYMBOL/);
    assert.match(html, /ams-reselect--disabled/);
    assert.match(html, /SKIP \/ RESELECT/);
    assert.match(html, /aria-label="SKIP \/ RESELECT \(NO_ACTIVE_SYMBOL\)"/);
});

test("AUTO card honors an external reselect blocker", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(
        Card,
        { status, onReselect: () => {}, reselectDisabled: true, reselectReason: "POSITION_OPEN" },
    ));
    assert.match(html, /disabled=""/);
    assert.match(html, /POSITION_OPEN/);
});

test("reselect disabled style stays visible and never collapses to zero opacity or hidden", async () => {
    const css = await readFile(new URL("../styles/dashboard.css", import.meta.url), "utf8");
    const disabledBlock = css.match(/\.ams-reselect:disabled,\s*\.ams-reselect--disabled\s*\{[^}]*\}/);
    assert.ok(disabledBlock, "disabled selector block must exist");
    assert.match(disabledBlock[0], /background:\s*#4a2126/);
    assert.match(disabledBlock[0], /color:\s*#d7a9ad/);
    assert.match(disabledBlock[0], /cursor:\s*not-allowed/);
    assert.doesNotMatch(disabledBlock[0], /opacity:\s*0\b/);
    assert.doesNotMatch(disabledBlock[0], /visibility:\s*hidden/);
    assert.doesNotMatch(disabledBlock[0], /display:\s*none/);
});

test("AUTO card surfaces capital-aware execution eligibility without implying order authority", async () => {
    const { default: Card } = await loadCard();
    const executionStatus = {
        ...status,
        capitalEligibility: {
            status: "ELIGIBLE", availableCapital: "500", riskBudget: "2.5",
            remainingExposure: "500", remainingPositionCapacity: 1, mmRegime: "NORMAL",
        },
        executionEligibility: {
            availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
            marketTopSymbol: "BTCUSDT", selectedSymbol: "ETHUSDT", fallbackApplied: true,
            marketEligibleCount: 3, marketRejectedCount: 1,
            executionEligibleCount: 2, executionRejectedCount: 2,
            capitalEligibleCount: 2, capitalRejectedCount: 2,
            equity: "500", availableCapital: "500", riskPercent: "0.5",
            riskBudget: "2.5", effectiveLeverage: "1",
            selectedCandidate: {
                symbol: "ETHUSDT", minimumQuantity: "1", minimumOrderNotional: "60",
                estimatedLoss: "0.6", requiredMargin: "60",
                liquidityStatus: "SUFFICIENT", rejectionReason: null,
            },
            candidates: [], reasonCodes: [], orderAuthority: false,
        },
    };
    const html = renderToStaticMarkup(createElement(Card, { status: executionStatus }));
    assert.match(html, /GLOBAL MM STATUS/);
    assert.match(html, /MARKET ELIGIBLE/);
    assert.match(html, /EXECUTION ELIGIBLE/);
    assert.match(html, /MIN VALID QUANTITY/);
    assert.match(html, /MINIMUM NOTIONAL/);
    assert.match(html, />60</);
    assert.match(html, /ESTIMATED LOSS/);
    assert.match(html, /REQUIRED MARGIN/);
    assert.match(html, /LIQUIDITY STATUS/);
    assert.match(html, /SUFFICIENT/);
    assert.match(html, /CAPITAL ELIGIBLE \/ REJECTED/);
    assert.match(html, /EXECUTION ELIGIBLE \/ REJECTED/);
    assert.match(html, /ORDER AUTHORITY/);
    assert.match(html, /NO — ELIGIBILITY ONLY/);
    assert.match(html, /FALLBACK APPLIED/);
    assert.match(html, /YES/);
});

test("liquidity evidence remains explicit: NOT_EVALUATED is warning, never sufficient", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, {
        status: {
            ...status,
            executionEligibility: {
                availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
                marketTopSymbol: "BTCUSDT", selectedSymbol: "ETHUSDT",
                fallbackApplied: false, selectedCandidate: {
                    symbol: "ETHUSDT", liquidityStatus: "NOT_EVALUATED",
                }, candidates: [], orderAuthority: false,
            },
        },
    }));
    assert.match(html, /LIQUIDITY STATUS/);
    assert.match(html, /NOT_EVALUATED/);
    assert.match(html, /status-warning">NOT_EVALUATED/);
    assert.doesNotMatch(html, /status-safe">NOT_EVALUATED/);
});

test("insufficient liquidity is never rendered as safe", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, {
        status: {
            ...status,
            executionEligibility: {
                availability: "AVAILABLE", status: "INELIGIBLE", marketStatus: "ELIGIBLE",
                marketTopSymbol: "BTCUSDT", selectedSymbol: null,
                fallbackApplied: false, selectedCandidate: {
                    liquidityStatus: "INSUFFICIENT",
                    rejectionReason: "LIQUIDITY_INSUFFICIENT",
                }, candidates: [], orderAuthority: false,
            },
        },
    }));
    assert.match(html, /LIQUIDITY_INSUFFICIENT/);
    assert.match(html, /status-danger">INSUFFICIENT/);
});

test("NO_EXECUTABLE_SYMBOL is warning-styled and never rendered as safe", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, {
        status: {
            ...status,
            autoRuntime: { ...status.autoRuntime, status: "NO_EXECUTABLE_SYMBOL" },
            executionEligibility: {
                availability: "AVAILABLE", status: "NO_EXECUTABLE_SYMBOL",
                marketStatus: "ELIGIBLE", marketTopSymbol: "BTCUSDT",
                selectedSymbol: null, fallbackApplied: false,
                executionEligibleCount: 0, executionRejectedCount: 2,
                selectedCandidate: {}, candidates: [], orderAuthority: false,
            },
        },
    }));
    assert.match(html, /NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /status-warning/);
    assert.doesNotMatch(html, /status-safe">NO_EXECUTABLE_SYMBOL/);
});

test("an unexpected order-authority claim is never rendered as safe", async () => {
    const { default: Card } = await loadCard();
    const html = renderToStaticMarkup(createElement(Card, {
        status: {
            ...status,
            executionEligibility: {
                availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
                marketTopSymbol: "BTCUSDT", selectedSymbol: "ETHUSDT",
                fallbackApplied: false, selectedCandidate: {}, candidates: [],
                orderAuthority: true,
            },
        },
    }));
    assert.match(html, /REVIEW REQUIRED — EXPLICIT AUTHORITY CLAIM/);
    assert.doesNotMatch(html, /NO — ELIGIBILITY ONLY/);
    assert.match(html, /status-danger/);
});

test("AUTO card renders provider selection diagnostics for saved snapshots without execution authority", async () => {
    const { default: Card } = await loadCard();
    const snapshotStatus = {
        ...status,
        availability: "SAVED_SNAPSHOT",
        activeSymbol: null,
        providerSelection: {
            provider: "HYROTRADER",
            dataSource: "SAVED_SNAPSHOT",
            notLiveObservation: true,
            observedAtUtc: "2026-11-28T07:02:20.883Z",
            stage: "CHALLENGE",
            status: "NO_EXECUTABLE_SYMBOL",
            selectedSymbol: null,
            completeness: "UNKNOWN",
            universeCompleteness: "UNKNOWN",
            universeStatus: "UNKNOWN_UNIVERSE",
            universeInstrumentCount: 0,
            accountInstrumentAuthority: "UNAVAILABLE",
            propRuleAuthority: "UNAVAILABLE",
            marketDataSource: "BYBIT_DEMO_PUBLIC",
            marketDataAvailable: false,
            liquidityStatus: "NOT_EVALUATED",
            mmEntryLocked: true,
            orderAuthority: false,
            reasonCodes: ["UNIVERSE_COMPLETENESS_UNKNOWN", "MM_ENTRY_LOCKED"],
        },
    };
    const html = renderToStaticMarkup(createElement(Card, { status: snapshotStatus }));
    assert.match(html, /SAVED_SNAPSHOT · NOT LIVE/);
    assert.match(html, /PROVIDER SELECTION/);
    assert.match(html, /HYROTRADER/);
    assert.match(html, /UNIVERSE COMPLETENESS/);
    assert.match(html, /ACCOUNT INSTRUMENT AUTHORITY/);
    assert.match(html, /PROP RULE AUTHORITY/);
    assert.match(html, /MARKET DATA SOURCE/);
    assert.match(html, /BYBIT_DEMO_PUBLIC \/ UNAVAILABLE/);
    assert.match(html, /LIQUIDITY STATUS/);
    assert.match(html, /NOT_EVALUATED/);
    assert.match(html, /MM ENTRY/);
    assert.match(html, /LOCKED/);
    assert.match(html, /NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /NO — READ ONLY/);
    assert.match(html, /OBSERVED AT \(UTC\)/);
    assert.doesNotMatch(html, /ORDER AUTHORITY<\/span><strong[^>]*>YES/);
});
