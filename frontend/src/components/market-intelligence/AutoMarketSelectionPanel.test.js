import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { transformWithOxc } from "vite";

const directory = dirname(fileURLToPath(import.meta.url));
const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;

const loadPanel = async () => {
    const source = new URL("./AutoMarketSelectionPanel.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(source, "utf8"), fileURLToPath(source));
    const temporary = await mkdtemp(join(directory, ".mi-ams-panel-test-"));
    const output = join(temporary, "AutoMarketSelectionPanel.mjs");
    const cardStub = moduleUrl("export default function Card(props){return {type:'card',props}}");
    const scopeNoticeStub = moduleUrl("export default function ScopeNotice(props){return {type:'scope-notice',props}}");
    const propUnavailableStub = moduleUrl("export default function PropUnavailable(props){return {type:'prop-unavailable',props}}");
    const providerStub = moduleUrl("export const useMarketIntelligence=()=>globalThis.__MI_AMS_CONTEXT__");
    const apiStub = moduleUrl("export const API={paperAutoReselect:()=>'/api/runtime/paper-auto/reselect'}");
    const authStub = moduleUrl("export const authenticatedControlRequest=async()=>({ok:true})");
    const modelStub = moduleUrl("export const deriveReselectBlocker=(botStatus)=>({disabled:Boolean(botStatus?.position_active),reason:botStatus?.position_active?'POSITION_OPEN':null})");
    const selectionStub = moduleUrl([
        "export const useProviderMarketSelection=(normalStatus)=>globalThis.__MI_PROVIDER_SELECTION__ || {",
        "  isProp:false, accountContextLabel:'NORMAL / KuCoin', providerLabel:'KuCoin',",
        "  loading:false, unavailable:false, error:null, dataSource:'LIVE_RUNTIME',",
        "  status:normalStatus,",
        "};",
    ].join("\n"));
    const reactStub = moduleUrl("export const useState=(initial)=>[initial,()=>{}]");
    const code = transformed.code
        .replace('from "../AutoMarketSelectionCard";', `from "${cardStub}";`)
        .replace('from "./ProviderScopeNotice";', `from "${scopeNoticeStub}";`)
        .replace('from "./PropMarketAnalysisUnavailable";', `from "${propUnavailableStub}";`)
        .replace('from "../../state/market-intelligence/MarketIntelligenceProvider.jsx";', `from "${providerStub}";`)
        .replace('from "../../api/index.js";', `from "${apiStub}";`)
        .replace('from "../../features/auth/operatorAuth.js";', `from "${authStub}";`)
        .replace('from "../../features/auto-market-selection/autoMarketSelectionModel.js";', `from "${modelStub}";`)
        .replace('from "../../hooks/useProviderMarketSelection.js";', `from "${selectionStub}";`)
        .replace('from "react";', `from "${reactStub}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=ams-panel`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const findCard = (node) => {
    if (!node || typeof node !== "object") return null;
    if (node.type === "card" || node.type?.name === "Card") return node;
    const children = node.props?.children;
    const list = Array.isArray(children) ? children : [children];
    for (const child of list) {
        const found = findCard(child);
        if (found) return found;
    }
    return null;
};

// Walk the rendered tree for one stubbed element type (function or literal).
const findNode = (node, type, name) => {
    if (!node || typeof node !== "object") return null;
    if (node.type === type || (name && node.type?.name === name)) return node;
    const children = node.props?.children;
    const list = Array.isArray(children) ? children : [children];
    for (const child of list) {
        const found = findNode(child, type, name);
        if (found) return found;
    }
    return null;
};

test("MI AUTO card receives authoritative status without a symbol fallback", async () => {
    const { default: Panel } = await loadPanel();
    try {
        const status = {
            selectionMode: "AUTO",
            activeSymbol: "ETHUSDT",
            requestedSymbol: "XRPUSDTM",
            autoRuntime: { runtimeState: "READY", status: "COMPLETED" },
        };
        globalThis.__MI_AMS_CONTEXT__ = { autoMarketSelectionStatus: status, botStatus: {} };
        const card = findCard(Panel());
        assert.ok(card);
        assert.equal(card.props.status, status);
        assert.equal(card.props.status.activeSymbol, "ETHUSDT");
        assert.equal(card.props.status.requestedSymbol, "XRPUSDTM");
        assert.equal(card.props.collapsible, true);
        assert.equal(card.props.accountContextLabel, "NORMAL / KuCoin");
        assert.equal(card.props.reselectDisabled, false);
        assert.equal(card.props.reselectReason, null);
        assert.equal(typeof card.props.onReselect, "function");

        globalThis.__MI_AMS_CONTEXT__ = {
            autoMarketSelectionStatus: status,
            botStatus: { position_active: true },
        };
        const blocked = findCard(Panel());
        assert.equal(blocked.props.reselectDisabled, true);
        assert.equal(blocked.props.reselectReason, "POSITION_OPEN");
    } finally {
        delete globalThis.__MI_AMS_CONTEXT__;
        delete globalThis.__MI_PROVIDER_SELECTION__;
    }
});

test("MI AUTO card switches to the PROP saved-snapshot selection and disables unsupported actions", async () => {
    const { default: Panel } = await loadPanel();
    try {
        const propStatus = {
            selectionMode: "UNAVAILABLE",
            providerSelection: { provider: "HYROTRADER", status: "NO_EXECUTABLE_SYMBOL" },
        };
        globalThis.__MI_AMS_CONTEXT__ = {
            autoMarketSelectionStatus: { activeSymbol: "ETHUSDT" },
            botStatus: {},
        };
        globalThis.__MI_PROVIDER_SELECTION__ = {
            isProp: true,
            accountContextLabel: "PROP / HyroTrader",
            providerLabel: "HyroTrader",
            loading: false,
            unavailable: false,
            error: null,
            dataSource: "SAVED_SNAPSHOT",
            status: propStatus,
        };
        const card = findCard(Panel());
        assert.ok(card);
        assert.equal(card.props.status, propStatus);
        assert.equal(card.props.status.activeSymbol, undefined);
        assert.equal(card.props.accountContextLabel, "PROP / HyroTrader");
        assert.equal(card.props.reselectDisabled, true);
        assert.equal(card.props.reselectReason, "PROP_HISTORICAL_READ_ONLY");
        assert.equal(card.props.reselectBusy, false);

        // R1-03/R1-10/R1-11: the scope and market-evidence notices describe the
        // SAME resolved context as the card — not a second, static assumption.
        const scopeNotice = findNode(Panel(), "scope-notice", "ScopeNotice");
        assert.ok(scopeNotice, "PROP renders the provider scope notice");
        assert.equal(scopeNotice.props.providerLabel, "HyroTrader");
        assert.equal(scopeNotice.props.accountContextLabel, "PROP / HyroTrader");
        const propNotice = findNode(Panel(), "prop-unavailable", "PropUnavailable");
        assert.ok(propNotice, "PROP keeps the market-evidence notice");
        assert.equal(propNotice.props.providerLabel, "HyroTrader");
        assert.equal(propNotice.props.orderAuthority, false);
        assert.ok(["UNAVAILABLE", "UNKNOWN"].includes(propNotice.props.officialUniverseStatus));
    } finally {
        delete globalThis.__MI_AMS_CONTEXT__;
        delete globalThis.__MI_PROVIDER_SELECTION__;
    }
});
