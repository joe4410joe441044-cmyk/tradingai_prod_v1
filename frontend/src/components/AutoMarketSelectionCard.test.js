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
    const code = transformed.code
        .replace('from "../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelUrl}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=ams-card`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const render = async (props) => {
    const { default: Card } = await loadCard();
    return renderToStaticMarkup(createElement(Card, props));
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

test("header keeps the bilingual title and a current selection status badge", async () => {
    const html = await render({ status });
    assert.match(html, /AUTO MARKET SELECTION \/ 自動市場選定/);
    assert.match(html, /data-testid="auto-market-selection-status-badge"/);
    assert.match(html, /OBSERVING/);
    // redundant descriptive subtitles were removed
    assert.doesNotMatch(html, /市場スキャン \/ ランキング \/ 選定/);
});

test("selection control is rendered at the top, before primary information and actions", async () => {
    const html = await render({ status });
    const controlIndex = html.indexOf('data-testid="auto-market-selection-control"');
    const essentialIndex = html.indexOf('data-testid="auto-market-selection-essential"');
    const reselectIndex = html.indexOf('data-testid="auto-market-selection-reselect"');
    const accordionIndex = html.indexOf("ams-accordions");
    assert.ok(controlIndex !== -1 && essentialIndex !== -1 && reselectIndex !== -1 && accordionIndex !== -1);
    assert.ok(controlIndex < essentialIndex);
    assert.ok(essentialIndex < reselectIndex);
    assert.ok(reselectIndex < accordionIndex);
});

test("selection control reports the authoritative AUTO mode read-only", async () => {
    const html = await render({ status });
    const mode = html.match(/data-testid="auto-market-selection-mode"[^>]*>([^<]*)</);
    assert.ok(mode, "market mode value must render");
    assert.equal(mode[1].trim(), "AUTO");
    assert.match(html, /CONFIGURED IN OPERATION PREPARATION/);
    // No independent mode authority is introduced on the card.
    assert.doesNotMatch(html, /<button[^>]*>[\s\S]*?MARKET MODE/);
    assert.doesNotMatch(html, /<select/);
});

test("selection control reports MANUAL accurately when the authoritative setting is manual", async () => {
    const html = await render({ status: { ...status, selectionMode: "MANUAL" } });
    const mode = html.match(/data-testid="auto-market-selection-mode"[^>]*>([^<]*)</);
    assert.ok(mode);
    assert.equal(mode[1].trim(), "MANUAL");
    assert.match(html, /SKIP \/ RESELECT/);
    assert.match(html, /disabled=""/);
    assert.match(html, /NOT_AUTO_MODE/);
});

test("capital safety is always on and not operator-disableable", async () => {
    const html = await render({ status });
    const cell = html.match(/data-testid="auto-market-selection-capital-safety"[\s\S]*?<\/div>/);
    assert.ok(cell, "capital safety cell must exist");
    assert.match(cell[0], /CAPITAL SAFETY \/ 資金安全/);
    assert.match(cell[0], /ALWAYS ON \/ 常時有効/);
    assert.match(cell[0], /NOT OPERATOR-DISABLEABLE/);
    assert.match(cell[0], /status-safe/);
    assert.doesNotMatch(cell[0], /<button/);
    assert.doesNotMatch(cell[0], /<input/);
});

test("primary information always displays the six essential values", async () => {
    const html = await render({ status });
    for (const label of [
        "ACTIVE SYMBOL / 現在銘柄",
        "TOP CANDIDATE / 最有力候補 · PREVIEW",
        "EXECUTION ELIGIBILITY / 実行適格性",
        "AVAILABLE CAPITAL / 利用可能資金",
        "RISK BUDGET / リスク予算",
        "CURRENT REASON / 現在の理由",
    ]) {
        assert.ok(html.includes(label), `primary information must include ${label}`);
    }
    assert.match(html, /XRPUSDTM/);
    assert.match(html, /ETHUSDT/);
});

test("active symbol and top candidate keep separate authority", async () => {
    const html = await render({ status, requestedSymbol: "MEWUSDT" });
    assert.match(html, /ACTIVE SYMBOL \/ 現在銘柄/);
    assert.match(html, /XRPUSDTM/);
    assert.match(html, /TOP CANDIDATE \/ 最有力候補 · PREVIEW/);
    assert.match(html, /ETHUSDT/);
});

test("unknown capital values never render as a fake zero", async () => {
    const html = await render({
        status: {
            ...status,
            capitalEligibility: { status: "UNAVAILABLE" },
            executionEligibility: { availability: "AVAILABLE", status: "INELIGIBLE", candidates: [] },
        },
    });
    assert.match(html, /AVAILABLE CAPITAL \/ 利用可能資金/);
    assert.match(html, /UNAVAILABLE/);
    assert.doesNotMatch(html, />0</);
});

test("a known zero capital value stays zero", async () => {
    const html = await render({
        status: {
            ...status,
            capitalEligibility: { status: "ELIGIBLE", availableCapital: 0, riskBudget: 0 },
            executionEligibility: { availability: "AVAILABLE", status: "INELIGIBLE", availableCapital: 0, riskBudget: 0, candidates: [] },
        },
    });
    assert.match(html, /AVAILABLE CAPITAL \/ 利用可能資金/);
    // FF03-R1 (R1-09): capital keeps currency precision, so a known zero is
    // "0.00" — still a real zero, never "UNAVAILABLE".
    assert.match(html, /AVAILABLE CAPITAL \/ 利用可能資金<\/span><strong class="ams-primary-value ">0\.00</);
});

test("stale evidence is preserved as a visible primary warning", async () => {
    const html = await render({ status: { ...status, freshness: { mm: "STALE", scanner: "STALE" } } });
    const warnings = html.match(/data-testid="auto-market-selection-warnings"[\s\S]*?<\/div>\s*<div class="ams-essential-actions"/);
    assert.ok(warnings, "primary warnings block must exist");
    assert.match(warnings[0], /STALE/);
    assert.match(warnings[0], /status-danger/);
});

test("NO_EXECUTABLE_SYMBOL is surfaced as a warning in the primary view and never safe", async () => {
    const html = await render({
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
    });
    assert.match(html, /NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /NOT EXECUTABLE \/ 実行不可/);
    assert.doesNotMatch(html, /status-safe">NO_EXECUTABLE_SYMBOL/);
});

test("an unexpected order-authority claim is a visible danger warning, never safe", async () => {
    const html = await render({
        status: {
            ...status,
            executionEligibility: {
                availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
                marketTopSymbol: "BTCUSDT", selectedSymbol: "ETHUSDT",
                fallbackApplied: false, selectedCandidate: {}, candidates: [],
                orderAuthority: true,
            },
        },
    });
    assert.match(html, /REVIEW REQUIRED/);
    assert.match(html, /status-danger/);
    assert.doesNotMatch(html, /NO — ELIGIBILITY ONLY<\/strong>/);
});

test("SKIP / RESELECT is the only action and sits in the primary area", async () => {
    const html = await render({ status });
    assert.equal((html.match(/data-testid="auto-market-selection-reselect"/g) || []).length, 1);
    assert.match(html, /SKIP \/ RESELECT/);
    assert.match(html, /スキップ \/ 再選定/);
    assert.match(html, /class="ams-reselect"/);
    assert.match(html, /ams-reselect-cell/);
});

test("SKIP / RESELECT disables with an explanation when no active symbol exists", async () => {
    const html = await render({ status: { ...status, activeSymbol: null }, onReselect: () => {} });
    assert.match(html, /disabled=""/);
    assert.match(html, /NO_ACTIVE_SYMBOL/);
    assert.match(html, /ams-reselect--disabled/);
    assert.match(html, /SKIP \/ RESELECT/);
    assert.match(html, /aria-label="SKIP \/ RESELECT \(NO_ACTIVE_SYMBOL\)"/);
});

test("SKIP / RESELECT honors an external rereselect blocker", async () => {
    const html = await render({ status, onReselect: () => {}, reselectDisabled: true, reselectReason: "POSITION_OPEN" });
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

test("all three secondary accordions are collapsed by default", async () => {
    const html = await render({ status, collapsible: true });
    for (const id of ["capital", "ranking", "diagnostics"]) {
        const toggle = html.match(new RegExp(`<button[^>]*data-testid="auto-market-selection-${id}-toggle"[^>]*>`));
        assert.ok(toggle, `${id} accordion toggle must exist`);
        assert.match(toggle[0], /aria-expanded="false"/);
        assert.doesNotMatch(html, new RegExp(`data-testid="auto-market-selection-${id}-toggle-panel"`));
    }
    // collapsed bulk is not present in the DOM
    for (const hidden of ["SELECTION MODE", "REMAINING EXPOSURE", "SYMBOL SWITCH", "LAST CYCLE REASONS", "SCANNER / スキャナー"]) {
        assert.ok(!html.includes(hidden), `collapsed accordions must not expose ${hidden}`);
    }
});

test("secondary evidence groups use compact accordion headings", async () => {
    const html = await render({ status });
    assert.match(html, /CAPITAL DETAILS \/ 資金詳細/);
    assert.match(html, /RANKING \/ 候補ランキング/);
    assert.match(html, /DIAGNOSTICS \/ 詳細診断/);
});

test("AUTO card does not import backend code (UI-only contract)", async () => {
    const cardSource = await readFile(new URL("./AutoMarketSelectionCard.jsx", import.meta.url), "utf8");
    assert.doesNotMatch(cardSource, /from\s+["'][^"']*backend/);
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
        reasons: ["UNIVERSE_COMPLETENESS_UNKNOWN", "MM_ENTRY_LOCKED"],
    };
    const html = renderToStaticMarkup(createElement(Card, { status: snapshotStatus }));
    // The saved-snapshot warning remains critical information in the primary area.
    assert.match(html, /SAVED_SNAPSHOT · NOT LIVE/);
    assert.match(html, /NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /UNIVERSE_COMPLETENESS_UNKNOWN/);
    // Provider and technical detail live in collapsed-by-default disclosures.
    assert.match(html, /PROVIDER &amp; MARKET DETAILS \/ プロバイダー・市場詳細/);
    assert.match(html, /DIAGNOSTICS \/ 詳細診断/);
    assert.ok(!html.includes("ACCOUNT INSTRUMENT AUTHORITY"),
        "collapsed provider details must not expose the full detail grid");
    assert.ok(!html.includes("OBSERVED AT (UTC)"),
        "collapsed provenance must not expose the observation timestamp grid");
    assert.doesNotMatch(html, /ORDER AUTHORITY<\/span><strong[^>]*>YES/);
});
