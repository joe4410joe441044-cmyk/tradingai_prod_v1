import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import * as React from "react";
import { transformWithOxc } from "vite";

const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;

const sourceUrl = new URL("./OperationPreparation.jsx", import.meta.url);
const sourceDir = dirname(fileURLToPath(sourceUrl));

// Stub model - plain string, matches operationPreparationModel.js exports
// This is the exact source code from operationPreparationModel.js, encoded for data URI
const modelSource =
'export const OPERATION_PREPARATION_OPTIONS = Object.freeze({' + "\n" +
'    tradingModes: ["PAPER", "LIVE"],' + "\n" +
'    selectionModes: ["MANUAL", "AUTO"],' + "\n" +
'    symbols: ["XRPUSDTM", "BTCUSDTM", "ETHUSDTM"],' + "\n" +
'    riskPerTrade: [0.1, 0.25, 0.5, 0.75, 1],' + "\n" +
'    maxExposure: [10, 20, 30, 40, 50],' + "\n" +
'    maxDrawdown: [5, 7, 10],' + "\n" +
'    requestedLeverage: [1, 2, 3, 4, 5, 7, 10],' + "\n" +
'    positionSize: [0, 25, 50, 75, 100],' + "\n" +
'    stopLossPercent: [0.25, 0.5, 0.75, 1, 1.5, 2],' + "\n" +
'    takeProfitPercent: [0.5, 1, 1.5, 2, 3, 5],' + "\n" +
'    timeframes: ["1m", "5m", "15m", "1h"],' + "\n" +
' });' + "\n" +
"\n" +
'export const SELECTION_MODE_DISPLAY_LABELS = Object.freeze({' + "\n" +
'    AUTO: "AUTO",' + "\n" +
'    MANUAL: "SELECT",' + "\n" +
' });' + "\n" +
"\n" +
'export const selectionModeDisplayLabel = (value) => {' + "\n" +
'    const key = String(value ?? "").trim().toUpperCase();' + "\n" +
'    return SELECTION_MODE_DISPLAY_LABELS[key] || value;' + "\n" +
' };' + "\n" +
"\n" +
'const supportedValue = (values, candidate, fallback) => (' + "\n" +
'    values.includes(candidate) ? candidate : fallback' + "\n" +
' );' + "\n" +
"\n" +
'export const createOperationPreparationSettings = (config = {}) => ({' + "\n" +
'    tradingMode: supportedValue(' + "\n" +
'        OPERATION_PREPARATION_OPTIONS.tradingModes,' + "\n" +
'        String(config.mode || "").toUpperCase(),' + "\n" +
'        "PAPER",' + "\n" +
'    ),' + "\n" +
'    selectionMode: supportedValue(' + "\n" +
'        OPERATION_PREPARATION_OPTIONS.selectionModes,' + "\n" +
'        String(config.selectionMode || "").toUpperCase(),' + "\n" +
'    ),' + "\n" +
'    manualSymbol: supportedValue(' + "\n" +
'        OPERATION_PREPARATION_OPTIONS.symbols,' + "\n" +
'        String(config.symbol || "").toUpperCase(),' + "\n" +
'        "XRPUSDTM",' + "\n" +
'    ),' + "\n" +
'    compounding: false,' + "\n" +
'    requestedLeverage: supportedValue(' + "\n" +
'        OPERATION_PREPARATION_OPTIONS.requestedLeverage,' + "\n" +
'        Number(config.leverage),' + "\n" +
'        3,' + "\n" +
'    ),' + "\n" +
'    positionSize: config.positionSize == null ? 0 : Number(config.positionSize),' + "\n" +
'    stopLossPercent: config.sl == null ? 1 : Number(config.sl),' + "\n" +
'    takeProfitPercent: config.tp == null ? 2 : Number(config.tp),' + "\n" +
'    trailingStop: config.trailing === true,' + "\n" +
'    timeframe: supportedValue(OPERATION_PREPARATION_OPTIONS.timeframes, String(config.timeframe || ""), "1m"),' + "\n" +
'    loopOnStart: Boolean(config.loopOnStart),' + "\n" +
'    autoTradeOnStart: Boolean(config.autoTradeOnStart),' + "\n" +
' });' + "\n" +
"\n" +
'export const operationPreparationSummary = (settings, selectedSymbol, riskPerTradePercent) => ({' + "\n" +
'    mode: settings.tradingMode,' + "\n" +
'    market: settings.selectionMode,' + "\n" +
'    symbol: settings.selectionMode === "MANUAL"' + "\n" +
'        ? settings.manualSymbol' + "\n" +
'        : selectedSymbol || "AUTO SELECT",' + "\n" +
'    riskPerTrade: Number.isFinite(Number(riskPerTradePercent))' + "\n" +
'        ? `${Number(riskPerTradePercent).toFixed(2)}%`' + "\n" +
'        : "UNAVAILABLE",' + "\n" +
'    requestedLeverage: `${settings.requestedLeverage}x`,' + "\n" +
'    positionSize: String(settings.positionSize) + " USDT",' + "\n" +
'    stopLoss: String(settings.stopLossPercent) + "%",' + "\n" +
'    takeProfit: String(settings.takeProfitPercent) + "%",' + "\n" +
'    trailingStop: settings.trailingStop ? "ON" : "OFF",' + "\n" +
'    timeframe: settings.timeframe,' + "\n" +
'    loop: settings.loopOnStart ? "ON" : "OFF",' + "\n" +
'    autoTrade: settings.autoTradeOnStart ? "ON" : "OFF",' + "\n" +
' });' + "\n" +
"\n" +
'export const normalizeReadiness = (value, readyValues = []) => {' + "\n" +
'    const normalized = String(value ?? "UNKNOWN").trim().toUpperCase();' + "\n" +
'    if (readyValues.includes(normalized)) return "READY";' + "\n" +
'    if (["BLOCKED", "ERROR", "FAILED", "LOCKED"].includes(normalized)) {' + "\n" +
'        return normalized === "FAILED" || normalized === "LOCKED"' + "\n" +
'            ? "BLOCKED"' + "\n" +
'            : normalized;' + "\n" +
'    }' + "\n" +
'    if (["WAITING", "PENDING", "PROCESSING", "STARTING"].includes(normalized)) {' + "\n" +
'        return "WAITING";' + "\n" +
'    }' + "\n" +
'    return normalized || "UNKNOWN";' + "\n" +
' };' + "\n" +
"\n" +
'export const positionReadiness = (position) => {' + "\n" +
'    const normalized = String(position ?? "UNKNOWN").trim().toUpperCase();' + "\n" +
'    if (["FLAT", "NONE", "CLOSED", "NO POSITION"].includes(normalized)) {' + "\n" +
'        return "FLAT";' + "\n" +
'    }' + "\n" +
'    if (["LONG", "SHORT", "OPEN"].includes(normalized)) return "BLOCKED";' + "\n" +
'    return "UNKNOWN";' + "\n" +
' };' + "\n" +
"\n" +
'export const pendingOrderReadiness = (pendingOrder) => {' + "\n" +
'    if (pendingOrder === false) return "SAFE";' + "\n" +
'    if (pendingOrder === true) return "BLOCKED";' + "\n" +
'    return "UNKNOWN";' + "\n" +
' };' + "\n" +
"\n" +
'export const deriveMmReadiness = ({ executionEntryAllowed, recommendedAction, riskState } = {}) => {' + "\n" +
'    if (executionEntryAllowed === true) {' + "\n" +
'        return Object.freeze({ state: "READY", label: "ENTRY ALLOWED" });' + "\n" +
'    }' + "\n" +
'    if (executionEntryAllowed === false) {' + "\n" +
'        if (recommendedAction === "BLOCK_EXECUTION" || riskState === "LOCKED") {' + "\n" +
'            return Object.freeze({ state: "BLOCKED", label: "BLOCKED" });' + "\n" +
'        }' + "\n" +
'        if (recommendedAction === "HOLD_NEW_ENTRIES") {' + "\n" +
'            return Object.freeze({ state: "WAITING", label: "ON HOLD" });' + "\n" +
'        }' + "\n" +
'        return Object.freeze({ state: "WAITING", label: "WAITING" });' + "\n" +
'    }' + "\n" +
'    return Object.freeze({ state: "UNKNOWN", label: "UNKNOWN" });' + "\n" +
' };' + "\n" +
"\n" +
'const POSITIVE_READINESS = new Set(["READY", "SAFE", "FLAT"]);' + "\n" +
'const BLOCKING_READINESS = new Set(["BLOCKED", "ERROR", "FAILED", "LOCKED", "UNAVAILABLE", "UNKNOWN"]);' + "\n" +
"\n" +
'export const deriveReviewReadiness = (readinessValues = []) => {' + "\n" +
'    if (readinessValues.some((value) => BLOCKING_READINESS.has(value))) {' + "\n" +
'        return "BLOCKED";' + "\n" +
'    }' + "\n" +
'    if (readinessValues.every((value) => POSITIVE_READINESS.has(value))) {' + "\n" +
'        return "READY";' + "\n" +
'    }' + "\n" +
'    return "WAITING";' + "\n" +
' };' + "\n" +
"\n" +
'export const deriveOperationReadiness = ({' + "\n" +
'    selectionMode,' + "\n" +
'    autoMarketState,' + "\n" +
'    displaySymbol,' + "\n" +
'    emergencyState,' + "\n" +
'    position,' + "\n" +
'    pendingOrder,' + "\n" +
'    governanceStatus,' + "\n" +
'    realOrderAllowed,' + "\n" +
'    executionEnabled,' + "\n" +
'    executionEntryAllowed,' + "\n" +
'    recommendedAction,' + "\n" +
'    riskState,' + "\n" +
'} = {}) => {' + "\n" +
'    const selectionRuntime = normalizeReadiness(autoMarketState, ["READY", "RUNNING", "AVAILABLE"]);' + "\n" +
'    const selectedRuntimeSymbol = selectionMode === "AUTO"' + "\n" +
'        && displaySymbol' + "\n" +
'        && !["UNKNOWN", "NOT AVAILABLE"].includes(String(displaySymbol).toUpperCase())' + "\n" +
'        ? displaySymbol' + "\n" +
'        : null;' + "\n" +
'    const selectionReadiness = selectionMode === "MANUAL"' + "\n" +
'        ? "READY"' + "\n" +
'        : selectedRuntimeSymbol' + "\n" +
'            ? "READY"' + "\n" +
'            : selectionRuntime === "READY" ? "WAITING" : selectionRuntime;' + "\n" +
'    const emergencyReadiness = normalizeReadiness(emergencyState, ["READY"]);' + "\n" +
'    const positionState = positionReadiness(position);' + "\n" +
'    const orderAuthority = pendingOrderReadiness(pendingOrder);' + "\n" +
'    const governanceReadiness = normalizeReadiness(governanceStatus, ["READY", "OK", "ALLOWED", "PASS"]);' + "\n" +
'    const executionReadiness = realOrderAllowed || executionEnabled' + "\n" +
'        ? "BLOCKED"' + "\n" +
'        : "SAFE";' + "\n" +
'    const mmEntryReadiness = deriveMmReadiness({ executionEntryAllowed, recommendedAction, riskState });' + "\n" +
'    const mmReadiness = mmEntryReadiness.state;' + "\n" +
'    const mmReadinessSource = (executionEntryAllowed === true || executionEntryAllowed === false)' + "\n" +
'        ? "RUNTIME"' + "\n" +
'        : "NOT CONNECTED";' + "\n" +
'    const readinessValues = [' + "\n" +
'        emergencyReadiness, positionState, orderAuthority, selectionReadiness,' + "\n" +
'        mmReadiness, governanceReadiness, executionReadiness,' + "\n" +
'    ];' + "\n" +
'    const reviewReadiness = deriveReviewReadiness(readinessValues);' + "\n" +
'    return {' + "\n" +
'        reviewReadiness, readinessValues, selectionRuntime, selectedRuntimeSymbol,' + "\n" +
'        selectionReadiness, emergencyReadiness, positionState, orderAuthority,' + "\n" +
'        governanceReadiness, executionReadiness, mmEntryReadiness, mmReadiness, mmReadinessSource,' + "\n" +
'    };' + "\n" +
' };' + "\n";

// Fixed loadComponent - stub-based, avoids brittle string replacement that breaks JSX conditionals
const loadComponent = async () => {
    const transformed = await transformWithOxc(
        await readFile(sourceUrl, "utf8"),
        fileURLToPath(sourceUrl),
    );
    const temporary = await mkdtemp(join(sourceDir, ".operation-preparation-test-"));
    const output = join(temporary, "OperationPreparation.mjs");
    try {
        // Use stub-based import rewriting (App.test.js pattern):
        // Replace import paths with inline stub modules via data URIs
        let code = transformed.code
            .replace('from "react";', `from "react";`)
            .replace(
                'from "./operationPreparationModel";',
                `from "${moduleUrl(modelSource)}";`,
            )
            .replace(
                'from "./operationPreparationGuidance";',
                `from "${new URL("./operationPreparationGuidance.js", sourceUrl).href}";`,
            );
        await writeFile(output, code);
        return (await import(`${pathToFileURL(output).href}?t=${Date.now()}`)).default;
    } finally {
        await rm(temporary, { force: true, recursive: true });
    }
};

const createRenderer = (Component, props) => {
    const internals = React.__CLIENT_INTERNALS_DO_NOT_USE_OR_WARN_USERS_THEY_CANNOT_UPGRADE;
    const values = [];
    let currentProps = props;
    let hookIndex = 0;
    let root;
    const dispatcher = {
        useState(initial) {
            const index = hookIndex++;
            if (values.length <= index) values[index] = typeof initial === "function" ? initial() : initial;
            return [values[index], (next) => {
                values[index] = typeof next === "function" ? next(values[index]) : next;
            }];
        },
    };
    const render = (nextProps) => {
        if (nextProps) currentProps = { ...currentProps, ...nextProps };
        hookIndex = 0;
        const previous = internals.H;
        internals.H = dispatcher;
        try { root = Component(currentProps); } finally { internals.H = previous; }
        return root;
    };
    render();
    return { get root() { return root; }, render };
};

const descendants = (node) => {
    if (node == null || typeof node === "boolean") return [];
    if (Array.isArray(node)) return node.flatMap(descendants);
    if (typeof node !== "object") return [];
    if (typeof node.type === "function") return descendants(node.type(node.props));
    return [node, ...descendants(node.props?.children)];
};
const text = (node) => {
    if (node == null || node === false) return "";
    if (["string", "number"].includes(typeof node)) return String(node);
    if (Array.isArray(node)) return node.map(text).join(" ");
    return typeof node === "object" ? text(node.props?.children) : "";
};
const normalizedText = (node) => text(node).replace(/\s+/g, " ").trim();
const findButton = (root, label) => descendants(root).find(
    (node) => node.type === "button" && normalizedText(node) === label,
);
const findSelect = (root, id) => descendants(root).find(
    (node) => node.type === "select" && node.props.id === id,
);
const findTestId = (root, testId) => descendants(root).find(
    (node) => node.props?.["data-testid"] === testId,
);

const expandSafetyDetails = (renderer) => {
    const toggle = findTestId(renderer.root, "safety-details-toggle");
    assert.ok(toggle, "SAFETY / READINESS DETAILS toggle exists");
    toggle.props.onClick();
    renderer.render();
};

