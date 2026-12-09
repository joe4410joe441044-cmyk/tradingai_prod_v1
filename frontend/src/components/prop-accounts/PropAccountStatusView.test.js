import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

import { buildPropAccountStatus } from "../../features/prop-accounts/propAccountStatusModel.js";

const directory = dirname(fileURLToPath(import.meta.url));
const modelUrl = pathToFileURL(join(directory,
    "../../features/prop-accounts/propAccountStatusModel.js")).href;
const providersUrl = pathToFileURL(join(directory,
    "../../features/prop-accounts/propAccountProviders.js")).href;

const loadView = async () => {
    const sourceUrl = new URL("./PropAccountStatusView.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".prop-account-status-test-"));
    const metricStub = join(temporary, "metricStub.mjs");
    const apiStub = join(temporary, "apiStub.mjs");
    const cssStub = join(temporary, "cssStub.mjs");
    const managementStub = join(temporary, "managementStub.mjs");
    const clientStub = join(temporary, "clientStub.mjs");
    const modelStub = join(temporary, "modelStub.mjs");
    const output = join(temporary, "PropAccountStatusView.mjs");
    await writeFile(metricStub, [
        'import { createElement } from "react";',
        "export default function StatusMetric({ label, value, testId, tone }) {",
        '  return createElement("div", { className: "semantic-metric" }, [',
        '    createElement("span", { key: "label", className: "semantic-metric-label" }, String(label ?? "")),',
        '    createElement("span", { key: "value", className: "semantic-metric-value", "data-testid": testId }, String(value ?? "")),',
        "  ]);",
        "}",
    ].join("\n"), "utf8");
    await writeFile(apiStub,
        "export async function fetchHyroSavedSnapshot() { throw new Error('unexpected live fetch'); }\n"
        + "export async function readHyroObservationReadModel() { throw new Error('unexpected live fetch'); }\n",
        "utf8");
    await writeFile(cssStub, "export default {};\n", "utf8");
    await writeFile(managementStub, [
        'import { createElement } from "react";',
        "export default function PropAccountManagementPanel() { return createElement('div', { 'data-testid': 'am-panel' }, null); }",
    ].join("\n"), "utf8");
    await writeFile(clientStub, "export function resolveAccountManagementClient() { return {}; }\n", "utf8");
    await writeFile(modelStub,
        "export function deriveAccountLifecycle() { return { state: 'UNKNOWN', executable: false, authority: 'UNKNOWN', label: 'UNKNOWN', observedAt: null }; }\n",
        "utf8");
    const code = transformed.code
        .replace('from "../runtime/StatusMetric.jsx";', `from "${pathToFileURL(metricStub).href}";`)
        .replace('from "../../features/prop-accounts/hyroSavedSnapshotApi.js";', `from "${pathToFileURL(apiStub).href}";`)
        .replace('from "../../features/prop-accounts/hyroObservationReadApi.js";', `from "${pathToFileURL(apiStub).href}";`)
        .replace('from "../../features/prop-accounts/propAccountStatusModel.js";', `from "${modelUrl}";`)
        .replace('from "../../features/prop-accounts/propAccountProviders.js";', `from "${providersUrl}";`)
        .replace('from "../../features/prop-accounts/accountManagementClient.js";', `from "${pathToFileURL(clientStub).href}";`)
        .replace('from "../../features/prop-accounts/accountManagementModel.js";', `from "${pathToFileURL(modelStub).href}";`)
        .replace('from "./PropAccountManagementPanel.jsx";', `from "${pathToFileURL(managementStub).href}";`)
        .replace('import "./prop-accounts.css";', `import "${pathToFileURL(cssStub).href}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=prop-account-status-view`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const fixtureStatus = () => buildPropAccountStatus({ providerId: "DEMO_PROP_FIXTURE" });
const unavailableStatus = () => buildPropAccountStatus({ providerId: "HYROTRADER" });

/* A realistic identity-bound saved-snapshot model (mirrors the projected
   `hyro-saved-snapshot-projection/v1` shape emitted by the CC backend). */
const savedSnapshotModel = () => ({
    availability: "AVAILABLE",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    provider: "HYROTRADER",
    observedAtUtc: "2026-11-28T07:02:20.883765+00:00",
    snapshotSha256: "8d8f209e902316c647d9b8e82aa3e75747fa71c0e2e490640bdde47b36edfa70",
    accountContext: {
        accountType: "PROP",
        accountScope: "CURRENT_TRIAL_ONLY",
        propProgram: "HYROTRADER",
        propPhase: "CHALLENGE",
        challengeStatus: "active",
        stageType: "evaluation",
        stagePresent: true,
        executionMode: "EXTERNAL_SIMULATION",
        executionVenue: "BYBIT_DEMO",
        officialReadVenue: "HYRO_MCP",
        identityVerified: true,
    },
    freshness: { className: "HISTORICAL_SNAPSHOT", notLiveObservation: true, status: "HISTORICAL_FRESH", ageSeconds: 180, stale: false },
    stageMetrics: {
        available: true,
        authority: "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
        equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        currentLoss: { value: "0.165474426365", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        violations: 0,
        positionsCount: 0,
        openOrdersCount: 0,
    },
    completeness: {
        account: true,
        positions: "COMPLETE",
        positionsPages: 1,
        openOrders: "COMPLETE",
        openOrdersPages: 1,
        conditionalOpenOrders: "UNKNOWN",
        flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN",
        universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0,
        accountInstrumentAuthority: "UNAVAILABLE",
        propRuleAuthority: "UNAVAILABLE",
        marketDataAuthority: "UNAVAILABLE",
    },
    safety: { orderAuthority: false, executionAuthority: "NONE", mutationCallCount: 0, orderCallCount: 0, productionImpact: "NONE" },
});

const populatedStatus = () => buildPropAccountStatus({
    providerId: "HYROTRADER",
    savedSnapshotModel: savedSnapshotModel(),
    observationReadModel: null,
});

const FULL_SECTIONS = [
    "prop-provider-selector",
    "prop-challenge-selector",
    "prop-account-section",
    "prop-financial-status",
    "prop-financial-grid",
    "prop-challenge-section",
    "prop-position-section",
    "prop-last-position-event-section",
    "prop-runtime-section",
    "prop-context-section",
];

test("PROP view renders the full structure with provider, challenge, financial, position, runtime", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, {
        initialStatus: fixtureStatus(),
        includeTestProvider: true,
    }));
    assert.match(html, /data-testid="prop-provider-selector"/);
    assert.match(html, /data-testid="prop-provider-option-hyrotrader"/);
    assert.match(html, /data-testid="prop-provider-option-demo_prop_fixture"/);
    assert.match(html, /data-testid="prop-challenge-selector"/);
    assert.match(html, /data-testid="prop-financial-status"/);
    assert.match(html, /data-testid="prop-financial-grid"/);
    assert.match(html, /data-testid="prop-challenge-section"/);
    assert.match(html, /data-testid="prop-position-section"/);
    assert.match(html, /data-testid="prop-runtime-section"/);
    assert.match(html, /data-testid="prop-context-section"/);
});

test("PROP view renders the COMPLETE structure when observations are UNAVAILABLE", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, {
        initialStatus: unavailableStatus(),
    }));
    for (const section of FULL_SECTIONS) {
        assert.match(html, new RegExp(`data-testid="${section}"`), `section ${section} must remain visible`);
    }
    assert.match(html, /data-testid="prop-observation-banner-unavailable"/);
    assert.match(html, /PROP ACCOUNT STATUS UNAVAILABLE/);
    // Nine financial cards remain visible even when every metric is unknown.
    for (const key of ["equity", "availableBalance", "walletBalance", "unrealizedPnl", "realizedPnlToday", "totalPnlToday", "marginUsed", "marginAvailable", "marginRatio"]) {
        assert.match(html, new RegExp(`data-testid="prop-financial-${key}"`), `financial card ${key} must remain visible`);
    }
});

