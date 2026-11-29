import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { transformWithOxc } from "vite";

const directory = dirname(fileURLToPath(import.meta.url));
const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;
const loadApp = async () => {
    const source = new URL("./App.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(source, "utf8"), fileURLToPath(source));
    const temporary = await mkdtemp(join(directory, ".app-integration-test-"));
    const output = join(temporary, "App.mjs");
    const reactStub = moduleUrl("export const useEffect=(callback)=>callback();export const useState=(initializer)=>{if(globalThis.__appState===undefined)globalThis.__appState=typeof initializer==='function'?initializer():initializer;return[globalThis.__appState,(value)=>{globalThis.__appState=typeof value==='function'?value(globalThis.__appState):value}]}");
    const navigationStub = moduleUrl("export default (props)=>({type:'nav',props:{...props,children:'NAVIGATION'}})");
    const accountStatusStub = moduleUrl("export default()=>({type:'main',props:{children:'ACCOUNT STATUS PAGE'}})");
    const advisorStub = moduleUrl("export default()=>({type:'main',props:{children:'AI ADVISOR PAGE'}})");
    const dashboardStub = moduleUrl("export default()=>({type:'main',props:{children:'DASHBOARD PAGE'}})");
    const marketStub = moduleUrl("export default()=>({type:'main',props:{children:'MARKET INTELLIGENCE PAGE'}})");
    const moneyManagementStub = moduleUrl("export default()=>({type:'main',props:{children:'MONEY MANAGEMENT PAGE'}})");
    const marketRecorderStub = moduleUrl("export default()=>({type:'main',props:{children:'MARKET RECORDER PAGE'}})");
    const supervisorStub = moduleUrl("export default()=>({type:'main',props:{children:'SUPERVISOR PAGE'}})");
    const propDemoStub = moduleUrl("export default()=>({type:'main',props:{children:'PROP ISOLATED DEMO PAGE'}})");
    const propFeatureStub = moduleUrl("export const PROP_ISOLATED_DEMO_ENABLED=false;export const PROP_ISOLATED_DEMO_PATH='/prop-isolated-demo';");
    const dashboardMarketProviderStub = moduleUrl(
        "export const DashboardMarketContextProvider=({children})=>children",
    );
    const hyroProviderStub = moduleUrl("export const HyroTrialOperatorProvider=({children})=>children;");
    const hyroFeatureStub = moduleUrl("export const HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW=false;");
    const runtimeStub = moduleUrl(
        "export const startWebSocketRuntime=()=>{globalThis.__wsStarts=(globalThis.__wsStarts||0)+1};"
        + "export const stopWebSocketRuntime=()=>{globalThis.__wsStops=(globalThis.__wsStops||0)+1};",
    );
    const code = transformed.code.replace('from "react";', `from "${reactStub}";`)
        .replace('from "./components/AppNavigation";', `from "${navigationStub}";`)
        .replace('from "./pages/TradeHistoryPage";', `from "${moduleUrl("export default()=>({type:'main',props:{children:'TRADE HISTORY PAGE'}})")}";`)
        .replace('from "./pages/ParameterSettingsPage";', `from "${moduleUrl("export default()=>({type:'main',props:{children:'PARAMETER SETTINGS PAGE'}})")}";`)
        .replace('from "./pages/PropIsolatedDemoPage";', `from "${propDemoStub}";`)
        .replace('from "./features/prop-accounts/propIsolatedDemoFeature.js";', `from "${propFeatureStub}";`)
        .replace('from "./appRouteModel.js";', `from "${new URL("./appRouteModel.js", import.meta.url).href}";`)
        .replace('from "./pages/AccountStatusPage";', `from "${accountStatusStub}";`)
        .replace('from "./pages/AIAdvisorPage";', `from "${advisorStub}";`)
        .replace('from "./pages/Dashboard";', `from "${dashboardStub}";`)
        .replace('from "./pages/MarketIntelligencePage";', `from "${marketStub}";`)
        .replace('from "./pages/MoneyManagementPage";', `from "${moneyManagementStub}";`)
        .replace('from "./pages/MarketRecorderPage";', `from "${marketRecorderStub}";`)
        .replace('from "./pages/SupervisorPage";', `from "${supervisorStub}";`)
        .replace('from "./state/dashboard-market/DashboardMarketContext";', `from "${dashboardMarketProviderStub}";`)
        .replace('from "./state/hyro-trial/HyroTrialOperatorContext.jsx";', `from "${hyroProviderStub}";`)
        .replace('from "./features/prop-accounts/hyroTrialOperatorFeature.js";', `from "${hyroFeatureStub}";`)
        .replace('from "./runtime/websocketRuntime";', `from "${runtimeStub}";`)
        .replace('import "./App.css";', "");
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?path=${encodeURIComponent(globalThis.window.location.pathname)}`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};
const textOf = (node) => {
    if (node == null) return "";
    if (Array.isArray(node)) return node.map(textOf).join(" ");
    if (typeof node !== "object") return String(node);
    if (typeof node.type === "function") return textOf(node.type(node.props));
    return textOf(node.props?.children);
};

test("App selects each primary page and preserves unknown-path fallback", async () => {
    globalThis.__wsStarts = 0;
    globalThis.__wsStops = 0;
    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/" } };
    let module = await loadApp();
    let text = textOf(module.default());
    assert.match(text, /DASHBOARD PAGE/);
    assert.doesNotMatch(text, /MARKET INTELLIGENCE PAGE/);

    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/market-intelligence" } };
    module = await loadApp();
    text = textOf(module.default());
    assert.match(text, /MARKET INTELLIGENCE PAGE/);

    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/ai-advisor" } };
    module = await loadApp();
    text = textOf(module.default());
    assert.match(text, /AI ADVISOR PAGE/);
    assert.equal(globalThis.__wsStarts, 2);
    assert.equal(globalThis.__wsStops, 1);

    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/money-management" } };
    module = await loadApp();
    text = textOf(module.default());
    assert.match(text, /MONEY MANAGEMENT PAGE/);
    assert.equal(globalThis.__wsStarts, 3);

    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/supervisor" } };
    module = await loadApp();
    text = textOf(module.default());
    assert.match(text, /SUPERVISOR PAGE/);

    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/account-status" } };
    module = await loadApp();
    text = textOf(module.default());
    assert.match(text, /ACCOUNT STATUS PAGE/);

    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/unknown" } };
    module = await loadApp();
    text = textOf(module.default());
    assert.match(text, /DASHBOARD PAGE/);
});

test("AI Advisor route explicitly stops the global trading WebSocket", async () => {
    const source = await readFile(new URL("./App.jsx", import.meta.url), "utf8");
    const runtimeSource = await readFile(
        new URL("./runtime/websocketRuntime.js", import.meta.url),
        "utf8",
    );

    assert.match(source, /runtimeSuppressed = HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW/);
    assert.match(source, /\|\| currentPath === AI_ADVISOR_PATH/);
    assert.match(source, /currentPath === PROP_ISOLATED_DEMO_PATH/);
    assert.match(source, /stopWebSocketRuntime\(\)/);
    assert.match(runtimeSource, /runtimeStopped = true/);
    assert.match(runtimeSource, /if \(!runtimeStopped && !intentionallyClosed\)/);
});

test("PROP route is default OFF and resolves only with the explicit flag", async () => {
    globalThis.__appState = undefined;
    globalThis.window = { location: { pathname: "/" } };
    await loadApp();
    const { resolveAppPath } = await import("./appRouteModel.js");
    assert.equal(resolveAppPath("/prop-isolated-demo"), "/");
    assert.equal(resolveAppPath("/prop-isolated-demo", true), "/prop-isolated-demo");
});

 test("App mounts independent Trade History", async () => {
 globalThis.__appState=undefined; globalThis.window={location:{pathname:"/trade-history"}};
 const module=await loadApp(); assert.match(textOf(module.default()),/TRADE HISTORY PAGE/);
 });
