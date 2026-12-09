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

const panelUrl = new URL("./DevelopmentCommandPanel.jsx", import.meta.url);

const apiStub = moduleUrl([
    "export const CSRF_TOKEN_HEADER = 'X-TradingAI-CSRF';",
    "export const getDevelopmentCommandOverview = () => new Promise(() => {});",
    "export const getTasks = () => new Promise(() => {});",
    "export const getTask = () => new Promise(() => {});",
    "export const submitTask = () => new Promise(() => {});",
    "export const cancelTask = () => new Promise(() => {});",
    "export const getAgentStatus = () => new Promise(() => {});",
    "export const getAgentRuntimeStatus = () => new Promise(() => {});",
    "export const getBudgetStatus = () => new Promise(() => {});",
    "export const getSandboxAcceptance = () => new Promise(() => {});",
    "export const getRuntimeSweep = () => new Promise(() => {});",
    "export const getRuntimeEvidence = () => new Promise(() => {});",
    "export const getRuntimeReconciliation = () => new Promise(() => {});",
    "export const getBcIngestionStatus = () => new Promise(() => {});",
    "export const getHandoff = () => new Promise(() => {});",
    "export const getDevelopmentTasks = () => new Promise(() => {});",
    "export const getWorkstreamCoordination = () => new Promise(() => {});",
    "export const getRealAgentAcceptance = () => new Promise(() => {});",
    "export const getOperatorApprovalStatus = () => new Promise(() => {});",
    "export const requestOperatorApproval = () => new Promise(() => {});",
    "export const grantOperatorApproval = () => new Promise(() => {});",
    "export const rejectOperatorApproval = () => new Promise(() => {});",
    "export const describeDevelopmentCommandFailure = (error) => String(error?.message ?? error);",
    "export const classifyDevelopmentCommandFailure = () => 'UNKNOWN';",
    "export const FAILURE_LABEL = {};",
].join("\n"));

const operatorAuthStub = moduleUrl([
    "export const CSRF_TOKEN_HEADER = 'X-TradingAI-CSRF';",
    "export const readCsrfToken = () => '';",
].join(""));

async function loadPanelModule() {
    const dependencyRoot = globalThis.process.env.TRADINGAI_FRONTEND_NODE_MODULES;
    assert.ok(dependencyRoot, "TRADINGAI_FRONTEND_NODE_MODULES is required for JSX transformation");
    const vite = await import(pathToFileURL(join(dependencyRoot, "vite/dist/node/index.js")).href);
    const source = await readFile(panelUrl, "utf8");
    const transformed = await vite.transformWithOxc(source, panelUrl.pathname);
    const code = transformed.code
        .replace(/from\s+["']react\/jsx-runtime["']/g, `from "${jsxRuntimeUrl}"`)
        .replace(/from\s+["']react["']/g, `from "${reactUrl}"`)
        .replace(/from\s+["']\.\.\/\.\.\/api\/developmentCommandClient["']/g, `from "${apiStub}"`)
        .replace(/from\s+["']\.\.\/\.\.\/features\/auth\/operatorAuth\.js["']/g, `from "${operatorAuthStub}"`);
    const temporary = await mkdtemp("/tmp/dc-panel-test-");
    const output = join(temporary, "DevelopmentCommandPanel.mjs");
    await writeFile(output, code);
    const loaded = await import(`${pathToFileURL(output).href}?t=${Date.now()}`);
    return { loaded, cleanup: () => rm(temporary, { recursive: true, force: true }) };
}

test("a collapsed section keeps its probe panel unmounted", async () => {
    const { loaded, cleanup } = await loadPanelModule();
    try {
        const { Section } = loaded;
        const markup = renderToStaticMarkup(createElement(
            Section,
            { title: "DEVELOPMENT" },
            createElement("span", null, "SANDBOX PROBE TABLE"),
        ));
        assert.ok(markup.includes("DEVELOPMENT"), "the summary stays visible");
        assert.ok(!markup.includes("SANDBOX PROBE TABLE"),
            "a collapsed section must not mount (and therefore must not fetch) its body");
    } finally {
        await cleanup();
    }
});

test("a default-open section mounts its body immediately", async () => {
    const { loaded, cleanup } = await loadPanelModule();
    try {
        const { Section } = loaded;
        const markup = renderToStaticMarkup(createElement(
            Section,
            { title: "TASK CONTROL", defaultOpen: true },
            createElement("span", null, "TASK QUEUE / HISTORY"),
        ));
        assert.ok(markup.includes("TASK QUEUE / HISTORY"));
    } finally {
        await cleanup();
    }
});

test("the panel renders only the overview shell before any probe panel mounts", async () => {
    const { loaded, cleanup } = await loadPanelModule();
    try {
        const markup = renderToStaticMarkup(createElement(loaded.default));
        // First paint is the overview request only; every section body is empty.
        assert.ok(markup.includes("DEVELOPMENT COMMAND"));
        assert.ok(!markup.includes("SANDBOX PROBE TABLE"));
        assert.ok(!markup.includes("BC TEST INGESTION"));
        assert.ok(!markup.includes("Security boundary"));
    } finally {
        await cleanup();
    }
});
