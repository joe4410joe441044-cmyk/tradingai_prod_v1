import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

import { buildPropOperationalView } from "../../../features/prop-accounts/propOperationalViewModel.js";

const directory = dirname(fileURLToPath(import.meta.url));
const componentUrl = new URL("./PropOperationalDashboard.jsx", import.meta.url);

async function loadDashboard() {
    const source = await readFile(componentUrl, "utf8");
    const transformed = await transformWithOxc(source, fileURLToPath(componentUrl));
    // Written one level up so relative imports resolve at the same depth as the
    // component itself.
    const temporary = await mkdtemp(join(dirname(directory), ".prop-op-test-"));
    const output = join(temporary, "PropOperationalDashboard.mjs");
    await writeFile(output, transformed.code);
    try {
        return (await import(`${pathToFileURL(output).href}?t=${Date.now()}`)).default;
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
}

const historicalMetric = (value) => ({
    availability: "HISTORICAL", value, unit: null, currency: "USDT",
    currencyAuthority: "HYRO_CONTRACT", presentable: true,
});
const missing = () => ({
    availability: "UNAVAILABLE", value: null, unit: null, currency: null,
    currencyAuthority: null, presentable: false,
});

const statusModel = {
    financial: [{ key: "equity", metric: historicalMetric("24999.83") }],
    challenge: {
        initialChallengeCapital: missing(), profitTarget: missing(), profitProgress: missing(),
        dailyLossLimit: missing(), remainingDailyLossAllowance: missing(),
        maximumDrawdownLimit: missing(), remainingDrawdownAllowance: missing(),
        ruleViolations: missing(), tradingDayRequirements: missing(),
        challengeStatus: "IN_PROGRESS", challengeStage: "FREE_TRIAL",
        statusIsHistorical: true, statusObservedAt: "2026-11-28T01:13:46Z",
        challengeIdentity: "opaque:abc", observationScope: "TRIAL",
        positionsCount: { value: 0, presentable: true },
        openOrdersCount: { value: 0, presentable: true },
        openOrdersCompleteness: "COMPLETE",
        conditionalOrdersCompleteness: "UNCONFIRMED",
        flatClaim: "OBSERVED_FLAT",
    },
    position: { state: "FLAT", quantity: "0", entryPrice: null, unrealizedPnl: null },
    completeness: { universeStatus: "UNAVAILABLE", marketDataAuthority: "UNAVAILABLE" },
    authority: { runtimeAuthority: "READ_ONLY" },
    provenance: { snapshotSha256: "abc" },
    freshness: { status: "HISTORICAL_SNAPSHOT" },
    dataGating: { status: "OBSERVATION_ACCEPTED" },
    protectionStatus: { state: "UNCONFIRMED" },
};

const registry = [{
    accountSummary: {
        accountId: "acc_1", alias: "Free Trial A", accountType: "PROP",
        program: "HYROTRADER", phase: "FREE_TRIAL",
        platform: "HYRO_MCP", environment: "EXTERNAL_SIMULATION",
    },
    connection: { state: "NOT_CONNECTED" },
    verificationStatus: "UNVERIFIED",
    lifecycleState: "ACTIVE",
}];

const view = (overrides = {}) => buildPropOperationalView({
    registryAccounts: registry,
    selectedAccountId: "acc_1",
    statusModel,
    botStatus: { status: "STOPPED", loopState: "STOPPED" },
    automation: { botManagerBinding: "UNBOUND" },
    ...overrides,
});

test("all ten operational sections render", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    for (const id of [
        "prop-operational-dashboard",
        "prop-global-header",
        "prop-trading-account",
        "prop-challenge-progress",
        "prop-trade-settings",
        "prop-final-preparation",
        "prop-readiness",
        "prop-execution-control",
        "prop-position-orders",
        "prop-trading-cycle",
        "prop-technical-details",
    ]) {
        assert.ok(html.includes(`data-testid="${id}"`), `missing ${id}`);
    }
});

test("PROP BOT start is disabled while the manager is unbound and shows the reason", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    assert.match(html, /START PROP BOT/);
    assert.match(html, /監視基盤が未起動/);
    assert.match(html, /disabled/);
});

test("manual controls are rendered disabled with a reason", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    assert.match(html, /prop-manual-buy/);
    assert.match(html, /prop-manual-blocker/);
    assert.match(html, /共通安全ゲート/);
});

test("historical observation is labelled and the FLAT caveat is present", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    assert.match(html, /観測時点の値/);
    assert.match(html, /完全なFLATとは断定しません/);
});

test("empty registry renders the registration empty state", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, {
        view: buildPropOperationalView({ registryAccounts: [], statusModel: null }),
    }));
    assert.match(html, /prop-account-empty/);
    assert.match(html, /ACCOUNT STATUS で口座を登録/);
    // The empty state carries its own call to action; the footer action must
    // not render a second, identical button.
    assert.equal(html.split("ACCOUNT STATUS を開く").length - 1, 1);
});

test("trading cycle shows NOT_REACHED while stopped", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    assert.match(html, /NOT_REACHED/);
});

test("safety warnings are rendered outside the technical disclosure", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    const warningsIndex = html.indexOf('data-testid="prop-safety-warnings"');
    const disclosureIndex = html.indexOf('data-testid="prop-technical-disclosure"');
    assert.ok(warningsIndex > -1);
    assert.ok(disclosureIndex > warningsIndex, "warnings must precede the disclosure");
});

test("no raw secret-shaped field is rendered", async () => {
    const Dashboard = await loadDashboard();
    const html = renderToStaticMarkup(createElement(Dashboard, { view: view() }));
    assert.doesNotMatch(html, /(api[_-]?key|token|secret|password)/i);
});