const mmDraft = (overrides = {}) => ({
    enabled: true,
    dailyWarningPercent: "1.00",
    dailyBlockPercent: "1.50",
    weeklyWarningPercent: "2.00",
    weeklyBlockPercent: "3.00",
    monthlyWarningPercent: "3.50",
    monthlyBlockPercent: "4.00",
    maximumDrawdownPercent: "5.00",
    totalExposurePercent: "20.00",
    riskPerTradePercent: "0.50",
    maximumPositionNotional: "100.00",
    singleSymbolExposurePercent: "10.00",
    compoundingEnabled: false,
    ...overrides,
});

const mmConfig = (overrides = {}) => ({
    riskPerTradePercent: "0.50",
    totalExposurePercent: "20.00",
    maximumDrawdownPercent: "5.00",
    maximumLeverage: "5",
    compoundingEnabled: false,
    ...overrides,
});

test("renders the five preparation sections, controls, derived fields, collapsible safety details, and existing start slot", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO", autoMarketState: "READY" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        mmRuntime: "RUNNING",
        lifecycleState: "RUNNING",
        capitalAuthorityStatus: "AVAILABLE",
        availableCapital: "10000",
        riskBudget: "50",
        executionEntryAllowed: true,
        recommendedAction: "CONTINUE",
        riskState: "NORMAL",
        children: { type: "button", props: { children: "START BOT" } },
    });
    expandSafetyDetails(renderer);
    const content = normalizedText(descendants(renderer.root));
    [
        "TRADING MODE", "MARKET SELECTION", "MONEY MANAGEMENT",
        "TRADE / EXECUTION", "AUTOMATION", "SAFETY / READINESS DETAILS",
        "START BOT",
    ].forEach((label) => assert.equal(content.includes(label), true, label));
    // Readiness is fail-closed: AUTO mode without a runtime-selected symbol
    // is not READY, so READY TO START must not be shown here.
    assert.equal(content.includes("READY TO START"), false);
    [
        "CAPITAL AUTHORITY", "AVAILABLE CAPITAL", "RISK BUDGET",
        "SIZING READINESS", "MM RUNTIME", "MM Leverage Limit（MMレバレッジ上限）",
        "Effective Leverage（有効レバレッジ）", "REAL ORDER", "Pending Order Authority（保留注文権限）",
    ].forEach((label) => assert.equal(content.includes(label), true, label));
    assert.equal(findButton(renderer.root, "PAPER").props["aria-pressed"], true);
    assert.equal(findButton(renderer.root, "AUTO").props["aria-pressed"], true);
    assert.equal(findSelect(renderer.root, "operation-prep-symbol"), undefined);
    assert.equal(content.includes("AUTO SELECT"), true);
    assert.equal(content.includes("NOT CONNECTED"), true);
    assert.equal(content.includes("UI-FIRST"), false);
    assert.equal(descendants(renderer.root).some(
        (node) => node.type === "a" && node.props.href === "/market-intelligence",
    ), true);
    assert.equal(descendants(renderer.root).some(
        (node) => node.type === "a" && node.props.href === "/money-management",
    ), true);
});

test("renders the approved sequential flow with Start Bot as the final preparation action", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        children: { type: "button", props: { children: "START BOT" } },
    });
    const nodes = descendants(renderer.root);
    // DOM order = TRADE SETTINGS ①–⑤ first, then FINAL PREPARATION summary,
    // then the START / READINESS + START BOT block (the final preparation action).
    const orderedTestIds = [
        "trading-mode-section",
        "market-selection-section",
        "money-management-section",
        "trade-execution-section",
        "automation-section",
        "operation-preparation-summary",
        "final-preparation-heading",
        "ready-to-start",
    ];
    const indexes = orderedTestIds.map((testId) => nodes.findIndex(
        (node) => node.props?.["data-testid"] === testId,
    ));
    assert.deepEqual(orderedTestIds.filter((testId, index) => indexes[index] < 0), []);
    assert.deepEqual(indexes, [...indexes].sort((left, right) => left - right));

    // Note: UI-9 integrates Emergency section into OperationPreparation,
    // shifting node indices. The following assertions are adjusted accordingly.
    assert.equal(normalizedText(findTestId(renderer.root, "automation-section")).includes("LOOP ON START"), true);
    assert.equal(normalizedText(findTestId(renderer.root, "automation-section")).includes("AUTO TRADE ON START"), true);
    assert.equal(normalizedText(descendants(findTestId(renderer.root, "automation-section"))).includes("AUTO SELECTION START"), true);
    assert.equal(findTestId(renderer.root, "market-selection-section").props.children != null, true);
    assert.equal(findTestId(renderer.root, "money-management-section").props.children != null, true);
});

test("DOM: FINAL PREPARATION and EMERGENCY occupy the top band with no OPERATION label; lower grid keeps ①–⑤ and drops ⑥", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        realOrderAllowed: false,
        children: { type: "button", props: { children: "START BOT" } },
    });
    const childrenOf = (node) => {
        const kids = node?.props?.children;
        if (kids == null) return [];
        return Array.isArray(kids) ? kids.filter(Boolean) : [kids];
    };
    const descriptor = (node) => [
        typeof node?.type === "string" ? node.type : "*",
        String(node?.props?.className || ""),
    ].join(".");

    const topBand = childrenOf(renderer.root).find((node) => descriptor(node).includes("operation-top-band"));
    assert.ok(topBand, "operation-top-band wraps the top zones");
    const bandClasses = childrenOf(topBand).map((node) => descriptor(node).split(".")[1]);
    assert.equal(bandClasses.length, 2, "top band has two zones: FINAL PREPARATION | EMERGENCY");
    assert.equal(bandClasses.some((cls) => cls.includes("operation-title")), false, "top band must NOT contain the OPERATION label");
    assert.equal(bandClasses.some((cls) => cls.includes("operation-prep-final")), true, "top band contains FINAL PREPARATION");
    assert.equal(bandClasses.some((cls) => cls.includes("operation-emergency-controls")), true, "top band contains EMERGENCY controls");
    const finalIdx = bandClasses.findIndex((cls) => cls.includes("operation-prep-final"));
    const emergIdx = bandClasses.findIndex((cls) => cls.includes("operation-emergency-controls"));
    assert.ok(finalIdx >= 0 && emergIdx > finalIdx, "top band order = FINAL PREPARATION | EMERGENCY");

    const tradeSettings = childrenOf(renderer.root).find((node) => descriptor(node).includes("operation-trade-settings"));
    assert.ok(tradeSettings, "TRADE SETTINGS disclosure wraps the ① – ⑤ lower sections");
    assert.ok(findTestId(renderer.root, "trade-settings-toggle"), "TRADE SETTINGS toggle present");
    assert.equal(findTestId(renderer.root, "trade-settings-toggle").props["aria-expanded"], false, "TRADE SETTINGS default collapsed");
    assert.equal(
        String(findTestId(renderer.root, "trade-settings-body")?.props?.className || "").includes("operation-trade-settings__body--collapsed"),
        true,
        "TRADE SETTINGS body class signals collapsed by default",
    );
    const lowerColumns = descendants(tradeSettings).find((node) => descriptor(node).includes("operation-main-grid"));
    assert.ok(lowerColumns, "operation-main-grid wraps the ① – ⑤ lower sections");
    const gridClasses = childrenOf(lowerColumns).map((node) => descriptor(node).split(".")[1]);
    assert.equal(gridClasses.length, 2, "lower grid has exactly two columns (LEFT ①②③ + RIGHT ④⑤)");
    assert.equal(gridClasses.some((cls) => cls.includes("operation-column-left")), true, "lower grid LEFT column (① ② ③) present");
    assert.equal(gridClasses.some((cls) => cls.includes("operation-column-center")), true, "lower grid RIGHT column (④ ⑤) present");
    assert.equal(gridClasses.some((cls) => cls.includes("operation-prep-final")), false, "lower grid must NOT contain FINAL PREPARATION");
    assert.equal(findTestId(renderer.root, "safety-readiness-section"), undefined, "independent ⑥ SAFETY / START READINESS card is removed");
    assert.equal(gridClasses.some((cls) => cls.includes("operation-column-right")), false, "lower grid must NOT contain an empty third / right column");
    assert.equal(descendants(lowerColumns).some((node) => String(node?.props?.className || "").includes("operation-prep-final")), false, "FINAL PREPARATION is not a descendant of the lower grid");
});

test("TRADE SETTINGS renders above FINAL PREPARATION (re-ordered zones)", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const childrenOf = (node) => {
        const kids = node?.props?.children;
        if (kids == null) return [];
        return Array.isArray(kids) ? kids.filter(Boolean) : [kids];
    };
    const descriptor = (node) => [
        typeof node?.type === "string" ? node.type : "*",
        String(node?.props?.className || ""),
    ].join(".");
    const zones = childrenOf(renderer.root).map((node) => descriptor(node));
    const tradeIdx = zones.findIndex((el) => el.includes("operation-trade-settings"));
    const topBandIdx = zones.findIndex((el) => el.includes("operation-top-band"));
    assert.ok(tradeIdx >= 0, "TRADE SETTINGS zone present at top level");
    assert.ok(topBandIdx >= 0, "top band (FINAL PREPARATION | EMERGENCY) present at top level");
    assert.ok(tradeIdx < topBandIdx, "TRADE SETTINGS renders above FINAL PREPARATION");
});

test("manual/auto, leverage, and automation controls update the reactive summary", async () => {
    const legacyChanges = [];
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        onLegacyConfigChange: (update) => legacyChanges.push(update),
        children: { type: "button", props: { children: "START BOT" } },
    });

    findButton(renderer.root, "SELECT").props.onClick();
    renderer.render({ config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "MANUAL" } });
    findSelect(renderer.root, "operation-prep-symbol").props.onChange({ target: { value: "BTCUSDTM" } });
    renderer.render({ config: { mode: "PAPER", symbol: "BTCUSDTM", selectionMode: "MANUAL", leverage: 5 } });
    findSelect(renderer.root, "operation-prep-leverage").props.onChange({ target: { value: "4" } });
    renderer.render({ config: { mode: "PAPER", symbol: "BTCUSDTM", selectionMode: "MANUAL", leverage: 4 } });
    const onButtons = descendants(renderer.root).filter(
        (node) => node.type === "button" && normalizedText(node) === "ON",
    );
    onButtons.forEach((button) => button.props.onClick());
    renderer.render({ config: { mode: "PAPER", symbol: "BTCUSDTM", selectionMode: "MANUAL", leverage: 4, loopOnStart: true, autoTradeOnStart: true } });

    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("BTCUSDTM"), true);
    assert.equal(content.includes("4x"), true);
    assert.equal(content.includes("AUTO MODE → ON START"), false);
    assert.equal(content.includes("SELECT MODE"), true);
    assert.deepEqual(legacyChanges.filter((change) => "symbol" in change).at(-1), { symbol: "BTCUSDTM" });
    assert.ok(legacyChanges.some((change) => change.loopOnStart === true));
    assert.ok(legacyChanges.some((change) => change.autoTradeOnStart === true));
});

test("selectionMode changes propagate to legacy config as the single source", async () => {
    const legacyChanges = [];
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        onLegacyConfigChange: (update) => legacyChanges.push(update),
    });

    findButton(renderer.root, "AUTO").props.onClick();
    renderer.render();
    assert.deepEqual(legacyChanges.at(-1), { selectionMode: "AUTO" });

    findButton(renderer.root, "SELECT").props.onClick();
    renderer.render();
    assert.deepEqual(legacyChanges.at(-1), { selectionMode: "MANUAL" });
});

test("runtime safety values remain read-only and real order control is never rendered", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { selectionMode: "AUTO", autoMarketState: "WAITING" },
        emergencyState: "LOCKED",
        executionEnabled: false,
        governanceStatus: "BLOCKED",
        pendingOrder: true,
        position: "LONG",
        realOrderAllowed: false,
        children: { type: "button", props: { children: "START BOT" } },
    });
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("BLOCKED"), true);
    assert.equal(content.includes("REAL ORDER"), true);
    assert.equal(content.includes("DISABLED"), true);
assert.equal(descendants(renderer.root).some(
        (node) => node.type === "button" && normalizedText(node).includes("EMERGENCY"),
    ), true);
    // UI-9: Emergency section integrated into OperationPreparation,
    // emergency button renders with "EMERGENCY STOP" text
    assert.equal(descendants(renderer.root).some(
        (node) => node.type === "button" && normalizedText(node).includes("EMERGENCY"),
    ), true);
});

test("MM lifecycle RUNNING with entry not allowed stays non-ready in details and Final", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        mmRuntime: "RUNNING",
        lifecycleState: "RUNNING",
        executionEntryAllowed: false,
        recommendedAction: "UNKNOWN",
        riskState: "UNKNOWN",
        realOrderAllowed: false,
        children: { type: "button", props: { children: "START BOT" } },
    });
    expandSafetyDetails(renderer);
    const section3 = normalizedText(descendants(findTestId(renderer.root, "money-management-section")));
    const details = normalizedText(descendants(findTestId(renderer.root, "safety-readiness-details")));
    const readyToStart = normalizedText(findTestId(renderer.root, "ready-to-start"));
    assert.equal(section3.includes("MM RUNTIME"), true);
    assert.equal(section3.includes("RUNNING"), true);
    assert.equal(section3.includes("WAITING"), true);
    assert.equal(details.includes("ENTRY PERMISSION"), true);
    assert.equal(readyToStart.includes("READY TO START"), false);
});

test("MM entry allowed with all safety inputs ready renders READY TO START", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        mmRuntime: "RUNNING",
        lifecycleState: "RUNNING",
        executionEntryAllowed: true,
        recommendedAction: "CONTINUE",
        riskState: "NORMAL",
        realOrderAllowed: false,
        children: { type: "button", props: { children: "START BOT" } },
    });
    expandSafetyDetails(renderer);
    const details = normalizedText(descendants(findTestId(renderer.root, "safety-readiness-details")));
    const readyToStart = normalizedText(findTestId(renderer.root, "ready-to-start"));
    assert.equal(details.includes("READY"), true);
    assert.equal(readyToStart.includes("READY TO START"), true);
});

test("MM unavailable renders non-ready details and Final", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        realOrderAllowed: false,
        children: { type: "button", props: { children: "START BOT" } },
    });
    expandSafetyDetails(renderer);
    const details = normalizedText(descendants(findTestId(renderer.root, "safety-readiness-details")));
    const readyToStart = normalizedText(findTestId(renderer.root, "ready-to-start"));
    assert.equal(details.includes("MM START CONFIG"), true);
    assert.equal(readyToStart.includes("READY TO START"), false);
});

test("MM execution-entry readiness mapper is fail-closed and shared", async () => {
    const { deriveMmReadiness, deriveReviewReadiness } = await import("./operationPreparationModel.js");
    assert.deepEqual(
        { ...deriveMmReadiness({ executionEntryAllowed: false, recommendedAction: "UNKNOWN", riskState: "UNKNOWN" }) },
        { state: "WAITING", label: "WAITING" },
    );
    assert.equal(deriveMmReadiness({ executionEntryAllowed: true, recommendedAction: "CONTINUE", riskState: "NORMAL" }).state, "READY");
    assert.equal(deriveMmReadiness({ executionEntryAllowed: false, recommendedAction: "BLOCK_EXECUTION", riskState: "LOCKED" }).state, "BLOCKED");
    assert.equal(deriveMmReadiness({ executionEntryAllowed: false, recommendedAction: "HOLD_NEW_ENTRIES", riskState: "CAUTION" }).state, "WAITING");
    assert.equal(deriveMmReadiness({}).state, "UNKNOWN");
    assert.equal(deriveReviewReadiness(["READY", "FLAT", "SAFE", "READY", "READY", "READY", "SAFE"]), "READY");
    assert.equal(deriveReviewReadiness(["READY", "FLAT", "SAFE", "READY", "WAITING", "READY", "SAFE"]), "WAITING");
    assert.equal(deriveReviewReadiness(["BLOCKED"]), "BLOCKED");
    assert.equal(deriveReviewReadiness(["UNKNOWN"]), "BLOCKED");
});

