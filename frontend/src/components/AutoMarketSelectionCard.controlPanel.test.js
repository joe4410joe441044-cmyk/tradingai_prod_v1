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
    const temporary = await mkdtemp(join(directory, ".ams-card-panel-"));
    const output = join(temporary, "AutoMarketSelectionCard.mjs");
    const modelUrl = pathToFileURL(join(directory,
        "../features/auto-market-selection/autoMarketSelectionModel.js")).href;
    const code = transformed.code
        .replace('from "../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelUrl}";`);
    try {
        await writeFile(output, code);
        return { module: await import(`${pathToFileURL(output).href}?test=ams-panel`), temporary };
    } catch (error) {
        await rm(temporary, { recursive: true, force: true });
        throw error;
    }
};

const status = {
    selectionMode: "AUTO",
    activeSymbol: "BTCUSDT",
    requestedSymbol: "BTCUSDT",
    topCandidate: { symbol: "ETHUSDT" },
    autoRuntime: { mode: "LIVE_READ_ONLY", runtimeState: "OBSERVING", status: "IDLE", reasonCodes: [] },
    switch: { state: "IDLE", reasonCodes: [] },
    reasons: [],
    capitalEligibility: { status: "ELIGIBLE", availableCapital: "12.5", riskBudget: "0.06" },
    executionEligibility: {
        availability: "AVAILABLE", status: "ELIGIBLE", marketStatus: "ELIGIBLE",
        marketTopSymbol: "ETHUSDT", selectedSymbol: "ETHUSDT",
        availableCapital: "12.5", riskBudget: "0.06",
        selectedCandidate: { symbol: "ETHUSDT", liquidityStatus: "SUFFICIENT" },
        candidates: [], orderAuthority: false,
    },
    freshness: { mm: "FRESH", scanner: "FRESH", ranking: "FRESH", universe: "FRESH" },
};

const renderStatic = async (props) => {
    const { module, temporary } = await loadCard();
    try {
        return renderToStaticMarkup(createElement(module.default, props));
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

test("accordion toggles are real buttons with unique ids and aria-controls targets", async () => {
    const html = await renderStatic({ status, collapsible: true });
    const ids = [];
    for (const key of ["capital", "ranking", "diagnostics"]) {
        const tag = html.match(new RegExp(`<button[^>]*data-testid="auto-market-selection-${key}-toggle"[^>]*>`));
        assert.ok(tag, `${key} toggle must render as a button`);
        assert.match(tag[0], /^<button/);
        const controls = tag[0].match(/aria-controls="([^"]+)"/);
        assert.ok(controls, `${key} toggle must declare aria-controls`);
        ids.push(controls[1]);
    }
    assert.equal(new Set(ids).size, 3, "accordion panels must have unique ids");
    for (const id of ids) assert.equal(html.includes(`id="${id}"`), false, `collapsed panel ${id} must not render`);
});

test("primary card layout collapses responsively without horizontal overflow", async () => {
    const css = await readFile(new URL("../styles/dashboard.css", import.meta.url), "utf8");
    const desktopPrimary = css.match(/\.ams-primary-grid\s*\{[^}]*\}/);
    assert.ok(desktopPrimary);
    assert.match(desktopPrimary[0], /grid-template-columns:\s*repeat\(3, minmax\(0, 1fr\)\)/);
    const mobileBlocks = css.match(/@media \(max-width: 760px\)\s*\{[\s\S]*?\n\}/g) || [];
    const combined = mobileBlocks.join("\n");
    assert.match(combined, /\.ams-control-grid,/);
    assert.match(combined, /\.ams-primary-grid,/);
    assert.match(combined, /grid-template-columns:\s*minmax\(0, 1fr\)/);
});

test("accordion buttons expose a visible focus state", async () => {
    const css = await readFile(new URL("../styles/dashboard.css", import.meta.url), "utf8");
    const focusBlock = css.match(/\.ams-accordion-toggle:focus-visible\s*\{[^}]*\}/);
    assert.ok(focusBlock, "accordion focus-visible rule must exist");
    assert.match(focusBlock[0], /outline:\s*2px solid #57b8ff/);
});

test("capital safety is descriptive only — no control element anywhere in the card", async () => {
    const html = await renderStatic({ status, collapsible: true });
    assert.doesNotMatch(html, /<input/);
    assert.doesNotMatch(html, /<select/);
    assert.doesNotMatch(html, /type="checkbox"/);
    assert.doesNotMatch(html, /type="range"/);
    assert.match(html, /CAPITAL SAFETY \/ 資金安全/);
    assert.match(html, /ALWAYS ON \/ 常時有効/);
});
