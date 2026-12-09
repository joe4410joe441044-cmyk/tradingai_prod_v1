import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

const directory = dirname(fileURLToPath(import.meta.url));
const helperUrl = pathToFileURL(join(directory,
    "../../features/market-selection/providerMarketSelection.js")).href;

const loadSummary = async () => {
    const sourceUrl = new URL("./ProviderMarketSelectionSummary.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".provider-summary-test-"));
    const output = join(temporary, "ProviderMarketSelectionSummary.mjs");
    const code = transformed.code
        .replace('from "../../utils/appNavigation.js";', `from "${new URL("../../utils/appNavigation.js", import.meta.url).href}";`)
        .replace('from "../../features/market-selection/providerMarketSelection.js";', `from "${helperUrl}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=summary`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const status = (overrides = {}) => ({
    activeSymbol: null,
    providerSelection: {
        provider: "HYROTRADER",
        status: "NO_EXECUTABLE_SYMBOL",
        selectedSymbol: null,
    },
    executionEligibility: {
        availability: "UNAVAILABLE",
        status: "NO_EXECUTABLE_SYMBOL",
        reasonCodes: ["MM_ENTRY_LOCKED"],
    },
    ...overrides,
});

test("summary renders provider context, selected-symbol absence and blocking reason", async () => {
    const { default: Summary } = await loadSummary();
    const html = renderToStaticMarkup(createElement(Summary, {
        mode: "PROP",
        accountContextLabel: "PROP / HyroTrader",
        providerLabel: "HyroTrader",
        status: status(),
        historical: true,
    }));
    assert.match(html, /data-testid="market-selection-summary"/);
    assert.match(html, /PROP \/ HyroTrader/);
    assert.match(html, /NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /MM_ENTRY_LOCKED/);
    assert.match(html, /href="\/market-intelligence"/);
    // Compact summary only: no duplicated capital/detail rows or controls.
    assert.doesNotMatch(html, /AVAILABLE CAPITAL|RISK BUDGET|SNAPSHOT SHA256/);
    assert.doesNotMatch(html, /ORDER AUTHORITY PRESENT/);
});

test("summary shows explicit unavailable state without inventing data", async () => {
    const { default: Summary } = await loadSummary();
    const html = renderToStaticMarkup(createElement(Summary, {
        mode: "PROP",
        status: null,
        unavailable: true,
        error: "HYRO_SNAPSHOT_UNAVAILABLE",
        dataSource: "SAVED_SNAPSHOT",
    }));
    assert.match(html, /SAVED SNAPSHOT UNAVAILABLE/);
    assert.match(html, /HYRO_SNAPSHOT_UNAVAILABLE/);
    assert.match(html, /UNAVAILABLE/);
    assert.doesNotMatch(html, /ETHUSDT|BTCUSDT|XRPUSDT/);
});