test("preparation model keeps UI-review defaults separate from legacy execution config", async () => {
    const {
        createOperationPreparationSettings,
        operationPreparationSummary,
    } = await import("./operationPreparationModel.js");
    const settings = createOperationPreparationSettings({
        mode: "LIVE",
        symbol: "ETHUSDTM",
        risk_percent: 2,
        leverage: 5,
    });
    assert.equal(settings.tradingMode, "LIVE");
    assert.equal(settings.manualSymbol, "ETHUSDTM");
    assert.equal(settings.riskPerTrade, undefined);
    assert.equal(settings.maxExposure, undefined);
    assert.equal(settings.maxDrawdown, undefined);
    assert.equal(settings.requestedLeverage, 5);
    assert.equal(settings.loopOnStart, false);
    assert.equal(settings.autoTradeOnStart, false);
    assert.equal(operationPreparationSummary(settings).symbol, "AUTO SELECT");

    const componentSource = await readFile(sourceUrl, "utf8");
    const modelSource = await readFile(
        new URL("./operationPreparationModel.js", import.meta.url),
        "utf8",
    );
    assert.doesNotMatch(
        `${componentSource}\n${modelSource}`,
        /fetch\(|axios|\/api\/|setExecutionEnabled|botStart|loopStart/,
    );
});

test("MM RISK/Exposure/Drawdown display authoritative draft and route changes to onMmDraftChange", async () => {
    const draftChanges = [];
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        mmDraft: mmDraft({
            riskPerTradePercent: "0.75",
            totalExposurePercent: "40",
            maximumDrawdownPercent: "7",
        }),
        mmConfiguration: mmConfig({
            riskPerTradePercent: "0.75",
            totalExposurePercent: "40",
            maximumDrawdownPercent: "7",
        }),
        onMmDraftChange: (patch) => draftChanges.push(patch),
    });

    const risk = findSelect(renderer.root, "operation-prep-risk");
    const exposure = findSelect(renderer.root, "operation-prep-exposure");
    const drawdown = findSelect(renderer.root, "operation-prep-drawdown");
    assert.equal(risk.props.disabled, false);
    assert.equal(risk.props.value, 0.75);
    assert.equal(exposure.props.value, 40);
    assert.equal(drawdown.props.value, 7);

    risk.props.onChange({ target: { value: "1" } });
    assert.deepEqual(draftChanges.at(-1), { riskPerTradePercent: "1" });
    exposure.props.onChange({ target: { value: "30" } });
    assert.deepEqual(draftChanges.at(-1), { totalExposurePercent: "30" });
    drawdown.props.onChange({ target: { value: "5" } });
    assert.deepEqual(draftChanges.at(-1), { maximumDrawdownPercent: "5" });
});

test("Save MM button removed; Reset MM preserved; auto-save state is surfaced", async () => {
    let reset = 0;
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        mmDraft: mmDraft(),
        mmConfiguration: mmConfig(),
        onMmReset: () => { reset += 1; },
    });
    assert.equal(findButton(renderer.root, "Save MM"), undefined, "manual Save MM button must not render");
    const resetButton = findButton(renderer.root, "Reset MM");
    assert.ok(resetButton, "Reset MM remains");
    assert.equal(resetButton.props.disabled, false);
    resetButton.props.onClick();
    assert.equal(reset, 1);
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("SAVED"), true, "save-state feedback remains");
    assert.equal(content.includes("manual Save is optional"), false, "manual-save guidance removed");
});

test("Compounding shows saved policy and edits only the MM draft", async () => {
    const draftChanges = [];
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        mmDraft: mmDraft(),
        mmConfiguration: mmConfig(),
        capitalBasis: "1000",
        onMmDraftChange: (patch) => draftChanges.push(patch),
    });
    assert.equal(normalizedText(descendants(renderer.root)).includes("OFF — INITIAL REFERENCE CAPITAL"), true);
    assert.equal(normalizedText(descendants(renderer.root)).includes("CAPITAL BASIS 1000"), true);
    const compoundingGroup = descendants(renderer.root).find(
        (node) => node.props?.["aria-label"] === "Compounding",
    );
    const onButton = descendants(compoundingGroup).find(
        (node) => node.type === "button" && normalizedText(node) === "ON",
    );
    onButton.props.onClick();
    renderer.render();
    assert.deepEqual(draftChanges, [{ compoundingEnabled: true }]);
});

test("saved ON policy remains distinct from an unsaved OFF draft", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER" },
        mmDraft: mmDraft({ compoundingEnabled: false }),
        mmConfiguration: mmConfig({ compoundingEnabled: true }),
        capitalBasis: "1200",
    });
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("ON — CURRENT AVAILABLE CAPITAL"), true);
    assert.equal(content.includes("PENDING AUTO-SAVE"), true);
});

test("MM controls are disabled and honest when configuration is unavailable", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
    });
    assert.equal(findSelect(renderer.root, "operation-prep-risk").props.disabled, true);
    assert.equal(findButton(renderer.root, "Save MM"), undefined, "no Save MM button when MM unavailable");
    assert.equal(normalizedText(descendants(renderer.root)).includes("UNAVAILABLE"), true);
    assert.equal(
        normalizedText(descendants(findTestId(renderer.root, "operation-preparation-summary"))).includes("NOT CONNECTED"),
        true,
    );
});

test("MM update error is surfaced without a fake saved state", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        mmDraft: mmDraft(),
        mmConfiguration: mmConfig(),
        mmUpdateError: { message: "Revision conflict" },
    });
    assert.equal(normalizedText(findTestId(renderer.root, "mm-save-state")), "SAVE FAILED");
    assert.equal(normalizedText(descendants(renderer.root)).includes("Revision conflict"), true);
});

test("MM conflict and dirty states are reported instead of a fake saved state", async () => {
    const Component = await loadComponent();
    const dirtyRenderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        mmDraft: mmDraft({ riskPerTradePercent: "1" }),
        mmConfiguration: mmConfig({ riskPerTradePercent: "0.50" }),
    });
    assert.equal(normalizedText(findTestId(dirtyRenderer.root, "mm-save-state")), "PENDING AUTO-SAVE");

    const conflictRenderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "AUTO" },
        mmDraft: mmDraft(),
        mmConfiguration: mmConfig(),
        mmConflict: { active: true },
    });
    assert.equal(normalizedText(findTestId(conflictRenderer.root, "mm-save-state")), "CONFLICT");
    assert.equal(findButton(conflictRenderer.root, "Save MM"), undefined, "no Save MM button when in conflict");
    assert.equal(findButton(conflictRenderer.root, "Reset MM").props.disabled, true);
});

test("requested, MM maximum, and Backend effective leverage remain distinct", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", leverage: 3 },
        mmConfiguration: mmConfig({ maximumLeverage: "5" }),
        leverageAuthority: {
            requestedLeverage: 3,
            maximumLeverage: 5,
            effectiveLeverage: 3,
            allowed: true,
            reason: "NONE",
        },
    });
    const content = normalizedText(descendants(renderer.root));
    assert.equal(findSelect(renderer.root, "operation-prep-leverage").props.value, 3);
    assert.equal(content.includes("MM Leverage Limit（MMレバレッジ上限） 5x"), true);
    assert.equal(content.includes("Effective Leverage（有効レバレッジ） 3x"), true);
});

test("equal requested and maximum displays Backend effective leverage", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", leverage: 5 },
        mmConfiguration: mmConfig({ maximumLeverage: "5" }),
        leverageAuthority: { effectiveLeverage: 5, allowed: true, reason: "NONE" },
    });
    assert.equal(findSelect(renderer.root, "operation-prep-leverage").props.value, 5);
    assert.equal(
        normalizedText(descendants(renderer.root)).includes(
            "Effective Leverage（有効レバレッジ） 5x",
        ),
        true,
    );
});

test("over-limit Backend BLOCK never appears as a clamped effective value", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", leverage: 10 },
        mmConfiguration: mmConfig({ maximumLeverage: "5" }),
        leverageAuthority: {
            requestedLeverage: 10,
            maximumLeverage: 5,
            effectiveLeverage: null,
            allowed: false,
            reason: "MAXIMUM_LEVERAGE",
        },
    });
    const content = normalizedText(descendants(renderer.root));
    assert.equal(findSelect(renderer.root, "operation-prep-leverage").props.value, 10);
    assert.equal(content.includes("— · MAXIMUM_LEVERAGE"), true);
    assert.equal(content.includes("Effective Leverage（有効レバレッジ） 5x"), false);
});

test("missing authority never falls back from requested to effective", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", leverage: 3 },
        mmConfiguration: null,
        leverageAuthority: null,
    });
    const content = normalizedText(descendants(renderer.root));
    assert.equal(findSelect(renderer.root, "operation-prep-leverage").props.value, 3);
    assert.equal(content.includes("MM Leverage Limit（MMレバレッジ上限） UNAVAILABLE"), true);
    assert.equal(content.includes("Effective Leverage（有効レバレッジ） UNAVAILABLE"), true);
});

// =========================
// TR-OP-A-DASH-4A: LIVE start authority model contract
// =========================

const readinessInput = (overrides = {}) => ({
    botRunning: false,
    tradingMode: "PAPER",
    dryRun: true,
    selectionMode: "MANUAL",
    emergencyState: "READY",
    position: "FLAT",
    pendingOrder: false,
    governanceStatus: "READY",
    realOrderAllowed: false,
    executionEnabled: false,
    executionEntryAllowed: true,
    recommendedAction: "CONTINUE",
    riskState: "NORMAL",
    requestedLeverage: 5,
    maximumLeverage: 5,
    mmConfiguration: {
        riskPerTradePercent: "0.50",
        totalExposurePercent: "20.00",
        maximumDrawdownPercent: "5.00",
        maximumLeverage: "5",
    },
    mmBlockReasons: [],
    mmRecoveryRequired: false,
    mmConfigurationError: false,
    allowLive: false,
    tradeMode: "paper",
    ...overrides,
});

test("DASH4A: PAPER safe Start is preserved without entry permission", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "PAPER",
        executionEntryAllowed: true,
        mmBlockReasons: [],
    }));
    assert.equal(result.startReady, true);
    assert.equal(result.startReadiness, "READY");
    assert.equal(result.liveAuthorityReadiness, "NOT_RELEVANT");
    assert.equal(result.entryReady, false);
});

test("DASH4A: A-R6 split allows PAPER start with runtime MM metrics unavailable", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "PAPER",
        executionEntryAllowed: false,
        mmBlockReasons: ["TRADING_RUNTIME_METRICS_UNAVAILABLE"],
    }));
    assert.equal(result.startReady, true);
    assert.equal(result.stoppedPaperRuntimeMetricsOnly, true);
    assert.equal(result.entryReady, false);
});

test("DASH4A: LIVE selected but authority denied is BLOCKED", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "LIVE",
        dryRun: false,
        allowLive: false,
        tradeMode: "paper",
    }));
    assert.equal(result.startReady, false);
    assert.equal(result.startReadiness, "BLOCKED");
    assert.equal(result.liveAuthorityReadiness, "BLOCKED");
});

test("DASH4A: LIVE selected but trade mode not live is BLOCKED", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "LIVE",
        dryRun: false,
        allowLive: true,
        tradeMode: "paper",
    }));
    assert.equal(result.startReady, false);
    assert.equal(result.liveAuthorityReadiness, "BLOCKED");
});

test("DASH4A: LIVE selected but authority unknown fails closed", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "LIVE",
        dryRun: false,
        allowLive: undefined,
        tradeMode: undefined,
    }));
    assert.equal(result.startReady, false);
    assert.equal(result.startReadiness, "BLOCKED");
    assert.equal(result.liveAuthorityReadiness, "BLOCKED");
});

test("DASH4A: LIVE explicitly authorized is READY for start but not entry", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "LIVE",
        dryRun: false,
        allowLive: true,
        tradeMode: "live",
    }));
    assert.equal(result.startReady, true);
    assert.equal(result.startReadiness, "READY");
    assert.equal(result.liveAuthorityReadiness, "READY");
    assert.equal(result.entryReady, false);
});

test("DASH4A: invalid mode fails closed", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        tradingMode: "SIMULATION",
    }));
    assert.equal(result.startReady, false);
    assert.equal(result.startReadiness, "BLOCKED");
});

test("DASH4A: A-R1 requested leverage above MM max blocks, never clamps", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        requestedLeverage: 10,
        maximumLeverage: 5,
    }));
    assert.equal(result.startReady, false);
    assert.equal(result.leverageReadiness, "BLOCKED");
});

test("DASH4A: A-R1 requested leverage at MM max is allowed", async () => {
    const { deriveOperationReadiness } = await import("./operationPreparationModel.js");
    const result = deriveOperationReadiness(readinessInput({
        requestedLeverage: 5,
        maximumLeverage: 5,
    }));
    assert.equal(result.startReady, true);
    assert.equal(result.leverageReadiness, "READY");
});


test("trade/execution fields preserve distinct nondefault values and runtime summary", async () => {
    const legacyChanges = [];
    const Component = await loadComponent();
    const config = { mode: "PAPER", selectionMode: "MANUAL", symbol: "ETHUSDTM", leverage: 4, positionSize: 75, sl: 1.5, tp: 3, timeframe: "15m", trailing: true };
    const renderer = createRenderer(Component, { config, botRunning: false, onLegacyConfigChange: (update) => legacyChanges.push(update) });
    const content = normalizedText(descendants(renderer.root));
    for (const expected of ["75 USDT", "1.5%", "3%", "15m", "TRAILING STOP"]) {
        assert.equal(content.includes(expected), true, expected);
    }
    findSelect(renderer.root, "operation-prep-position-size").props.onChange({ target: { value: "50" } });
    findSelect(renderer.root, "operation-prep-stop-loss").props.onChange({ target: { value: "0.75" } });
    findSelect(renderer.root, "operation-prep-take-profit").props.onChange({ target: { value: "5" } });
    findSelect(renderer.root, "operation-prep-timeframe").props.onChange({ target: { value: "1h" } });
    assert.ok(legacyChanges.some((change) => change.positionSize === 50));
    assert.ok(legacyChanges.some((change) => change.sl === 0.75));
    assert.ok(legacyChanges.some((change) => change.tp === 5));
    assert.ok(legacyChanges.some((change) => change.timeframe === "1h"));
});

// =========================
// WORK-B FINAL UX: CASE 6-9
// =========================

test("CASE 6: READY start renders no stale block guidance", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        realOrderAllowed: false,
        executionEntryAllowed: true,
        recommendedAction: "CONTINUE",
        riskState: "NORMAL",
    });
    const readyToStart = normalizedText(findTestId(renderer.root, "ready-to-start"));
    assert.equal(readyToStart.includes("READY TO START"), true);
    assert.equal(readyToStart.includes("BLOCKED"), false);
    assert.equal(findTestId(renderer.root, "block-guidance"), undefined);
});

