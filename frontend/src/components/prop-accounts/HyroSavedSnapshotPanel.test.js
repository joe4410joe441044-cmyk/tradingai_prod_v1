import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

const directory = dirname(fileURLToPath(import.meta.url));
const modelUrl = pathToFileURL(join(directory,
    "../../features/prop-accounts/hyroSavedSnapshot.js")).href;

const projection = (overrides = {}) => ({
    schemaVersion: "hyro-saved-snapshot-projection/v1",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    observedAtUtc: "2026-11-28T07:02:20.883765+00:00",
    provider: "HYROTRADER",
    providerLabel: "HyroTrader",
    accountContext: {
        accountType: "PROP", accountScope: "CURRENT_TRIAL_ONLY", propProgram: "HYROTRADER",
        propPhase: "CHALLENGE", challengeStatus: "active", stageType: "evaluation",
        stagePresent: true, executionMode: "EXTERNAL_SIMULATION", executionVenue: "BYBIT_DEMO",
        officialReadVenue: "HYRO_MCP", identityVerified: true,
    },
    freshness: { className: "HISTORICAL_SNAPSHOT", status: "HISTORICAL_FRESH", notLiveObservation: true, ageSeconds: 120, stale: false },
    stageMetrics: {
        available: true,
        authority: "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
        equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        currentLoss: { value: "0.165474426365", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        violations: 0, positionsCount: 0, openOrdersCount: 0,
    },
    completeness: {
        account: true, positions: "COMPLETE", positionsPages: 1, openOrders: "COMPLETE",
        openOrdersPages: 1, conditionalOpenOrders: "UNKNOWN",
        conditionalOpenOrdersSource: "UNCONFIRMED_NOT_CALLED", flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE", universeInstrumentCount: 0,
        universeAccountVerified: false, accountInstrumentAuthority: "UNAVAILABLE",
        propRuleAuthority: "UNAVAILABLE", marketDataAuthority: "UNAVAILABLE",
        instrumentMetadataAuthority: "PARTIAL",
    },
    unavailableFields: ["conditionalOpenOrders", "universeCompleteness", "selectedSymbol"],
    marketSelection: {
        status: "NO_EXECUTABLE_SYMBOL", selectionStatus: "NO_EXECUTABLE_SYMBOL", stage: "CHALLENGE",
        selectedSymbol: null, universeCompleteness: "UNKNOWN", universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0, universeCountIsVerifiedEmpty: false,
        accountInstrumentAuthority: "UNAVAILABLE",
        accountInstrumentReasons: ["ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE"],
        propRuleAuthority: "UNAVAILABLE", propRuleReason: "PROP_RULE_AUTHORITY_UNAVAILABLE",
        marketDataSource: "BYBIT_DEMO_PUBLIC", marketDataAvailable: false,
        marketDataAuthority: "UNAVAILABLE",
        marketDataReason: "BYBIT_DEMO_PUBLIC_MARKET_DATA_SOURCE_UNAVAILABLE",
        marketDataCompatibility: "UNKNOWN", liquidityStatus: "NOT_EVALUATED",
        mmEntryLocked: true, orderAuthority: false, executionAuthority: "NONE",
        requiresExecutionTimeRevalidation: true, fallbackApplied: false,
        microEdgeStatus: "NO_EXECUTABLE_SYMBOL", microEdgeOrderSent: false,
        reasons: ["UNIVERSE_COMPLETENESS_UNKNOWN", "MM_ENTRY_LOCKED", "PROP_AUTHORITY_UNAVAILABLE", "LIQUIDITY_NOT_EVALUATED"],
    },
    safety: {
        orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0,
        orderCallCount: 0, productionImpact: "NONE", notLiveObservation: true,
    },
    ...overrides,
});

const loadPanel = async () => {
    const sourceUrl = new URL("./HyroSavedSnapshotPanel.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".hyro-snapshot-test-"));
    const cardStub = join(temporary, "cardStub.mjs");
    const apiStub = join(temporary, "apiStub.mjs");
    const cssStub = join(temporary, "cssStub.mjs");
    const output = join(temporary, "HyroSavedSnapshotPanel.mjs");
    await writeFile(cardStub, [
        'import { createElement } from "react";',
        "export default function Card({ status }) {",
        '  return createElement("div", { "data-testid": "stub-ams-card" }, [',
        '    createElement("span", { key: "provider" }, status?.providerSelection?.provider || ""),',
        '    createElement("span", { key: "status" }, status?.providerSelection?.status || ""),',
        '    createElement("span", { key: "order" }, String(status?.providerSelection?.orderAuthority)),',
        '  ]);',
        "}",
    ].join("\n"), "utf8");
    await writeFile(apiStub, "export async function fetchHyroSavedSnapshot() { throw new Error('unexpected live fetch'); }\n", "utf8");
    await writeFile(cssStub, "export default {};\n", "utf8");
    const code = transformed.code
        .replace('from "../AutoMarketSelectionCard.jsx";', `from "${pathToFileURL(cardStub).href}";`)
        .replace('from "../../features/prop-accounts/hyroSavedSnapshotApi.js";', `from "${pathToFileURL(apiStub).href}";`)
        .replace('from "../../features/prop-accounts/hyroSavedSnapshot.js";', `from "${modelUrl}";`)
        .replace('import "./prop-accounts.css";', `import "${pathToFileURL(cssStub).href}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=panel`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

test("saved snapshot panel renders provenance, timestamp, metrics and not-live badge", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, { initialSnapshot: projection() }));
    assert.match(html, /SAVED SNAPSHOT \/ 保存済みスナップショット/);
    assert.match(html, /SAVED_SNAPSHOT · NOT LIVE \/ 履歴/);
    assert.match(html, /data-testid="hyro-snapshot-data-source">SAVED_SNAPSHOT/);
    assert.match(html, /HyroTrader/);
    assert.match(html, /2026-11-28T07:02:20.883Z/);
    assert.match(html, /24999.834525573635 USDT/);
    assert.match(html, /0.165474426365 USDT/);
    assert.match(html, /HISTORICAL_FRESH/);
    assert.match(html, /NOT LIVE/);
});

test("saved snapshot panel shows unknown/unavailable semantics and block reasons", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, { initialSnapshot: projection() }));
    assert.match(html, /UNIVERSE_COMPLETENESS=UNKNOWN/);
    assert.match(html, /ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE/);
    assert.match(html, /PROP_RULE_AUTHORITY_UNAVAILABLE/);
    assert.match(html, /MARKET_DATA_SOURCE_UNAVAILABLE/);
    assert.match(html, /LIQUIDITY_NOT_EVALUATED/);
    assert.match(html, /MM_ENTRY_LOCKED/);
    assert.match(html, /NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /data-testid="hyro-snapshot-conditional-orders">UNKNOWN/);
    assert.doesNotMatch(html, /完全に空の適格ユニバースとして確定/);
});

test("saved snapshot panel keeps order and execution authority at NONE", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, { initialSnapshot: projection() }));
    assert.match(html, /ORDER AUTHORITY NONE/);
    assert.match(html, /EXECUTION AUTHORITY: NONE/);
    assert.match(html, /SELECTED SYMBOL: NO_EXECUTABLE_SYMBOL/);
    assert.match(html, /MM ENTRY: LOCKED/);
    assert.doesNotMatch(html, /ORDER AUTHORITY PRESENT/);
});

test("saved snapshot panel rejects invalid input and does not call the API for provided snapshots", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, { initialSnapshot: projection({ provider: "KUCOIN" }) }));
    assert.match(html, /SAVED SNAPSHOT UNAVAILABLE — SNAPSHOT_PROVIDER_MISMATCH/);
    assert.match(html, /ライブHyro照会へ自動代替しません/);
    assert.doesNotMatch(html, /stub-ams-card/);
});
