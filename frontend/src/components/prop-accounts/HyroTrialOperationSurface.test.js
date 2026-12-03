import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import test from "node:test";
import { pathToFileURL } from "node:url";

const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;
const reactUrl = import.meta.resolve("react");
const jsxRuntimeUrl = import.meta.resolve("react/jsx-runtime");
const reactDomServerUrl = import.meta.resolve("react-dom/server");
const { createElement } = await import(reactUrl);
const { renderToStaticMarkup } = await import(reactDomServerUrl);

const operatorStub = moduleUrl([
    "export const useHyroTrialOperator=()=>globalThis.__hyroOperator;",
].join(""));
const panelStub = moduleUrl([
    "export default function HyroObservationSnapshotPanel(){",
    "return 'REAL_OBSERVATION_STUB';",
    "}",
].join(""));
const featureStub = (preview) => moduleUrl([
    `export const HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW=${preview};`,
].join(""));

const surfaceUrl = new URL("./HyroTrialOperationSurface.jsx", import.meta.url);

async function loadSurface(preview) {
    const dependencyRoot = globalThis.process.env.TRADINGAI_FRONTEND_NODE_MODULES;
    assert.ok(dependencyRoot, "TRADINGAI_FRONTEND_NODE_MODULES is required for JSX transformation");
    const vite = await import(pathToFileURL(join(dependencyRoot, "vite/dist/node/index.js")).href);
    const source = await readFile(surfaceUrl, "utf8");
    const transformed = await vite.transformWithOxc(source, surfaceUrl.pathname);
    const code = transformed.code
        .replace(/from\s+["']react\/jsx-runtime["']/g, `from "${jsxRuntimeUrl}"`)
        .replace(/from\s+["']react["']/g, `from "${reactUrl}"`)
        .replace('from "../../state/hyro-trial/HyroTrialOperatorContext.jsx"', `from "${operatorStub}"`)
        .replace('from "../../features/prop-accounts/hyroTrialOperatorFeature.js"', `from "${featureStub(preview)}"`)
        .replace('from "./HyroObservationSnapshotPanel.jsx"', `from "${panelStub}"`)
        .replace('import "./prop-accounts.css";', "");
    const temporary = await mkdtemp("/tmp/cc-hyro-surface-test-");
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
    return renderToStaticMarkup(createElement(Surface, null, child));
}

test("production PROP view uses the page title and keeps real observation separate from sample controls", async () => {
    const Surface = await loadSurface(false);
    const html = render(Surface);
    assert.match(html, /HyroTrader \/ PROP口座/);
    assert.match(html, /公式取得済み・保存観測/);
    assert.match(html, /REAL_OBSERVATION_STUB/);
    assert.match(html, /共通ヘッダー/);
    assert.match(html, /保存済み観測の再読込（GET）のみ/);
    assert.doesNotMatch(html, /架空データ専用/);
    assert.doesNotMatch(html, /FEATURE-GATED/);
    assert.doesNotMatch(html, /DEVELOPMENT PREVIEW ONLY/);
    assert.doesNotMatch(html, /接続を確認/);
    assert.doesNotMatch(html, /チャレンジ選択/);
    assert.doesNotMatch(html, /設定を保存/);
    assert.doesNotMatch(html, /シミュレーション START/);
    assert.equal(html.includes("hyro-sample-preview"), false);
});

test("sample connection, settings and START only render in the explicit isolated preview entry", async () => {
    const Surface = await loadSurface(true);
    const html = render(Surface);
    assert.match(html, /DEVELOPMENT PREVIEW ONLY/);
    assert.match(html, /本番通常表示ではありません/);
    assert.match(html, /接続を確認/);
    assert.match(html, /設定を保存/);
    assert.match(html, /シミュレーション START/);
    assert.ok(html.indexOf("REAL_OBSERVATION_STUB") < html.indexOf("DEVELOPMENT PREVIEW ONLY"));
});

test("NORMAL child controls render only for the KuCoin view and are untouched", async () => {
    const Surface = await loadSurface(false);
    const normal = render(Surface, { mode: "KUCOIN", child: "NORMAL_CHILD_MARKER" });
    assert.match(normal, /NORMAL_CHILD_MARKER/);
    assert.doesNotMatch(normal, /REAL_OBSERVATION_STUB/);
    assert.match(normal, /通常口座 — KuCoin/);
    assert.match(normal, /PROP口座 — HyroTrader/);

    const prop = render(Surface, { mode: "HYRO", child: "NORMAL_CHILD_MARKER" });
    assert.doesNotMatch(prop, /NORMAL_CHILD_MARKER/);
});

test("account switch is display-only and the surface performs no fetch, mutation or runtime call", async () => {
    const Surface = await loadSurface(false);
    calls.length = 0;
    render(Surface);
    assert.deepEqual(calls, []);
    const source = await readFile(surfaceUrl, "utf8");
    assert.equal((source.match(/selectAccountMode\(/g) || []).length, 2);
    assert.doesNotMatch(source, /fetch\s*\(|authenticatedControlRequest|WebSocket|botStart|placeOrder|cancelOrder|closePosition|\/api\//);
    assert.match(source, /稼働先・注文権限・BOT設定は変更しません/);
});