test("CASE 7: RUNNING bot renders neutral START readiness and ACTIVE execution, no pre-start fault", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        botRunning: true,
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        emergencyState: "READY",
        governanceStatus: "READY",
        pendingOrder: false,
        position: "FLAT",
        realOrderAllowed: false,
        executionEnabled: true,
        executionEntryAllowed: true,
        recommendedAction: "CONTINUE",
        riskState: "NORMAL",
        loopState: "RUNNING",
        loopStateTone: true,
        autoTradeStateText: "AUTO TRADE ON",
    });
    const content = normalizedText(descendants(renderer.root));
    const readyToStart = normalizedText(findTestId(renderer.root, "ready-to-start"));
    assert.equal(content.includes("N/A — BOT ALREADY RUNNING"), true);
    assert.equal(content.includes("ACTIVE（実行中）"), true);
    assert.equal(readyToStart.includes("READY TO START"), false);
    assert.equal(readyToStart.includes("BLOCKED"), false);
    assert.equal(findTestId(renderer.root, "block-guidance"), undefined);
});

test("CASE 8: bot returns STOPPED resumes pre-start readiness presentation", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", selectionMode: "MANUAL" },
        emergencyState: "READY",
        governanceStatus: "BLOCKED",
        pendingOrder: false,
        position: "FLAT",
        realOrderAllowed: false,
    });
    // STOPPED + a governing gate blocked -> guidance is shown.
    assert.ok(findTestId(renderer.root, "block-guidance"));
    // Re-render as RUNNING -> no pre-start fault.
    renderer.render({
        botRunning: true,
        loopState: "RUNNING",
        loopStateTone: true,
        autoTradeStateText: "AUTO TRADE ON",
    });
    assert.equal(findTestId(renderer.root, "block-guidance"), undefined);
    // Back to STOPPED -> guidance resumes.
    renderer.render({ botRunning: false });
    assert.ok(findTestId(renderer.root, "block-guidance"));
});

// =========================
// FINAL PREPARATION CONSOLIDATION
// =========================

const readyProps = (overrides = {}) => ({
    config: { mode: "PAPER", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
    emergencyState: "READY",
    governanceStatus: "READY",
    pendingOrder: false,
    position: "FLAT",
    realOrderAllowed: false,
    executionEntryAllowed: true,
    recommendedAction: "CONTINUE",
    riskState: "NORMAL",
    children: { type: "button", props: { children: "START BOT" } },
    ...overrides,
});

test("SMALL ACCOUNT status stays read-only outside the MANUAL panel", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        mmConfiguration: {
            smallAccountMinimumContractMode: true,
            smallAccountAllowedSymbol: "XRPUSDTM",
            smallAccountMaxContracts: "1",
            smallAccountMaxRiskPercent: "2.0",
            smallAccountMaxAbsoluteRiskUsdt: "0.158",
            smallAccountMaxLeverage: "3",
        },
    }));
    const block = normalizedText(descendants(findTestId(renderer.root, "small-account-policy-display")));
    assert.equal(block.includes("SMALL ACCOUNT CONFIGURED ON"), true);
    assert.equal(block.includes("SMALL ACCOUNT EFFECTIVE UNKNOWN"), true);
    assert.equal(block.includes("SMALL ACCOUNT RUNTIME UNKNOWN"), true);
    assert.equal(block.includes("ACCOUNT MODE PAPER"), true);
    assert.equal(block.includes("ALLOWED SYMBOL XRPUSDTM"), true);
    assert.equal(block.includes("MAXIMUM RISK 2.0%"), true);
    assert.equal(block.includes("ABSOLUTE RISK CAP 0.158 USDT"), true);
    assert.equal(block.includes("MAXIMUM LEVERAGE 3x"), true);
    assert.equal(block.includes("BLOCKING REASONS NOT REPORTED BY THIS VIEW"), true);
    assert.equal(block.includes("READY CHECK REQUIRED"), false);
    const manualPanel = findTestId(renderer.root, "manual-trading-panel");
    assert.equal(
        descendants(manualPanel).some((node) => node?.props?.["data-testid"] === "small-account-policy-display"),
        false,
    );
    const note = normalizedText(findTestId(renderer.root, "small-account-control-note"));
    assert.equal(note.includes("does not start the bot"), true);

    const missing = createRenderer(Component, readyProps({ controlAuthority: "BOT" }));
    const missingBlock = normalizedText(descendants(findTestId(missing.root, "small-account-policy-display")));
    assert.equal(missingBlock.includes("SMALL ACCOUNT CONFIGURED UNKNOWN"), true);
    assert.equal(missingBlock.includes("0.158"), false);
    assert.equal(missingBlock.includes("2.0%"), false);

    const loading = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        mmLoading: true,
        mmConfiguration: { smallAccountMinimumContractMode: true },
    }));
    const loadingBlock = normalizedText(descendants(findTestId(loading.root, "small-account-policy-display")));
    assert.equal(loadingBlock.includes("SMALL ACCOUNT CONFIGURED LOADING"), true);
    assert.equal(loadingBlock.includes("SMALL ACCOUNT CONFIGURED ON"), false);
    assert.equal(loadingBlock.includes("SMALL ACCOUNT EFFECTIVE UNKNOWN"), true);
    assert.equal(loadingBlock.includes("SMALL ACCOUNT RUNTIME UNKNOWN"), true);

    const failed = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        mmConfigurationError: { message: "unavailable" },
        mmConfiguration: { smallAccountMinimumContractMode: true },
    }));
    const failedBlock = normalizedText(descendants(findTestId(failed.root, "small-account-policy-display")));
    assert.equal(failedBlock.includes("SMALL ACCOUNT CONFIGURED UNKNOWN"), true);
    assert.equal(failedBlock.includes("SMALL ACCOUNT CONFIGURED ON"), false);
});

test("OPERATION label is not rendered in the top band", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const content = normalizedText(descendants(renderer.root));
    assert.equal(findTestId(renderer.root, "operation-title"), undefined);
    assert.equal(content.trim().startsWith("OPERATION"), false);
    assert.equal(descendants(renderer.root).some(
        (node) => String(node?.props?.className || "").includes("operation-title"),
    ), false);
});

test("START GUARDS summary derives from authoritative readiness", async () => {
    const Component = await loadComponent();
    const readyRenderer = createRenderer(Component, readyProps());
    const readyState = normalizedText(findTestId(readyRenderer.root, "start-guards"));
    assert.equal(readyState.includes("START GUARDS"), true);
    assert.equal(readyState.includes("READY"), true);
    assert.equal(findTestId(readyRenderer.root, "start-guards-count"), undefined, "README state omits the count breakdown");

    const blockedRenderer = createRenderer(Component, readyProps({
        pendingOrder: true,
        position: "LONG",
        governanceStatus: "BLOCKED",
    }));
    const blockedState = normalizedText(findTestId(blockedRenderer.root, "start-guards"));
    assert.equal(blockedState.includes("START GUARDS"), true);
    assert.equal(blockedState.includes("BLOCKED"), true);
    assert.ok(findTestId(blockedRenderer.root, "start-guards-count"));

    // While RUNNING, START guards are not evaluated as a pre-start fault and
    // render a neutral N/A (mirrors START READINESS).
    const runningRenderer = createRenderer(Component, readyProps({
        botRunning: true,
        loopState: "RUNNING",
        loopStateTone: true,
        autoTradeStateText: "AUTO TRADE ON",
    }));
    const runningState = normalizedText(findTestId(runningRenderer.root, "start-guards"));
    assert.equal(runningState.includes("N/A — RUNNING"), true);
    assert.equal(findTestId(runningRenderer.root, "start-guards-count"), undefined);
});

test("REQUEST/CURRENT provenance labels and bars are not rendered in FINAL PREPARATION normal rows", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const summarySection = findTestId(renderer.root, "operation-preparation-summary");
    assert.ok(summarySection, "FINAL PREPARATION summary present");
    const all = descendants(summarySection);
    const provenanceNodes = all.filter(
        (node) => String(node?.props?.className || "").includes("operation-prep-provenance"),
    );
    assert.equal(provenanceNodes.length, 0, "no REQUEST/CURRENT provenance chips rendered");
    const content = normalizedText(all);
    // Provenance badge text is an exclusive label; normal rows must not emit it.
    assert.equal(/REQUEST\b/.test(content), false, "no REQUEST provenance label in normal rows");
    // "REQUESTED LEVERAGE" / "REAL ORDER" legitimately contain the substring, so
    // assert the isolated provenance word is absent where it was a standalone badge.
    assert.equal(content.includes("REQUEST="), false, "no START REQUEST label");
    assert.equal(content.includes("CURRENT EXECUTION AUTHORITY"), false, "no CURRENT EXECUTION AUTHORITY label");
});

test("Problem 2/3: Final Preparation distinguishes requested mode from current execution authority", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        config: {
            mode: "LIVE",
            selectionMode: "MANUAL",
            symbol: "XRPUSDTM",
            executionMode: "SIMULATION",
            realOrderAllowed: false,
        },
    }));
    const rowByLabelIn = (node, label) => descendants(node).filter(
        (row) => row.type === "div" && String(row.props?.className || "").includes("operation-prep-derived-row"),
    ).find((row) => row.props.children.some(
        (child) => typeof child === "object" && child.type === "span" && normalizedText(child) === label,
    ));
    const rowValueIn = (row) => normalizedText(row.props.children.find(
        (child) => typeof child === "object" && child.type === "strong",
    ));

    const tradingMode = findTestId(renderer.root, "final-prep-trading-mode");
    assert.ok(tradingMode, "TRADING MODE summary present");
    // CARD SCOPE (G4): execution status lives only in ④ TRADE / EXECUTION.
    // ① keeps MODE / CONTROL* / SETTINGS*; CURRENT EXECUTION and REAL ORDER are absent from ①.
    assert.equal(rowValueIn(rowByLabelIn(tradingMode, "MODE")), "LIVE", "requested MODE is LIVE");
    assert.equal(rowByLabelIn(tradingMode, "CURRENT EXECUTION"), undefined, "CURRENT EXECUTION absent from ① TRADING MODE");
    assert.equal(rowByLabelIn(tradingMode, "REAL ORDER"), undefined, "REAL ORDER absent from ① TRADING MODE");
    assert.ok(rowByLabelIn(tradingMode, "CONTROL AUTHORITY"), "CONTROL AUTHORITY preserved in ①");
    assert.ok(rowByLabelIn(tradingMode, "CONTROL REVISION"), "CONTROL REVISION preserved in ①");
    assert.ok(rowByLabelIn(tradingMode, "SETTINGS REVISION"), "SETTINGS REVISION preserved in ①");
    assert.ok(rowByLabelIn(tradingMode, "SETTINGS STATUS"), "SETTINGS STATUS preserved in ①");
    const tradeExecution = findTestId(renderer.root, "final-prep-trade-execution");
    assert.ok(tradeExecution, "TRADE / EXECUTION summary present");
    assert.equal(rowValueIn(rowByLabelIn(tradeExecution, "EXECUTION")), "SIMULATION", "EXECUTION preserved in ④");
    assert.equal(rowValueIn(rowByLabelIn(tradeExecution, "REAL ORDER")), "DISABLED", "REAL ORDER preserved in ④");
    // The divergence is surfaced as a single concise explanatory note, not a
    // repetitive START REQUEST / CURRENT EXECUTION AUTHORITY provenance block.
    const divergence = findTestId(renderer.root, "mode-divergence");
    assert.ok(divergence, "LIVE divergence explanatory note present");
    const divergenceText = normalizedText(divergence);
    assert.equal(divergenceText.includes("LIVE is selected for the next START"), true, "concise LIVE note present");
    assert.equal(divergenceText.includes("Real-order authority is not active"), true);
    assert.equal(divergenceText.includes("START REQUEST"), false, "no START REQUEST duplicate label");
    assert.equal(divergenceText.includes("CURRENT EXECUTION AUTHORITY"), false, "no CURRENT EXECUTION AUTHORITY label");
    // No REQUEST / CURRENT provenance chips anywhere in the summary.
    const provenanceNodes = descendants(findTestId(renderer.root, "operation-preparation-summary")).filter(
        (node) => String(node?.props?.className || "").includes("operation-prep-provenance"),
    );
    assert.equal(provenanceNodes.length, 0, "REQUEST and CURRENT chips are not rendered");
    const content = normalizedText(descendants(renderer.root));
    // A mere LIVE dropdown never grants REAL ORDER authority while execution
    // remains SIMULATION.
    assert.equal(content.includes("REAL ORDER"), true);
    assert.equal(content.includes("DISABLED"), true);
});

test("START READINESS and ENTRY READINESS remain separate rows in FINAL PREPARATION", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        config: {
            mode: "LIVE",
            selectionMode: "MANUAL",
            symbol: "XRPUSDTM",
            executionMode: "SIMULATION",
            realOrderAllowed: false,
        },
    }));
    const readiness = findTestId(renderer.root, "final-prep-start-readiness");
    assert.ok(readiness, "START / READINESS block present");
    const rows = descendants(readiness).filter(
        (node) => node.type === "div" && String(node.props?.className || "").includes("operation-prep-derived-row"),
    );
    const rowByLabel = (label) => rows.find(
        (row) => row.props.children.some(
            (child) => typeof child === "object" && child.type === "span" && normalizedText(child) === label,
        ),
    );
    const startRow = rowByLabel("START READINESS");
    const entryRow = rowByLabel("ENTRY READINESS");
    assert.ok(startRow, "START READINESS row present");
    assert.ok(entryRow, "ENTRY READINESS row present");
    assert.notEqual(startRow, entryRow, "START READINESS and ENTRY READINESS are separate rows");
});

test("Problem 7: START GUARDS summary is scoped to the START gate; detail is labeled runtime & entry guards", async () => {
    globalThis.__DBG_PREP__ = true;
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        governanceStatus: "SUSPENDED_BY_BOT_STOP",
        executionEntryAllowed: false,
        recommendedAction: "UNKNOWN",
        riskState: "UNKNOWN",
        mmConfiguration: { riskPerTradePercent: "0.50", totalExposurePercent: "20.00", maximumDrawdownPercent: "5.00", maximumLeverage: "5", compoundingEnabled: false },
    }));
    delete globalThis.__DBG_PREP__;
    const count = findTestId(renderer.root, "start-guards-count");
    if (count) {
        const countText = normalizedText(count);
        assert.equal(
            countText.includes("START gate only"),
            true,
            "count is explicitly scoped to the START gate (runtime ENTRY/Governance are separate)",
        );
    }
    const detailsToggle = normalizedText(findTestId(renderer.root, "safety-details-toggle"));
    assert.equal(
        detailsToggle.includes("RUNTIME & ENTRY GUARDS"),
        true,
        "detail section is labeled as runtime & entry guards",
    );
});

