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
    const code = transformed.code
        .replace('from "../runtime/StatusMetric.jsx";', `from "${pathToFileURL(metricStub).href}";`)
        .replace('from "../../features/prop-accounts/hyroSavedSnapshotApi.js";', `from "${pathToFileURL(apiStub).href}";`)
        .replace('from "../../features/prop-accounts/hyroObservationReadApi.js";', `from "${pathToFileURL(apiStub).href}";`)
        .replace('from "../../features/prop-accounts/propAccountStatusModel.js";', `from "${modelUrl}";`)
        .replace('from "../../features/prop-accounts/propAccountProviders.js";', `from "${providersUrl}";`)
        .replace('import "./prop-accounts.css";', `import "${pathToFileURL(cssStub).href}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=prop-account-status-view`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const fixtureStatus = () => buildPropAccountStatus({ providerId: "DEMO_PROP_FIXTURE" });

test("PROP view renders provider selector, financial grid, challenge and runtime", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, {
        initialStatus: fixtureStatus(),
        includeTestProvider: true,
    }));
    assert.match(html, /Account Status（PROP口座）/);
    assert.match(html, /data-testid="prop-provider-selector"/);
    assert.match(html, /data-testid="prop-provider-option-hyrotrader"/);
    assert.match(html, /data-testid="prop-provider-option-demo_prop_fixture"/);
    assert.match(html, /data-testid="prop-financial-status"/);
    assert.match(html, /data-testid="prop-financial-grid"/);
    assert.match(html, /data-testid="prop-challenge-section"/);
    assert.match(html, /data-testid="prop-runtime-section"/);
    assert.match(html, /data-testid="prop-context-section"/);
});

test("PROP view marks historical equity as non-executable and never zero", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, { initialStatus: fixtureStatus() }));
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

test("PROP view renders an explicit unavailable state when observation is missing", async () => {
    const { default: View } = await loadView();
    const html = renderToStaticMarkup(createElement(View, {
        initialStatus: { availability: "UNAVAILABLE", reason: "PROP_OBSERVATION_UNAVAILABLE" },
    }));
    assert.match(html, /data-testid="prop-account-status-unavailable"/);
    assert.match(html, /PROP ACCOUNT STATUS UNAVAILABLE — PROP_OBSERVATION_UNAVAILABLE/);
});
