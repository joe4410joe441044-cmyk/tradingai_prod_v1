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

const operatorStub = moduleUrl("export const useHyroTrialOperator=()=>globalThis.__hyroOperator;");
const panelStub = moduleUrl("export default function HyroObservationSnapshotPanel(){return 'REAL_OBSERVATION_STUB';}");
const featureStub = (preview) => moduleUrl(`export const HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW=${preview};`);
const providerSelectionStub = moduleUrl("export const useProviderMarketSelection=()=>globalThis.__providerSelection;");
const providerSummaryStub = moduleUrl("export default function ProviderMarketSelectionSummary(){return 'PROVIDER_MARKET_SELECTION_STUB';}");
const accountSwitchStub = moduleUrl("export default function AccountSwitch(){return 'ACCOUNT_SWITCH_STUB';}");
const operationalStub = moduleUrl("export default function PropOperationalSurface(){return 'PROP_OPERATIONAL_SURFACE_STUB';}");
const navigationStub = moduleUrl("export const navigateTo=(path)=>{globalThis.__navCalls=(globalThis.__navCalls||[]).concat(path);};");
const pretradeStub = moduleUrl("export const hasHyroPretradeProjection=()=>false;export const pretradeReadItemStatuses=()=>[];export const HYRO_PRETRADE_MAX_AGE_MS=300000;");
const readModelStub = moduleUrl("export const HYRO_DASHBOARD_URL='https://example.invalid/dashboard';");

const surfaceUrl = new URL("./HyroTrialOperationSurface.jsx", import.meta.url);