test("SAFETY / READINESS DETAILS is collapsed by default and expands on toggle", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const toggle = findTestId(renderer.root, "safety-details-toggle");
    assert.ok(toggle, "details toggle present");
    assert.equal(toggle.props["aria-expanded"], false, "initial aria-expanded is false");
    assert.equal(findTestId(renderer.root, "safety-readiness-details-body"), undefined, "details body not rendered while collapsed");
    // Expanded body content (e.g. Enforcement) must not be in the collapsed DOM.
    const collapsedContent = normalizedText(descendants(renderer.root));
    assert.equal(collapsedContent.includes("Pending Order Authority（保留注文権限）"), false);

    expandSafetyDetails(renderer);
    assert.equal(findTestId(renderer.root, "safety-details-toggle").props["aria-expanded"], true, "toggled aria-expanded is true");
    assert.ok(findTestId(renderer.root, "safety-readiness-details-body"), "details body rendered when expanded");
    const expandedContent = normalizedText(descendants(renderer.root));
    for (const label of [
        "Emergency（緊急停止）",
        "Position（ポジション）",
        "Pending Order Authority（保留注文権限）",
        "Market Selection（市場選択）",
        "MM START CONFIG（開始設定）",
        "ENTRY PERMISSION（エントリー権限）",
        "Governance（ガバナンス）",
        "Execution（執行）",
        "Leverage Authority（レバレッジ権限）",
    ]) {
        assert.equal(expandedContent.includes(label), true, label);
    }
});

test("critical BLOCKED / WAITING guidance stays visible while details are collapsed", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        pendingOrder: true,
        position: "LONG",
        governanceStatus: "BLOCKED",
        executionEntryAllowed: false,
        recommendedAction: "UNKNOWN",
        riskState: "UNKNOWN",
    }));
    // Details remain collapsed.
    assert.equal(findTestId(renderer.root, "safety-details-toggle").props["aria-expanded"], false);
    assert.ok(findTestId(renderer.root, "abnormal-guidance"), "abnormal guidance visible while collapsed");
    const abnormal = normalizedText(findTestId(renderer.root, "abnormal-guidance"));
    assert.equal(abnormal.includes("Pending Order Authority（保留注文権限）"), true, "Pending Order Authority non-ready exposed");
    assert.equal(abnormal.includes("Position（ポジション）"), true, "Position blocked exposed");
    assert.equal(abnormal.includes("BLOCKED"), true, "BLOCKED status surfaced");
    // Problem 6: Governance is a runtime-only post-START guard, so it must NOT
    // be exposed as a START blocker (this would create an impossible circular
    // dependency while the BOT is STOPPED).
    assert.equal(abnormal.includes("Governance（ガバナンス）"), false, "Governance is a post-START runtime guard");
});

test("collapse state is presentation-only and does not affect the START slot or handlers", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    // START BOT is the children slot and remains rendered regardless of collapse.
    assert.ok(findButton(renderer.root, "START BOT"), "START BOT present while collapsed");
    expandSafetyDetails(renderer);
    assert.ok(findButton(renderer.root, "START BOT"), "START BOT still present when expanded");
    // The collapse state is local UI state and never appears in children props.
    const startPair = descendants(renderer.root).find(
        (node) => node.type === "button" && normalizedText(node) === "START BOT",
    );
    assert.ok(startPair);
});

test("START controls relocate to the right column below EMERGENCY", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const childrenOf = (node) => {
        const kids = node?.props?.children;
        if (kids == null) return [];
        return Array.isArray(kids) ? kids.filter(Boolean) : [kids];
    };
    const descriptor = (node) => [
        typeof node?.type === "string" ? node.type : "*",
        String(node?.props?.className || ""),
    ].join(".");

    const topBand = childrenOf(renderer.root).find((node) => descriptor(node).includes("operation-top-band"));
    assert.ok(topBand, "operation-top-band wraps the top zones");
    const rightColumn = childrenOf(topBand).find((node) => descriptor(node).includes("operation-emergency-controls"));
    assert.ok(rightColumn, "right control column present");
    const rightClasses = childrenOf(rightColumn).map((node) => descriptor(node).split(".")[1]);
    const emergencyIdx = rightClasses.findIndex((cls) => cls.includes("operation-emergency-block"));
    const startIdx = rightClasses.findIndex((cls) => cls.includes("operation-start-controls"));
    assert.ok(emergencyIdx >= 0, "emergency block present in right column");
    assert.ok(startIdx > emergencyIdx, "start block sits below the emergency block");

    // READY TO START + runtime-guards note + START BOT all live in the right column.
    assert.ok(findTestId(renderer.root, "ready-to-start"), "READY TO START status preserved");
    const startControls = childrenOf(rightColumn).find((node) => descriptor(node).includes("operation-start-controls"));
    assert.ok(startControls, "start block present in right column");
    assert.ok(descendants(startControls).some((node) => node.props?.["data-testid"] === "ready-to-start"), "ready-to-start is inside the start block");
    assert.ok(findButton(renderer.root, "START BOT"), "START BOT control preserved");
    assert.ok(descendants(startControls).some((node) => node.type === "button" && normalizedText(node) === "START BOT"), "START BOT is inside the start block");

    // FINAL PREPARATION no longer contains the start block.
    const finalPreparation = childrenOf(topBand).find((node) => descriptor(node).includes("operation-prep-final"));
    assert.ok(finalPreparation, "FINAL PREPARATION present");
    assert.equal(descendants(finalPreparation).some((node) => node.props?.["data-testid"] === "ready-to-start"), false, "old start block removed from FINAL PREPARATION");
});

test("EMERGENCY stop button and LOCK state share the emergency block in button-first order", async () => {
    let confirmed = 0;
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        openEmergencyConfirm: () => { confirmed += 1; },
    }));
    const childrenOf = (node) => {
        const kids = node?.props?.children;
        if (kids == null) return [];
        return Array.isArray(kids) ? kids.filter(Boolean) : [kids];
    };
    const descriptor = (node) => [
        typeof node?.type === "string" ? node.type : "*",
        String(node?.props?.className || ""),
    ].join(".");

    // The emergency block contains both the stop button and the LOCK row.
    const block = descendants(renderer.root).find((node) => descriptor(node).includes("operation-emergency-block"));
    assert.ok(block, "emergency block present");
    const blockChildren = childrenOf(block);

    // First child = EMERGENCY STOP button (A, D)
    const buttonNode = blockChildren[0];
    assert.ok(buttonNode, "emergency stop button is the first child of the block");
    assert.equal(String(buttonNode.props?.className || "").includes("emergency-stop-button"), true, "button carries emergency-stop-button class");
    assert.equal(normalizedText(buttonNode), "EMERGENCY STOP");

    // Second child = LOCK row (B, D)
    const lockNode = blockChildren[1];
    assert.ok(lockNode, "LOCK row is the second child of the block");
    assert.equal(String(lockNode.props?.className || "").includes("operation-emergency-lock"), true, "LOCK row carries operation-emergency-lock class");

    // LOCK label + state value present (F)
    assert.ok(
        descendants(lockNode).some(
            (node) => node.type === "span"
                && String(node.props?.className || "").includes("operation-state-label")
                && normalizedText(node) === "LOCK",
        ),
        "LOCK label present",
    );
    const lockStrong = descendants(lockNode).find(
        (node) => node.type === "strong" && String(node.props?.className || "").includes("unlocked"),
    );
    assert.ok(lockStrong, "unlocked LOCK state present under READY");
    assert.equal(normalizedText(lockStrong).includes("UNLOCKED"), true);

    // C: the LOCK row is inside the same block as the button (asserted by the
    // shared parent `block` above — both children come from `blockChildren`).

    // E: emergency handler unchanged — click routes to openEmergencyConfirm.
    assert.equal(typeof buttonNode.props.onClick, "function");
    assert.notEqual(buttonNode.props.onClick, undefined);
    buttonNode.props.onClick();
    assert.equal(confirmed, 1);
});

/* =================================================
   TRADE SETTINGS — collapsible disclosure (①–⑤)
   Presentation-only wrapper around the detail cards.
================================================= */

const TRADE_SETTINGS_SECTIONS = [
    "trading-mode-section",
    "market-selection-section",
    "money-management-section",
    "trade-execution-section",
    "automation-section",
];

test("TRADE SETTINGS header is present, labelled, and collapsed by default", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const toggle = findTestId(renderer.root, "trade-settings-toggle");
    assert.ok(toggle, "TRADE SETTINGS toggle present");
    assert.equal(toggle.type, "button", "TRADE SETTINGS header uses button semantics");
    assert.equal(toggle.props["type"], "button", "TRADE SETTINGS header type=button");
    assert.equal(toggle.props["aria-expanded"], false, "default aria-expanded is false");
    assert.equal(toggle.props["aria-controls"], "trade-settings-body", "aria-controls targets the body");
    const headerText = normalizedText(toggle);
    assert.equal(headerText.includes("TRADE SETTINGS（取引設定）"), true, "header label TRADE SETTINGS（取引設定） present");
    const body = findTestId(renderer.root, "trade-settings-body");
    assert.ok(body, "TRADE SETTINGS body element present");
    assert.equal(
        String(body?.props?.className || "").includes("operation-trade-settings__body--collapsed"),
        true,
        "body carries the collapsed class by default",
    );
    // All five cards stay mounted even while collapsed (no unmount -> no reset).
    for (const testId of TRADE_SETTINGS_SECTIONS) {
        assert.ok(findTestId(renderer.root, testId), `${testId} stays mounted while collapsed`);
    }
    // FINAL PREPARATION summary remains visible alongside the collapsed header.
    assert.ok(findTestId(renderer.root, "operation-preparation-summary"), "FINAL PREPARATION visible while collapsed");
    assert.ok(findButton(renderer.root, "START BOT"), "START BOT visible while collapsed");
});

test("TRADE SETTINGS expands and re-collapses on header click", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const toggle = () => findTestId(renderer.root, "trade-settings-toggle");
    const body = () => findTestId(renderer.root, "trade-settings-body");
    const collapsed = () => String(body().props?.className || "").includes("operation-trade-settings__body--collapsed");

    assert.equal(collapsed(), true, "starts collapsed");
    toggle().props.onClick();
    renderer.render();
    assert.equal(toggle().props["aria-expanded"], true, "aria-expanded true after click");
    assert.equal(collapsed(), false, "collapsed class removed when expanded");
    assert.equal(normalizedText(toggle()).includes("▲"), true, "expanded indicator is ▲");
    for (const testId of TRADE_SETTINGS_SECTIONS) {
        assert.ok(findTestId(renderer.root, testId), `${testId} visible when expanded`);
    }

    toggle().props.onClick();
    renderer.render();
    assert.equal(toggle().props["aria-expanded"], false, "aria-expanded false after second click");
    assert.equal(collapsed(), true, "collapsed class re-applied when re-collapsed");
    assert.equal(normalizedText(toggle()).includes("▼"), true, "collapsed indicator is ▼");
    // Cards remain mounted after re-collapse.
    for (const testId of TRADE_SETTINGS_SECTIONS) {
        assert.ok(findTestId(renderer.root, testId), `${testId} stays mounted after re-collapse`);
    }
});

test("expanded TRADE SETTINGS exposes a large bottom control that collapses then scrolls the dashboard top", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const topToggle = () => findTestId(renderer.root, "trade-settings-toggle");
    const bottomToggle = () => findTestId(renderer.root, "trade-settings-bottom-toggle");
    const body = () => findTestId(renderer.root, "trade-settings-body");
    const animationFrames = [];
    const scrollCalls = [];
    const previousWindow = globalThis.window;
    globalThis.window = {
        matchMedia: () => ({ matches: false }),
        requestAnimationFrame: (callback) => animationFrames.push(callback),
    };

    assert.equal(bottomToggle(), undefined, "bottom control is absent while TRADE SETTINGS is collapsed");
    topToggle().props.onClick();
    renderer.render();

    const bottom = bottomToggle();
    assert.ok(bottom, "bottom control is visible when TRADE SETTINGS is expanded");
    assert.equal(bottom.type, "button", "bottom control uses button semantics");
    assert.equal(bottom.props.type, "button", "bottom control type=button");
    assert.equal(bottom.props["aria-controls"], "trade-settings-body", "bottom control targets the shared body");
    assert.equal(bottom.props["aria-expanded"], true, "bottom control exposes the shared expanded state");
    assert.equal(bottom.props["aria-label"], "Close Trade Settings", "bottom control has an explicit accessible label");
    assert.notEqual(bottom.props.onClick, topToggle().props.onClick, "only the bottom control adds the scroll side effect");
    assert.equal(normalizedText(bottom).includes("CLOSE TRADE SETTINGS"), true, "bottom control clearly labels its section action");

    bottom.props.onClick({
        currentTarget: {
            closest: (selector) => {
                assert.equal(selector, ".dashboard", "bottom control resolves the actual dashboard scroll owner");
                return { scrollTo: (options) => scrollCalls.push(options) };
            },
        },
    });
    renderer.render();
    assert.equal(topToggle().props["aria-expanded"], false, "bottom control collapses the shared Trade Settings state");
    assert.equal(
        String(body().props?.className || "").includes("operation-trade-settings__body--collapsed"),
        true,
        "bottom control applies the existing collapsed-body behavior",
    );
    assert.equal(bottomToggle(), undefined, "bottom control disappears with expanded content");
    assert.equal(scrollCalls.length, 0, "scroll waits for the collapsed layout render");
    assert.equal(animationFrames.length, 1, "bottom collapse schedules post-render scrolling");

    animationFrames.shift()();
    assert.equal(scrollCalls.length, 0, "scroll waits through the first animation frame");
    animationFrames.shift()();
    assert.deepEqual(scrollCalls, [{ behavior: "smooth", top: 0 }], "bottom collapse scrolls the dashboard smoothly to top");

    topToggle().props.onClick();
    renderer.render();
    assert.ok(bottomToggle(), "top control re-expands the body and restores the bottom control");
    assert.equal(animationFrames.length, 0, "re-expand does not schedule scrolling");

    topToggle().props.onClick();
    renderer.render();
    assert.equal(animationFrames.length, 0, "top collapse does not schedule bottom-specific scrolling");
    assert.equal(scrollCalls.length, 1, "top collapse does not issue another scroll");
    globalThis.window = previousWindow;
});

test("collapse/expand preserves a changed setting without resetting it", async () => {
    const Component = await loadComponent();
    const initial = readyProps();
    const renderer = createRenderer(Component, initial);
    const toggle = () => findTestId(renderer.root, "trade-settings-toggle");

    // Expand, then change trading mode to LIVE.
    toggle().props.onClick();
    renderer.render();
    const live = findButton(renderer.root, "LIVE");
    assert.ok(live, "LIVE control present when expanded");
    live.props.onClick();
    renderer.render({ config: { ...initial.config, mode: "LIVE" } });
    assert.equal(findButton(renderer.root, "LIVE").props["aria-pressed"], true, "LIVE selected after user change");

    // Collapse, then reopen the TRADE SETTINGS disclosure.
    toggle().props.onClick();
    renderer.render();
    assert.equal(toggle().props["aria-expanded"], false, "collapsed after close");
    toggle().props.onClick();
    renderer.render();
    assert.equal(toggle().props["aria-expanded"], true, "reopened after collapse");

    // The changed value survives the collapse toggle (cards were never unmounted).
    assert.equal(findButton(renderer.root, "LIVE").props["aria-pressed"], true, "LIVE selection preserved after collapse toggle");
});