test("PROP view renders the full structure while LOADING (no observation yet)", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { providerId: "HYROTRADER" }));
    for (const section of FULL_SECTIONS) {
        assert.match(html, new RegExp(`data-testid="${section}"`), `section ${section} must remain visible while loading`);
    }
    assert.match(html, /data-testid="prop-observation-banner-loading"/);
});

test("PROP view marks historical equity as non-executable and never zero", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-financial-not-executable"/);
    assert.match(html, /実行可能資金の権威ではありません/);
    assert.match(html, /data-testid="prop-execution-authority">NONE/);
    assert.match(html, /data-testid="prop-order-authority">NONE/);
});

test("PROP view shows explicit UNAVAILABLE and historical states, never operation controls", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: fixtureStatus() }));
    assert.doesNotMatch(html, /START BOT|STOP BOT|CANCEL ORDER|CLOSE POSITION|EXECUTION ENABLE/);
    assert.match(html, /READ ONLY/);
    assert.match(html, /data-testid="prop-last-position-event-section"/);
    assert.match(html, /UNAVAILABLE/);
});

test("PROP populated historical observation renders formatted equity with currency, never a zero", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    // Phase A: display-only number formatting (thousands separator + 2 decimals).
    assert.match(html, /24,999\.83 USDT/);
    assert.match(html, /data-testid="prop-financial-equity-value">24,999\.83 USDT<\/span>/);
    assert.match(html, /data-testid="prop-observation-banner-historical"/);
    assert.doesNotMatch(html, /data-testid="prop-financial-equity-value">0<\/span>/);
    assert.match(html, /NOT LIVE/);
    // The raw full-precision value must not leak into the rendered number.
    assert.doesNotMatch(html, /24999\.834525573635/);
});