async function loadSurface(preview) {
    const source = await readFile(surfaceUrl, "utf8");
    const transformed = await transformWithOxc(source, fileURLToPath(surfaceUrl));
    const code = transformed.code
        .replace('from "../../state/hyro-trial/HyroTrialOperatorContext.jsx"', `from "${operatorStub}"`)
        .replace('from "../../features/prop-accounts/hyroTrialOperatorFeature.js"', `from "${featureStub(preview)}"`)
        .replace('from "../../features/prop-accounts/hyroTrialPretradeApi.js"', `from "${pretradeStub}"`)
        .replace('from "../../features/prop-accounts/hyroTrialReadModel.js"', `from "${readModelStub}"`)
        .replace('from "../../hooks/useProviderMarketSelection.js"', `from "${providerSelectionStub}"`)
        .replace('from "../market-selection/ProviderMarketSelectionSummary.jsx"', `from "${providerSummaryStub}"`)
        .replace('from "./AccountSwitch.jsx"', `from "${accountSwitchStub}"`)
        .replace('from "./HyroObservationSnapshotPanel.jsx"', `from "${panelStub}"`)
        .replace('from "./PropOperationalSurface.jsx"', `from "${operationalStub}"`)
        .replace('from "../../utils/appNavigation.js"', `from "${navigationStub}"`)
        .replace('import "../../styles/prop-operational.css";', "")
        .replace('import "./prop-accounts.css";', "");
    const temporary = await mkdtemp(join(directory, ".hyro-surface-test-"));
    const output = join(temporary, "HyroTrialOperationSurface.mjs");
    await writeFile(output, code);
    try {
        return (await import(`${pathToFileURL(output).href}?preview=${preview}&t=${Date.now()}`)).default;
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
}

const calls = [];
function operator(overrides = {}) {
    return {
        enabled: true,
        accountMode: "HYRO",
        selectAccountMode: (mode) => calls.push(["selectAccountMode", mode]),
        connection: { state: "NOT_CHECKED", error: null },
        checkConnection: () => calls.push(["checkConnection"]),
        challengeList: { state: "IDLE", quality: "UNKNOWN", items: [], error: null },
        loadChallenges: () => calls.push(["loadChallenges"]),
        selectedChallengeId: "",
        selectedChallenge: null,
        selectChallenge: () => calls.push(["selectChallenge"]),
        selectedDraft: { strategy: "", riskPerTradePercent: "", dailyLossLimitPercent: "", maximumLossPercent: "" },
        selectedSavedSettings: null,
        updateDraft: () => calls.push(["updateDraft"]),
        saveSelectedSettings: () => calls.push(["saveSelectedSettings"]),
        readiness: { state: "BLOCKED", reasons: [] },
        simulation: { state: "STOPPED", accountName: null },
        startSimulation: () => calls.push(["startSimulation"]),
        stopSimulation: () => calls.push(["stopSimulation"]),
        actionError: null,
        counts: { externalNetworkCalls: 0, orderCalls: 0 },
        ...overrides,
    };
}

function render(Surface, { mode = "HYRO", child = "NORMAL_CHILD" } = {}) {
    globalThis.__hyroOperator = operator({ accountMode: mode });
    globalThis.__providerSelection = {
        accountContextLabel: "PROP / HyroTrader",
        providerLabel: "HyroTrader",
        status: null,
        loading: false,
        unavailable: false,
        error: null,
    };
    return renderToStaticMarkup(createElement(Surface, null, child));
}

test("PROP surface renders the operational dashboard plus the shared market selection and saved observation", async () => {
    const Surface = await loadSurface(false);
    const html = render(Surface);
    assert.match(html, /PROP OPERATIONS/);
    assert.match(html, /PROP 取引運用センター/);
    assert.match(html, /現在値ではありません/);
    assert.match(html, /PROP_OPERATIONAL_SURFACE_STUB/);
    assert.match(html, /PROVIDER_MARKET_SELECTION_STUB/);
    assert.match(html, /REAL_OBSERVATION_STUB/);
    assert.match(html, /ACCOUNT_SWITCH_STUB/);
    // Production (non-preview) must not render the synthetic sample controls.
    assert.equal(html.includes("DEVELOPMENT PREVIEW ONLY"), false);
    assert.equal(html.includes("接続を確認"), false);
    assert.equal(html.includes("設定を保存"), false);
    assert.equal(html.includes("シミュレーション START"), false);
    assert.equal(html.includes("実Hyro START"), false);
    assert.equal(html.includes("IN-MEMORY SAMPLE"), false);
});

test("sample connection, settings and START render only inside the sample simulation panel", async () => {
    const Surface = await loadSurface(true);
    const html = render(Surface);
    assert.match(html, /DEVELOPMENT PREVIEW ONLY/);
    assert.match(html, /接続を確認/);
    assert.match(html, /設定を保存/);
    assert.match(html, /シミュレーション START/);
    assert.ok(html.indexOf("DEVELOPMENT PREVIEW ONLY") < html.indexOf("接続を確認"));
    assert.match(html, /実Hyro START/);
    assert.match(html, /DISABLED/);
    assert.match(html, /IN-MEMORY SAMPLE/);
});

test("NORMAL child controls render only for the KuCoin view and are untouched", async () => {
    const Surface = await loadSurface(false);
    const normal = render(Surface, { mode: "KUCOIN", child: "NORMAL_CHILD_MARKER" });
    assert.match(normal, /NORMAL_CHILD_MARKER/);
    assert.doesNotMatch(normal, /REAL_OBSERVATION_STUB/);

    const prop = render(Surface, { mode: "HYRO", child: "NORMAL_CHILD_MARKER" });
    assert.doesNotMatch(prop, /NORMAL_CHILD_MARKER/);
});

test("account switch is display-only and the surface performs no fetch, mutation or runtime call", async () => {
    const Surface = await loadSurface(false);
    calls.length = 0;
    render(Surface);
    assert.deepEqual(calls, []);
    const source = await readFile(surfaceUrl, "utf8");
    assert.doesNotMatch(source, /fetch\s*\(|authenticatedControlRequest|WebSocket|botStart|placeOrder|cancelOrder|closePosition|\/api\//);
    assert.doesNotMatch(source, /selectAccountMode\s*\(\s*["']KUCOIN["']|selectAccountMode\s*\(\s*["']HYRO["']/);
});