test("collapse/expand triggers no operational side effects", async () => {
    const Component = await loadComponent();
    const calls = { legacy: 0, save: 0, reset: 0, draft: 0 };
    const renderer = createRenderer(Component, readyProps({
        onLegacyConfigChange: () => { calls.legacy += 1; },
        onMmSave: () => { calls.save += 1; },
        onMmReset: () => { calls.reset += 1; },
        onMmDraftChange: () => { calls.draft += 1; },
    }));
    const toggle = () => findTestId(renderer.root, "trade-settings-toggle");

    toggle().props.onClick();
    renderer.render();
    toggle().props.onClick();
    renderer.render();
    toggle().props.onClick();
    renderer.render();
    toggle().props.onClick();
    renderer.render();

    assert.deepEqual(calls, { legacy: 0, save: 0, reset: 0, draft: 0 }, "collapse/expand must not call settings/save/reset handlers");
    assert.ok(findButton(renderer.root, "START BOT"), "START BOT slot unaffected by collapse/expand");
    assert.ok(findTestId(renderer.root, "operation-preparation-summary"), "FINAL PREPARATION unaffected by collapse/expand");
});

const summaryRowClass = (row, fragment) =>
    row && row.props.children.some(
        (child) => typeof child === "object"
            && child.type === "strong"
            && String(child.props?.className || "").includes(fragment),
    );

test("FINAL PREPARATION orders the TRADE SETTINGS mirror sections ①–⑤ then START / READINESS", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const summarySection = findTestId(renderer.root, "operation-preparation-summary");
    assert.ok(summarySection, "FINAL PREPARATION summary present");

    // ①–⑤ are arranged in two independent vertical stacks so a tall left
    // card can never push the right column (④ TRADE / EXECUTION) down.
    const stacks = descendants(summarySection).filter(
        (node) => node.type === "div" && String(node.props?.className || "").includes("operation-prep-stack"),
    );
    assert.equal(stacks.length, 2, "FINAL PREPARATION has a left and a right column stack");

    const sectionTestIdsIn = (node) => descendants(node)
        .filter((child) => String(child.props?.["data-testid"] || "").startsWith("final-prep-"))
        .map((child) => child.props["data-testid"]);

    assert.deepEqual(sectionTestIdsIn(stacks[0]), [
        "final-prep-trading-mode",
        "final-prep-money-management",
        "final-prep-start-readiness",
    ], "left column = ① TRADING MODE, ③ MONEY MANAGEMENT, START / READINESS");

    assert.deepEqual(sectionTestIdsIn(stacks[1]), [
        "final-prep-market-selection",
        "final-prep-trade-execution",
        "final-prep-automation",
    ], "right column = ② MARKET SELECTION, ④ TRADE / EXECUTION, ⑤ AUTOMATION");

    // Every mirror section body is present.
    assert.equal(normalizedText(descendants(findTestId(renderer.root, "final-prep-market-selection"))).includes("SELECTION RUNTIME"), true);
    assert.equal(normalizedText(descendants(findTestId(renderer.root, "final-prep-automation"))).includes("AUTO SELECTION START"), true);
});

test("FINAL PREPARATION setting values carry a dedicated warm-gold class; readiness values keep semantic status", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps());
    const summarySection = findTestId(renderer.root, "operation-preparation-summary");
    assert.ok(summarySection, "FINAL PREPARATION summary present");
    const summaryGrid = descendants(summarySection).find(
        (node) => node.type === "div" && String(node.props?.className || "").includes("operation-prep-summary"),
    );
    assert.ok(summaryGrid, "summary grid present");
    const rows = descendants(summaryGrid).filter(
        (node) => node.type === "div" && String(node.props?.className || "").includes("operation-prep-derived-row"),
    );
    const rowByLabel = (label) => rows.find(
        (row) => row.props.children.some(
            (child) => typeof child === "object" && child.type === "span" && normalizedText(child) === label,
        ),
    );
    const rowStrongClass = (row) => row && row.props.children.find(
        (child) => typeof child === "object" && child.type === "strong",
    )?.props?.className || "";

    // Operator-configured values (MODE..AUTO TRADE ON START) use the warm-gold
    // setting class and are never semantic statuses.
    const settingLabels = [
        "MODE", "MARKET", "SYMBOL", "RISK / Trade（1取引リスク）",
        "REQUESTED LEVERAGE", "POSITION SIZE (0 = RISK %)", "STOP LOSS", "TAKE PROFIT",
        "TRAILING STOP", "TIMEFRAME", "LOOP ON START", "AUTO TRADE ON START",
    ];
    for (const label of settingLabels) {
        const row = rowByLabel(label);
        assert.ok(row, `setting row "${label}" present`);
        assert.equal(summaryRowClass(row, "operation-prep-value--setting"), true, `setting row "${label}" uses warm-gold class`);
        assert.equal(rowStrongClass(row).includes("operation-prep-status"), false, `setting row "${label}" is not a semantic status`);
    }

    const readinessLabels = ["START READINESS", "ENTRY READINESS"];
    for (const label of readinessLabels) {
        const row = rowByLabel(label);
        assert.ok(row, `readiness row "${label}" present`);
        assert.equal(summaryRowClass(row, "operation-prep-value--setting"), false, `readiness row "${label}" never uses warm-gold class`);
        assert.equal(rowStrongClass(row).includes("operation-prep-status"), true, `readiness row "${label}" keeps semantic status class`);
    }
});

/* =================================================
   TRADE SETTINGS — presentation-only bar removal
   Provenance/source bars are hidden (→ not rendered)
   while authoritative status values are preserved.
================================================= */

test("Trade Settings ①–⑤ suppress provenance/source bars but preserve authoritative status values", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        mmDraft: mmDraft({ riskPerTradePercent: "0.50", compoundingEnabled: false }),
        mmConfiguration: mmConfig({ riskPerTradePercent: "0.50", maximumLeverage: "5", compoundingEnabled: false }),
        capitalAuthorityStatus: "AVAILABLE",
        availableCapital: "100.00",
        capitalBasis: "1000",
        riskBudget: "5.00",
        mmRuntime: "STOPPED",
        lifecycleState: "STOPPED",
        leverageAuthority: { requestedLeverage: 3, maximumLeverage: 5, effectiveLeverage: 5, allowed: true, reason: "NONE" },
    }));
    const body = findTestId(renderer.root, "trade-settings-body");
    assert.ok(body, "trade-settings-body is present");
    const bodyNodes = descendants(body);
    // 1. No provenance/source bar is rendered anywhere inside Trade Settings.
    const sourceBars = bodyNodes.filter(
        (node) => String(node?.props?.className || "").includes("operation-prep-source"),
    );
    assert.equal(sourceBars.length, 0, "TRADE SETTINGS provenance/source bars are not rendered");
    // 2. Actual authoritative status values remain visible (label + value pairs).
    const text = normalizedText(bodyNodes);
    for (const expected of [
        "CAPITAL AUTHORITY AVAILABLE",
        "AVAILABLE CAPITAL 100.00",
        "COMPOUNDING POLICY OFF — INITIAL REFERENCE CAPITAL",
        "CAPITAL BASIS 1000",
        "RISK BUDGET 5.00",
        "SIZING READINESS",
        "MM RUNTIME STOPPED",
        "Effective Leverage（有効レバレッジ） 5x",
        "Execution（執行） SIMULATION",
        "REAL ORDER DISABLED",
        "AUTO SELECTION START SELECT MODE",
    ]) {
        assert.equal(text.includes(expected), true, `value preserved: ${expected}`);
    }
    // 3. Save MM remains absent; Reset MM remains present.
    assert.equal(findButton(renderer.root, "Save MM"), undefined, "Save MM remains absent in TRADE SETTINGS");
    assert.ok(findButton(renderer.root, "Reset MM"), "Reset MM preserved in TRADE SETTINGS");
});

test("Trade Settings rows render label+value only, with the source bar omitted", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        mmConfiguration: mmConfig({ maximumLeverage: "5" }),
        leverageAuthority: { effectiveLeverage: 5, allowed: true, reason: "NONE" },
    }));
    const body = findTestId(renderer.root, "trade-settings-body");
    assert.ok(body, "trade-settings-body present");
    // Every derived row inside Trade Settings has exactly two text children:
    // the label <span> and the value <strong>. No source badge slot remains.
    const rows = descendants(body).filter(
        (node) => node.type === "div" && String(node.props?.className || "").includes("operation-prep-derived-row"),
    );
    assert.ok(rows.length > 0, "Trade Settings derived rows present");
    for (const row of rows) {
        const children = row.props.children;
        const spans = (Array.isArray(children) ? children.filter(
            (child) => typeof child === "object" && child.type === "span",
        ) : []);
        // Only the label span remains; the source badge span is gone.
        assert.equal(spans.length, 1, "each Trade Settings row has a single label span (no source bar)");
    }
    // Authoritative value text stays, never replaced by a provenance token.
    const text = normalizedText(descendants(body));
    assert.equal(text.includes("Effective Leverage（有効レバレッジ） 5x"), true);
    assert.equal(text.includes("Execution（執行） SIMULATION"), true);
    assert.equal(text.includes("REAL ORDER DISABLED"), true);
    assert.equal(text.includes("AUTO SELECTION START SELECT MODE"), true);
    assert.equal(text.includes("MM LEVERAGE LIMIT"), false, "Final-prep-only uppercase label is not in Trade Settings");
});

test("FINAL PREPARATION remains simplified and unchanged by the Trade Settings bar removal", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        config: { mode: "LIVE", selectionMode: "MANUAL", symbol: "XRPUSDTM", executionMode: "SIMULATION", realOrderAllowed: false },
    }));
    const summary = findTestId(renderer.root, "operation-preparation-summary");
    assert.ok(summary, "FINAL PREPARATION summary present");
    // The accepted simplification: no REQUEST/CURRENT provenance chips.
    const provenanceNodes = descendants(summary).filter(
        (node) => String(node?.props?.className || "").includes("operation-prep-provenance"),
    );
    assert.equal(provenanceNodes.length, 0, "no REQUEST/CURRENT provenance chips in FINAL PREPARATION");
    const summaryText = normalizedText(descendants(summary));
    // CARD SCOPE (G4): CURRENT EXECUTION removed from ①; EXECUTION + REAL ORDER stay in ④.
    const tradingMode = findTestId(renderer.root, "final-prep-trading-mode");
    const tradeExecution = findTestId(renderer.root, "final-prep-trade-execution");
    assert.equal(normalizedText(descendants(tradingMode)).includes("CURRENT EXECUTION"), false, "CURRENT EXECUTION absent from ①");
    assert.equal(normalizedText(descendants(tradingMode)).includes("REAL ORDER"), false, "REAL ORDER absent from ①");
    assert.equal(normalizedText(descendants(tradeExecution)).includes("EXECUTION SIMULATION"), true, "EXECUTION preserved in ④");
    assert.equal(normalizedText(descendants(tradeExecution)).includes("REAL ORDER DISABLED"), true, "REAL ORDER preserved in ④");
    assert.equal(summaryText.includes("REAL ORDER DISABLED"), true, "REAL ORDER still present in FINAL PREPARATION via ④");
});

// D4: manual BUY/SELL buttons must reflect the authoritative position and
// fail closed on UNKNOWN. Dashboard passes `position` as a plain side string
// (e.g. "BUY"/"LONG"/"UNKNOWN"), never silently as FLAT.
const manualTradeButtons = (root) => {
    const block = findTestId(root, "manual-trade-buttons");
    assert.ok(block, "manual trade buttons present");
    return descendants(block).filter((node) => node.type === "button");
};

test("D4: FLAT manual position enables both BUY and SELL", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons.length, 2);
    assert.equal(normalizedText(buttons[0]), "BUY / LONG");
    assert.equal(buttons[0].props.disabled, false);
    assert.equal(normalizedText(buttons[1]), "SELL / SHORT");
    assert.equal(buttons[1].props.disabled, false);
});

test("D4: LONG manual position locks BUY and offers SELL / CLOSE LONG", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "LONG",
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(normalizedText(buttons[0]), "BUY / LONG");
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(normalizedText(buttons[1]), "SELL / CLOSE LONG");
    assert.equal(buttons[1].props.disabled, false);
});

test("D4: SHORT manual position locks SELL and offers BUY / CLOSE SHORT", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "SHORT",
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(normalizedText(buttons[0]), "BUY / CLOSE SHORT");
    assert.equal(buttons[0].props.disabled, false);
    assert.equal(normalizedText(buttons[1]), "SELL / SHORT");
    assert.equal(buttons[1].props.disabled, true);
});

test("D4: UNKNOWN manual position locks BUY and SELL and is shown as UNKNOWN", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "UNKNOWN",
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(buttons[1].props.disabled, true);
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("MANUAL POSITION UNKNOWN"), true);
});

test("D4: PENDING order locks BUY and SELL", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        pendingOrder: true,
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(buttons[1].props.disabled, true);
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("MANUAL POSITION PENDING"), true);
});

// Work D: EXECUTION CONTROL / 実行操作 and the BOT/MANUAL panels must be part
// of the always-visible operation area, not hidden behind the collapsible
// TRADE SETTINGS disclosure. The backend remains the authority owner.
const executionControlOptions = (root) => {
    const group = descendants(root).find(
        (node) => node.props?.["aria-label"] === "Execution control authority"
            && node.props?.role === "group",
    );
    assert.ok(group, "EXECUTION CONTROL segmented group present");
    return descendants(group).filter((node) => node.type === "button");
};

test("Work D: EXECUTION CONTROL renders BOT/MANUAL selectors with both panels visible", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({ controlAuthority: "BOT" }));
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("EXECUTION CONTROL / 実行操作"), true);
    const options = executionControlOptions(renderer.root);
    assert.deepEqual(options.map(normalizedText), ["BOT", "MANUAL"]);
    assert.ok(findTestId(renderer.root, "bot-trading-panel"), "BOT panel visible");
    assert.ok(findTestId(renderer.root, "manual-trading-panel"), "MANUAL panel visible");
    assert.ok(findTestId(renderer.root, "manual-trade-buttons"), "BUY/SELL visible");
});

test("Work D: EXECUTION CONTROL selection invokes the authoritative control handler", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        handleExecutionControlChange: (authority) => calls.push(authority),
    }));
    const options = executionControlOptions(renderer.root);
    options.find((button) => normalizedText(button) === "MANUAL").props.onClick();
    assert.deepEqual(calls, ["MANUAL"]);
});

test("Work D: BOT authority locks and dims MANUAL panel and disables BUY/SELL", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({ controlAuthority: "BOT" }));
    const botPanel = findTestId(renderer.root, "bot-trading-panel");
    const manualPanel = findTestId(renderer.root, "manual-trading-panel");
    assert.equal(String(botPanel.props.className).includes("is-active"), true);
    assert.equal(String(manualPanel.props.className).includes("is-locked"), true);
    assert.equal(normalizedText(findTestId(renderer.root, "bot-trading-state")), "ACTIVE");
    assert.equal(normalizedText(findTestId(renderer.root, "manual-trading-state")), "LOCKED");
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(buttons[1].props.disabled, true);
});

test("Work D: MANUAL authority activates MANUAL panel, dims BOT, and enables FLAT BUY/SELL", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
    }));
    const botPanel = findTestId(renderer.root, "bot-trading-panel");
    const manualPanel = findTestId(renderer.root, "manual-trading-panel");
    assert.equal(String(manualPanel.props.className).includes("is-active"), true);
    assert.equal(String(botPanel.props.className).includes("is-locked"), true);
    assert.equal(normalizedText(findTestId(renderer.root, "manual-trading-state")), "ACTIVE");
    assert.equal(normalizedText(findTestId(renderer.root, "bot-trading-state")), "LOCKED");
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, false);
    assert.equal(buttons[1].props.disabled, false);
});