test("PROP stale observation renders an explicit stale banner", async () => {
    const { default: View } = await loadView();
    const model = savedSnapshotModel();
    model.freshness = { className: "HISTORICAL_SNAPSHOT", notLiveObservation: true, status: "STALE", ageSeconds: 9999999, stale: true };
    const html = renderToStaticMarkup(createElement(View, {
        initialStatus: buildPropAccountStatus({ providerId: "HYROTRADER", savedSnapshotModel: model }),
    }));
    assert.match(html, /data-testid="prop-observation-banner-stale"/);
    assert.match(html, /STALE OBSERVATION/);
});

test("PROP missing financial metrics render an em dash + compact UNAVAILABLE badge, never fabricated zero", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: unavailableStatus() }));
    // Phase A: primary value is an em dash, not an oversized UNAVAILABLE number.
    assert.match(html, /data-testid="prop-financial-equity-value">—<\/span>/);
    assert.match(html, /data-testid="prop-financial-equity-state">UNAVAILABLE<\/span>/);
    assert.doesNotMatch(html, /data-testid="prop-financial-equity-value">0<\/span>/);
    assert.doesNotMatch(html, /data-testid="prop-financial-equity-value">UNAVAILABLE<\/span>/);
});

test("Phase B: provider and challenge controls share one compact panel", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-account-controls"/);
    // The compact panel wraps the provider selector, account type and account rows.
    assert.match(html, /data-testid="prop-account-controls"[\s\S]*data-testid="prop-provider-selector"/);
    assert.match(html, /data-testid="prop-account-controls"[\s\S]*data-testid="prop-challenge-selector"/);
    assert.match(html, /data-testid="prop-account-controls"[\s\S]*data-testid="prop-account-select"/);
    assert.match(html, /data-testid="prop-account-type-selector"/);
    assert.match(html, /data-testid="prop-account-type-option-free_trial"/);
    assert.match(html, /data-testid="prop-account-type-option-paid_challenge"/);
});

test("Phase C: challenge status renders a grouped grid with rule violations prominent", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-rule-violations"/);
    assert.match(html, /data-testid="challenge-rule-violations">0<\/strong>/);
    assert.match(html, /data-testid="challenge-stage"/);
    assert.match(html, /data-testid="challenge-status"/);
    assert.match(html, /data-testid="challenge-current-loss"/);
    // Selected-contract reference rules are always present as a separate panel.
    assert.match(html, /data-testid="prop-contract-reference"/);
    // Free trial has no purchased-contract reference rules.
    assert.match(html, /data-testid="prop-contract-reference-unavailable"/);
});

test("Phase C/D5: identity/provenance are demoted to ACCOUNT / CHALLENGE DETAILS", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-challenge-details-toggle"/);
    assert.match(html, /ACCOUNT \/ CHALLENGE DETAILS/);
    // Identity metrics are no longer in the primary challenge grid. (The model
    // test already asserts accountIdentity="UNAVAILABLE" and observationScope
    // separated; here we confirm the primary grid no longer carries them.)
    const primaryGrid = html.split('data-testid="prop-challenge-details"')[0];
    assert.doesNotMatch(primaryGrid, /challenge-account-identity/);
    assert.doesNotMatch(primaryGrid, /challenge-observation-scope/);
});

test("Phase C/D6: challenge status is labelled as observation-time, not current", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /active（観測時点）/);
    assert.match(html, /data-testid="prop-account-header"[\s\S]*観測時点/);
});

test("Phase C: expandable ACCOUNT / CHALLENGE DETAILS holds provenance", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-challenge-details-toggle"/);
    assert.match(html, /ACCOUNT \/ CHALLENGE DETAILS/);
});

test("Phase D1: not-live observation renders NOT LIVE, never LIVE", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-context-not-live">NOT LIVE<\/span>/);
    assert.doesNotMatch(html, /data-testid="prop-context-not-live">LIVE<\/span>/);
});

test("Phase D2: observation class is HISTORICAL_SNAPSHOT, never presented as fresh", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-context-freshness">HISTORICAL_SNAPSHOT<\/span>/);
});

test("Phase B5: an unregistered account shows a concise registration prompt", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: populatedStatus() }));
    assert.match(html, /data-testid="prop-account-empty-state"/);
    assert.match(html, /PROP口座が未登録です/);
    assert.match(html, /ACCOUNT MANAGEMENT から口座を登録/);
    // The prompt is additive: the safety-critical structure is never hidden.
    assert.match(html, /data-testid="prop-runtime-authority"/);
});

test("Phase B5: a registered account suppresses the registration prompt", async () => {
    const { default: View } = await loadView();
    const base = populatedStatus();
    const withAccount = {
        ...base,
        selection: {
            ...(base.selection ?? {}),
            registeredAccounts: [{
                accountId: "acc_free_trial_001",
                label: "Free Trial A",
                phase: "FREE_TRIAL",
                program: "HYROTRADER",
                verified: false,
                historical: false,
            }],
        },
    };
    const html = renderToStaticMarkup(createElement(View, { initialStatus: withAccount }));
    assert.doesNotMatch(html, /data-testid="prop-account-empty-state"/);
    assert.match(html, /data-testid="prop-account-select-input"/);
});