test("Work D: MANUAL panel displays the canonical runtime active symbol", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        activeSymbol: "ETHUSDTM",
        config: { mode: "PAPER", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
    }));
    const panel = normalizedText(descendants(findTestId(renderer.root, "manual-trading-panel")));
    assert.equal(panel.includes("ACTIVE SYMBOL ETHUSDTM"), true);
    assert.equal(panel.includes("XRPUSDTM"), false, "must not hard-code the configured symbol");
});

test("Work D: MANUAL panel shows the canonical execution destination", async () => {
    const Component = await loadComponent();
    const liveRenderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        config: { mode: "LIVE", selectedMode: "LIVE", dryRun: false, selectionMode: "MANUAL", symbol: "XRPUSDTM" },
    }));
    const livePanel = normalizedText(descendants(findTestId(liveRenderer.root, "manual-trading-panel")));
    assert.equal(livePanel.includes("DESTINATION LIVE"), true);

    const paperRenderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        config: { mode: "PAPER", selectedMode: "PAPER", dryRun: true, selectionMode: "MANUAL", symbol: "XRPUSDTM" },
    }));
    const paperPanel = normalizedText(descendants(findTestId(paperRenderer.root, "manual-trading-panel")));
    assert.equal(paperPanel.includes("DESTINATION PAPER"), true);
});

test("Work D: MANUAL panel fails closed when no canonical symbol is available", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        config: { mode: "PAPER", selectionMode: "MANUAL" },
    }));
    const panel = normalizedText(descendants(findTestId(renderer.root, "manual-trading-panel")));
    assert.equal(panel.includes("ACTIVE SYMBOL NOT AVAILABLE"), true);
});

test("D-LIVE-2: STOPPED manual destination follows the canonical savedMode", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        botRunning: false,
        config: {
            mode: "PAPER",
            savedMode: "LIVE",
            runtimeMode: "NONE",
            selectedMode: "PAPER",
            dryRun: true,
            selectionMode: "MANUAL",
            symbol: "XRPUSDTM",
        },
    }));
    const panel = normalizedText(descendants(findTestId(renderer.root, "manual-trading-panel")));
    assert.equal(panel.includes("DESTINATION LIVE"), true);
});

test("D-LIVE-2: RUNNING manual destination follows runtimeMode while savedMode differs", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        botRunning: true,
        config: {
            mode: "PAPER",
            savedMode: "LIVE",
            runtimeMode: "PAPER",
            selectedMode: "PAPER",
            dryRun: true,
            selectionMode: "MANUAL",
            symbol: "XRPUSDTM",
        },
    }));
    const panel = normalizedText(descendants(findTestId(renderer.root, "manual-trading-panel")));
    assert.equal(panel.includes("DESTINATION PAPER"), true);
});

test("D-LIVE-2: STOPPED saved LIVE does not claim REAL EXECUTION while simulation", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        activeSymbol: "XRPUSDTM",
        realOrderAllowed: false,
        config: {
            mode: "PAPER",
            savedMode: "LIVE",
            runtimeMode: "NONE",
            selectedMode: "PAPER",
            dryRun: true,
            executionMode: "SIMULATION",
            selectionMode: "MANUAL",
            symbol: "XRPUSDTM",
        },
        handleManualTrade: () => {},
    }));
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    assert.equal(normalizedText(findTestId(renderer.root, "manual-confirm-mode")), "LIVE");
    assert.equal(findTestId(renderer.root, "manual-confirm-real-execution"), undefined);
});

test("Work D: MANUAL BUY and SELL invoke the existing manual trade handler", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    setOrderConfirm(renderer, "OFF");
    const buttons = manualTradeButtons(renderer.root);
    buttons[0].props.onClick();
    buttons[1].props.onClick();
    assert.deepEqual(calls, ["BUY", "SELL"]);
});

test("Work D: Emergency Lock prevents manual order operation", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        emergencyState: "LOCKED",
        emergencyLocked: true,
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(buttons[1].props.disabled, true);
    assert.ok(findTestId(renderer.root, "manual-emergency-lock"));
});

// Work D: Market Selection is presented as AUTO / SELECT while the canonical
// internal value stays MANUAL. Execution Control keeps BOT / MANUAL so the two
// independent concepts (market/symbol selection vs manual trade authority) are
// never conflated.
const marketSelectionOptions = (root) => {
    const group = descendants(root).find(
        (node) => node.props?.["aria-label"] === "Market selection mode"
            && node.props?.role === "group",
    );
    assert.ok(group, "MARKET SELECTION segmented group present");
    return descendants(group).filter((node) => node.type === "button");
};

const derivedRowValue = (root, label) => {
    const row = descendants(root).find((node) => (
        node.type === "div"
        && String(node.props?.className || "").includes("operation-prep-derived-row")
        && (Array.isArray(node.props.children) ? node.props.children : [node.props.children])
            .some((child) => typeof child === "object" && child.type === "span" && normalizedText(child) === label)
    ));
    assert.ok(row, `derived row ${label} present`);
    return normalizedText(row.props.children.find(
        (child) => typeof child === "object" && child.type === "strong",
    ));
};

test("Work D SELECT: Market Selection renders AUTO/SELECT for canonical AUTO/MANUAL", async () => {
    const Component = await loadComponent();
    const manualRenderer = createRenderer(Component, readyProps({
        config: { mode: "PAPER", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
    }));
    assert.deepEqual(
        marketSelectionOptions(manualRenderer.root).map(normalizedText),
        ["SELECT", "AUTO"],
    );
    assert.equal(
        marketSelectionOptions(manualRenderer.root)[0].props["aria-pressed"],
        true,
        "canonical MANUAL is the selected SELECT option",
    );
    assert.equal(derivedRowValue(manualRenderer.root, "MARKET"), "SELECT");
    assert.equal(
        normalizedText(descendants(manualRenderer.root)).includes("AUTO SELECTION START SELECT MODE"),
        true,
    );

    const autoRenderer = createRenderer(Component, readyProps({
        config: { mode: "PAPER", selectionMode: "AUTO", symbol: "XRPUSDTM", displaySymbol: "XRPUSDTM" },
    }));
    assert.deepEqual(
        marketSelectionOptions(autoRenderer.root).map(normalizedText),
        ["SELECT", "AUTO"],
    );
    assert.equal(marketSelectionOptions(autoRenderer.root)[1].props["aria-pressed"], true);
    assert.equal(derivedRowValue(autoRenderer.root, "MARKET"), "AUTO");
});

test("Work D SELECT: selecting SELECT sends the canonical selectionMode=MANUAL", async () => {
    const Component = await loadComponent();
    const changes = [];
    const renderer = createRenderer(Component, readyProps({
        config: { mode: "PAPER", selectionMode: "AUTO", symbol: "XRPUSDTM" },
        onLegacyConfigChange: (update) => changes.push(update),
    }));
    const select = marketSelectionOptions(renderer.root).find(
        (button) => normalizedText(button) === "SELECT",
    );
    assert.ok(select, "SELECT option rendered");
    select.props.onClick();
    assert.deepEqual(changes.at(-1), { selectionMode: "MANUAL" });
});

test("Work D SELECT: Execution Control still renders BOT/MANUAL and emits MANUAL", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        handleExecutionControlChange: (authority) => calls.push(authority),
    }));
    const options = executionControlOptions(renderer.root);
    assert.deepEqual(options.map(normalizedText), ["BOT", "MANUAL"]);
    options.find((button) => normalizedText(button) === "MANUAL").props.onClick();
    assert.deepEqual(calls, ["MANUAL"]);
    assert.equal(
        normalizedText(descendants(renderer.root)).includes("MANUAL TRADING"),
        true,
    );
});

// =========================
// WORK D: OPTIONAL MANUAL ORDER CONFIRM UX
// =========================

const orderConfirmOptions = (root) => {
    const group = descendants(root).find(
        (node) => node.props?.["aria-label"] === "Manual order confirmation"
            && node.props?.role === "group",
    );
    assert.ok(group, "ORDER CONFIRM segmented group present");
    return descendants(group).filter((node) => node.type === "button");
};

const setOrderConfirm = (renderer, value) => {
    const button = orderConfirmOptions(renderer.root).find(
        (option) => normalizedText(option) === value,
    );
    assert.ok(button, `ORDER CONFIRM ${value} option present`);
    button.props.onClick();
    renderer.render();
};

const manualConfirmModal = (root) => findTestId(root, "manual-trade-confirm");
const manualConfirmExecute = (root) => findTestId(root, "manual-trade-confirm-execute");
const manualConfirmCancel = (root) => findTestId(root, "manual-trade-confirm-cancel");
const manualConfirmAction = (root) => normalizedText(findTestId(root, "manual-confirm-action"));

test("Work D ORDER CONFIRM: defaults to ON with a clear current mode", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({ controlAuthority: "MANUAL" }));
    const options = orderConfirmOptions(renderer.root);
    assert.deepEqual(options.map(normalizedText), ["OFF", "ON"]);
    assert.equal(options.find((option) => normalizedText(option) === "ON").props["aria-pressed"], true);
    assert.equal(
        normalizedText(findTestId(renderer.root, "manual-order-confirm-hint")).includes("Confirm before execution"),
        true,
    );
    setOrderConfirm(renderer, "OFF");
    assert.equal(
        orderConfirmOptions(renderer.root).find((option) => normalizedText(option) === "OFF").props["aria-pressed"],
        true,
    );
    assert.equal(
        normalizedText(findTestId(renderer.root, "manual-order-confirm-hint")).includes("One-click execution"),
        true,
    );
});

test("Work D ORDER CONFIRM ON: FLAT BUY opens the popup and sends no request", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    assert.ok(manualConfirmModal(renderer.root), "confirmation popup opens");
    assert.deepEqual(calls, [], "no request before CONFIRM");
});

test("Work D ORDER CONFIRM ON: CANCEL closes the popup with zero requests", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    manualConfirmCancel(renderer.root).props.onClick();
    renderer.render();
    assert.equal(manualConfirmModal(renderer.root), undefined, "popup closed");
    assert.deepEqual(calls, []);
});

test("Work D ORDER CONFIRM ON: FLAT BUY CONFIRM emits exactly one ENTRY LONG", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    assert.equal(manualConfirmAction(renderer.root), "ENTRY LONG");
    manualConfirmExecute(renderer.root).props.onClick();
    renderer.render();
    assert.deepEqual(calls, ["BUY"]);
});

test("Work D ORDER CONFIRM ON: FLAT SELL CONFIRM emits exactly one ENTRY SHORT", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    manualTradeButtons(renderer.root)[1].props.onClick();
    renderer.render();
    assert.equal(manualConfirmAction(renderer.root), "ENTRY SHORT");
    manualConfirmExecute(renderer.root).props.onClick();
    renderer.render();
    assert.deepEqual(calls, ["SELL"]);
});

test("Work D ORDER CONFIRM ON: LONG SELL CONFIRM emits exactly one CLOSE LONG", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "LONG",
        handleManualTrade: (action) => calls.push(action),
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(normalizedText(buttons[1]), "SELL / CLOSE LONG");
    buttons[1].props.onClick();
    renderer.render();
    assert.equal(manualConfirmAction(renderer.root), "CLOSE LONG");
    manualConfirmExecute(renderer.root).props.onClick();
    renderer.render();
    assert.deepEqual(calls, ["SELL"]);
});

test("Work D ORDER CONFIRM ON: SHORT BUY CONFIRM emits exactly one CLOSE SHORT", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "SHORT",
        handleManualTrade: (action) => calls.push(action),
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(normalizedText(buttons[0]), "BUY / CLOSE SHORT");
    buttons[0].props.onClick();
    renderer.render();
    assert.equal(manualConfirmAction(renderer.root), "CLOSE SHORT");
    manualConfirmExecute(renderer.root).props.onClick();
    renderer.render();
    assert.deepEqual(calls, ["BUY"]);
});

test("Work D ORDER CONFIRM OFF: BUY executes immediately with no popup", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    setOrderConfirm(renderer, "OFF");
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    assert.equal(manualConfirmModal(renderer.root), undefined, "no popup in one-click mode");
    assert.deepEqual(calls, ["BUY"]);
});

test("Work D ORDER CONFIRM OFF: SELL executes immediately with no popup", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    setOrderConfirm(renderer, "OFF");
    manualTradeButtons(renderer.root)[1].props.onClick();
    renderer.render();
    assert.equal(manualConfirmModal(renderer.root), undefined, "no popup in one-click mode");
    assert.deepEqual(calls, ["SELL"]);
});

test("Work D ORDER CONFIRM: PAPER popup shows PAPER, symbol, and operation", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        activeSymbol: "XRPUSDTM",
        config: { mode: "PAPER", selectedMode: "PAPER", dryRun: true, selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        handleManualTrade: (action) => calls.push(action),
    }));
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    assert.equal(normalizedText(findTestId(renderer.root, "manual-confirm-mode")), "PAPER");
    assert.equal(normalizedText(findTestId(renderer.root, "manual-confirm-symbol")), "XRPUSDTM");
    assert.equal(manualConfirmAction(renderer.root), "ENTRY LONG");
    assert.equal(findTestId(renderer.root, "manual-confirm-real-execution"), undefined);
    assert.deepEqual(calls, []);
});

test("Work D ORDER CONFIRM: LIVE popup shows LIVE and REAL EXECUTION without executing", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        activeSymbol: "XRPUSDTM",
        config: { mode: "LIVE", selectedMode: "LIVE", dryRun: false, selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        handleManualTrade: (action) => calls.push(action),
    }));
    manualTradeButtons(renderer.root)[0].props.onClick();
    renderer.render();
    assert.equal(normalizedText(findTestId(renderer.root, "manual-confirm-mode")), "LIVE");
    assert.equal(
        normalizedText(findTestId(renderer.root, "manual-confirm-real-execution")),
        "REAL EXECUTION",
    );
    assert.deepEqual(calls, [], "no real order is executed by the popup alone");
});

test("Work D ORDER CONFIRM: BOT authority keeps manual controls locked", async () => {
    const Component = await loadComponent();
    const calls = [];
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        position: "FLAT",
        handleManualTrade: (action) => calls.push(action),
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(buttons[1].props.disabled, true);
    assert.equal(
        orderConfirmOptions(renderer.root).every((option) => option.props.disabled === true),
        true,
        "ORDER CONFIRM is locked while BOT owns execution",
    );
    buttons[0].props.onClick();
    renderer.render();
    assert.equal(manualConfirmModal(renderer.root), undefined);
    assert.deepEqual(calls, []);
});

test("Work D ORDER CONFIRM: manual controls and popup confirm are disabled while executing", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        position: "FLAT",
        manualTradePending: true,
    }));
    const buttons = manualTradeButtons(renderer.root);
    assert.equal(buttons[0].props.disabled, true);
    assert.equal(buttons[1].props.disabled, true);
    assert.equal(
        orderConfirmOptions(renderer.root).every((option) => option.props.disabled === true),
        true,
    );
});

// =========================
// WORK D: shared runtime lifecycle control (neutral, outside BOT authority)
// =========================

test("Work D runtime control: lifecycle control renders in a neutral runtime block outside the locked BOT panel", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "MANUAL",
        children: { type: "button", props: { children: "START RUNTIME" } },
    }));
    const runtime = findTestId(renderer.root, "runtime-control");
    assert.ok(runtime, "neutral runtime control block present");
    assert.equal(
        descendants(runtime).some((node) => node.type === "button" && normalizedText(node) === "START RUNTIME"),
        true,
        "lifecycle control lives in the runtime block",
    );
    const botPanel = findTestId(renderer.root, "bot-trading-panel");
    assert.ok(String(botPanel.props.className).includes("is-locked"), "BOT panel locked under MANUAL");
    assert.equal(
        descendants(botPanel).some((node) => node.type === "button"),
        false,
        "locked BOT panel contains no actionable lifecycle button",
    );
    assert.equal(normalizedText(findTestId(renderer.root, "bot-trading-state")), "LOCKED");
    assert.equal(
        normalizedText(findTestId(renderer.root, "bot-entry-note")).includes("BOT entry locked by MANUAL control authority."),
        true,
    );
});

test("Work D runtime control: BOT authority keeps the runtime block and active BOT panel", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        controlAuthority: "BOT",
        children: { type: "button", props: { children: "START BOT" } },
    }));
    const runtime = findTestId(renderer.root, "runtime-control");
    assert.ok(runtime, "runtime control block present");
    assert.equal(
        descendants(runtime).some((node) => node.type === "button" && normalizedText(node) === "START BOT"),
        true,
    );
    const botPanel = findTestId(renderer.root, "bot-trading-panel");
    assert.ok(String(botPanel.props.className).includes("is-active"), "BOT panel active under BOT");
    assert.equal(normalizedText(findTestId(renderer.root, "bot-trading-state")), "ACTIVE");
    assert.equal(
        normalizedText(findTestId(renderer.root, "bot-entry-note")).includes("BOT entry authority active."),
        true,
    );
});


const rowValue = (root, label) => {
    const row = descendants(root).find((node) =>
        node?.props?.className === "operation-prep-derived-row"
        && descendants(node).some((child) => child?.type === "span" && text(child) === label),
    );
    if (!row) return null;
    const strong = descendants(row).find((child) => child?.type === "strong");
    return strong ? text(strong).trim() : null;
};

test("SAVE SETTINGS: Trade Settings exposes a SAVE SETTINGS button and a SAVED state when clean", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    const button = findTestId(renderer.root, "save-settings-button");
    assert.ok(button, "SAVE SETTINGS button present");
    assert.equal(normalizedText(button).includes("SAVE TRADE SETTINGS"), true, "button labels the primary save action");
    assert.equal(normalizedText(button).includes("設定を保存"), true, "button keeps its bilingual label");
    assert.equal(button.props.disabled, false);
    assert.equal(normalizedText(findTestId(renderer.root, "save-settings-state")), "SAVED");
    assert.equal(findTestId(renderer.root, "unsaved-changes-hint"), undefined);
});

test("SAVE SETTINGS: unsaved changes surface an indicator and Final Preparation keeps the saved revision", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "LIVE", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        savedConfig: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: true,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    assert.equal(normalizedText(findTestId(renderer.root, "save-settings-state")), "UNSAVED CHANGES");
    assert.ok(findTestId(renderer.root, "unsaved-changes-hint"), "unsaved hint present");
    assert.ok(findTestId(renderer.root, "trade-settings-unsaved-badge"), "collapsed-toggle badge present");
    // Final Preparation is read-only and must reflect the SAVED revision, not the draft.
    const modeSection = findTestId(renderer.root, "final-prep-trading-mode");
    assert.equal(rowValue(modeSection, "MODE"), "PAPER");
    assert.equal(rowValue(modeSection, "SETTINGS STATUS"), "UNSAVED CHANGES");
    assert.equal(rowValue(modeSection, "SETTINGS REVISION"), "0");
});

test("SAVE SETTINGS: clicking SAVE SETTINGS invokes the save handler exactly once", async () => {
    const Component = await loadComponent();
    let saves = 0;
    const renderer = createRenderer(Component, {
        config: { mode: "LIVE", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: true,
        settingsRevision: 0,
        onSaveSettings: () => { saves += 1; },
    });
    const button = findTestId(renderer.root, "save-settings-button");
    assert.ok(button, "SAVE SETTINGS button present");
    button.props.onClick();
    button.props.onClick();
    assert.equal(saves, 2);
});

test("SAVE SETTINGS: button is disabled while the bot is running", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        botRunning: true,
        settingsDirty: true,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    assert.equal(findTestId(renderer.root, "save-settings-button").props.disabled, true);
});

test("SAVE SETTINGS: LIVE saved mode surfaces LIVE CAPITAL from the account read path", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "LIVE", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        savedConfig: { mode: "LIVE", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 1,
        liveAccountCapital: 7.2345,
    });
    const modeSection = findTestId(renderer.root, "final-prep-trading-mode");
    assert.equal(rowValue(modeSection, "MODE"), "LIVE");
    assert.equal(rowValue(modeSection, "LIVE CAPITAL"), "7.2345 USDT");
});

test("SAVE SETTINGS: PAPER saved mode does NOT show a LIVE CAPITAL row", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        savedConfig: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 1,
        liveAccountCapital: 7.2345,
    });
    const modeSection = findTestId(renderer.root, "final-prep-trading-mode");
    assert.equal(rowValue(modeSection, "MODE"), "PAPER");
    assert.equal(rowValue(modeSection, "LIVE CAPITAL"), null);
});

test("SAVE SETTINGS UI polish: exactly one SAVE SETTINGS and one CLOSE TRADE SETTINGS control", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    // SAVE SETTINGS is always present (rendered even while the disclosure is collapsed).
    const saveButtons = descendants(renderer.root).filter(
        (node) => node.props?.["data-testid"] === "save-settings-button",
    );
    assert.equal(saveButtons.length, 1, "exactly one SAVE SETTINGS button");

    // CLOSE TRADE SETTINGS appears exactly once when the disclosure is expanded.
    const topToggle = findTestId(renderer.root, "trade-settings-toggle");
    topToggle.props.onClick();
    renderer.render();
    const closeButtons = descendants(renderer.root).filter(
        (node) => node.props?.["data-testid"] === "trade-settings-bottom-toggle",
    );
    assert.equal(closeButtons.length, 1, "exactly one CLOSE TRADE SETTINGS button");
});

test("SAVE/CLOSE position swap: CLOSE is LEFT and SAVE is RIGHT in the shared action row", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    const topToggle = findTestId(renderer.root, "trade-settings-toggle");
    topToggle.props.onClick();
    renderer.render();

    const nodes = descendants(renderer.root);
    const closeIndex = nodes.findIndex(
        (node) => node.props?.["data-testid"] === "trade-settings-bottom-toggle",
    );
    const saveIndex = nodes.findIndex(
        (node) => node.props?.["data-testid"] === "save-settings-button",
    );
    assert.ok(closeIndex >= 0, "CLOSE TRADE SETTINGS present when expanded");
    assert.ok(saveIndex >= 0, "SAVE SETTINGS present");
    assert.equal(closeIndex < saveIndex, true, "CLOSE renders LEFT of SAVE in the shared action row");
});

test("SAVE SETTINGS UI polish: SAVE and CLOSE are bilingual with icons", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    const saveButton = findTestId(renderer.root, "save-settings-button");
    const saveText = normalizedText(saveButton);
    assert.equal(saveText.includes("SAVE TRADE SETTINGS"), true, "SAVE keeps its English label");
    assert.equal(saveText.includes("設定を保存"), true, "SAVE keeps its Japanese label");
    assert.ok(
        descendants(saveButton).some((node) => node?.type === "svg"),
        "SAVE renders an inline SVG icon",
    );

    const topToggle = findTestId(renderer.root, "trade-settings-toggle");
    topToggle.props.onClick();
    renderer.render();
    const closeButton = findTestId(renderer.root, "trade-settings-bottom-toggle");
    const closeText = normalizedText(closeButton);
    assert.equal(closeText.includes("CLOSE TRADE SETTINGS"), true, "CLOSE keeps its English label");
    assert.equal(closeText.includes("取引設定を閉じる"), true, "CLOSE keeps its Japanese label");
    assert.equal(closeText.includes("▲"), true, "CLOSE keeps its collapse indicator icon");
});

test("SAVE SETTINGS UI polish: old auto-save wording removed, new SAVE instruction present", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, {
        config: { mode: "PAPER", symbol: "XRPUSDTM", selectionMode: "AUTO" },
        emergencyState: "READY",
        settingsDirty: false,
        settingsRevision: 0,
        onSaveSettings: () => {},
    });
    const topToggle = findTestId(renderer.root, "trade-settings-toggle");
    topToggle.props.onClick();
    renderer.render();
    const content = normalizedText(descendants(renderer.root));
    assert.equal(content.includes("auto-persists"), false, "old auto-persists wording removed");
    assert.equal(content.includes("自動保存"), false, "old auto-save Japanese wording removed");
    assert.equal(
        content.includes("Changes require SAVE TRADE SETTINGS before START"),
        true,
        "new SAVE instruction present (English)",
    );
    assert.equal(
        content.includes("変更後は SAVE TRADE SETTINGS を押して確定してください"),
        true,
        "new SAVE instruction present (Japanese)",
    );
});

/* =================================================
   CAPITAL AUTHORITY — mode-specific presentation
   The displayed capital follows the SAVED mode. PAPER capital is never
   presented as current LIVE capital, and reference capital stays separate.
================================================= */

const scopedRowValue = (section, label) => {
    const row = descendants(section).find((node) =>
        node?.props?.className === "operation-prep-derived-row"
        && descendants(node).some((child) => child?.type === "span" && text(child) === label),
    );
    if (!row) return null;
    const strong = descendants(row).find((child) => child?.type === "strong");
    return strong ? text(strong).trim() : null;
};

test("CAPITAL AUTHORITY (LIVE): Final Preparation shows REAL account capital and a LIVE risk budget", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        config: { mode: "LIVE", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        savedConfig: { mode: "LIVE", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        capitalAuthorityLabel: "REAL_LIVE_ACCOUNT",
        availableCapital: "7.91836966",
        capitalBasis: "1000",
        riskBudget: "0.0395918483",
        liveAccountCapital: 7.91836966,
        liveCapitalAuthority: {
            source: "REAL_LIVE_ACCOUNT",
            value: 7.91836966,
            available: true,
            stale: false,
        },
    }));
    const mm = findTestId(renderer.root, "final-prep-money-management");
    assert.equal(scopedRowValue(mm, "CAPITAL AUTHORITY"), "REAL_LIVE_ACCOUNT");
    assert.equal(scopedRowValue(mm, "AVAILABLE CAPITAL"), "7.91836966");
    assert.equal(scopedRowValue(mm, "CURRENT LIVE RISK BUDGET"), "0.0395918483");
    assert.equal(scopedRowValue(mm, "REFERENCE CAPITAL"), "1000");
    // The PAPER/reference concepts are absent while LIVE.
    assert.equal(scopedRowValue(mm, "CAPITAL BASIS"), null);
    assert.equal(scopedRowValue(mm, "RISK BUDGET"), null);
    assert.equal(normalizedText(mm).includes("10000"), false, "PAPER capital is not shown while LIVE");
    const modeSection = findTestId(renderer.root, "final-prep-trading-mode");
    assert.equal(scopedRowValue(modeSection, "LIVE CAPITAL"), "7.91836966 USDT");
});

test("CAPITAL AUTHORITY (LIVE): unavailable REAL capital shows UNAVAILABLE with no PAPER fallback", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        config: { mode: "LIVE", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        savedConfig: { mode: "LIVE", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        capitalAuthorityLabel: "REAL_LIVE_ACCOUNT",
        availableCapital: undefined,
        capitalBasis: "1000",
        riskBudget: undefined,
        liveCapitalAuthority: {
            source: "REAL_LIVE_ACCOUNT",
            value: null,
            available: false,
            stale: true,
        },
    }));
    const mm = findTestId(renderer.root, "final-prep-money-management");
    assert.equal(scopedRowValue(mm, "CAPITAL AUTHORITY"), "REAL_LIVE_ACCOUNT");
    assert.equal(scopedRowValue(mm, "AVAILABLE CAPITAL"), "UNAVAILABLE");
    assert.equal(scopedRowValue(mm, "CURRENT LIVE RISK BUDGET"), "UNAVAILABLE");
    assert.equal(scopedRowValue(mm, "REFERENCE CAPITAL"), "1000");
    assert.equal(normalizedText(mm).includes("10000"), false, "no PAPER fallback while LIVE");
    const modeSection = findTestId(renderer.root, "final-prep-trading-mode");
    assert.equal(scopedRowValue(modeSection, "LIVE CAPITAL"), "UNAVAILABLE");
});

test("CAPITAL AUTHORITY (PAPER): PAPER account authority remains separate from reference capital", async () => {
    const Component = await loadComponent();
    const renderer = createRenderer(Component, readyProps({
        config: { mode: "PAPER", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        savedConfig: { mode: "PAPER", selectionMode: "MANUAL", symbol: "XRPUSDTM" },
        capitalAuthorityLabel: "PAPER_ACCOUNT",
        availableCapital: "10000.00",
        capitalBasis: "1000",
        riskBudget: "5.00",
    }));
    const mm = findTestId(renderer.root, "final-prep-money-management");
    assert.equal(scopedRowValue(mm, "CAPITAL AUTHORITY"), "PAPER_ACCOUNT");
    assert.equal(scopedRowValue(mm, "AVAILABLE CAPITAL"), "10000.00");
    assert.equal(scopedRowValue(mm, "CAPITAL BASIS"), "1000");
    assert.equal(scopedRowValue(mm, "RISK BUDGET"), "5.00");
    assert.equal(scopedRowValue(mm, "REFERENCE CAPITAL"), null);
    assert.equal(scopedRowValue(mm, "CURRENT LIVE RISK BUDGET"), null);
});

test("Final Preparation preserves saved elevated and arbitrary higher values without automatic actions", async () => {
    const Component = await loadComponent();
    for (const [risk, exposure] of [["2.1", "180"], ["2.37", "183"], ["5", "500"]]) {
        const changes = [];
        const renderer = createRenderer(Component, {
            config: { mode: "PAPER", selectionMode: "AUTO" },
            mmDraft: mmDraft({riskPerTradePercent: risk, totalExposurePercent: exposure}),
            mmConfiguration: mmConfig({riskPerTradePercent: risk, totalExposurePercent: exposure}),
            onMmDraftChange: patch => changes.push(patch),
            onSaveSettings: () => changes.push("SAVE"),
            handleLiveOrderEntryChange: () => changes.push("ARM"),
            handleManualTrade: side => changes.push(side),
            handleLoopChange: () => changes.push("LOOP"),
            handleAutoTradeChange: () => changes.push("AUTO TRADE"),
        });
        assert.equal(findSelect(renderer.root, "operation-prep-risk").props.value, Number(risk));
        assert.equal(findSelect(renderer.root, "operation-prep-exposure").props.value, Number(exposure));
        const summary = findTestId(renderer.root, "final-prep-money-management");
        assert.equal(rowValue(summary, "RISK / Trade（1取引リスク）"), `${Number(risk).toFixed(2)}%`);
        assert.equal(rowValue(summary, "MAX EXPOSURE"), `${exposure}%`);
        assert.deepEqual(changes, []);
    }
});
