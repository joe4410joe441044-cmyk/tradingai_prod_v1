import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

/**
 * WORK-FF-03-R1 — the PROP workspace notice must describe capabilities, not the
 * account type. A blanket "NORMAL-only" claim wrongly implies that the shared
 * market observation architecture cannot serve PROP instruments.
 */

const directory = dirname(fileURLToPath(import.meta.url));
const providerContextUrl = pathToFileURL(join(directory,
    "../../features/market-selection/providerMarketSelection.js")).href;
const moduleUrl = (source) => `data:text/javascript,${encodeURIComponent(source)}`;

const loadComponent = async (file, replacements = {}) => {
    const sourceUrl = new URL(file, import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".mi-prop-notice-"));
    const output = join(temporary, "Component.mjs");
    let code = transformed.code.replace(
        'from "../../features/market-selection/providerMarketSelection.js";',
        `from "${providerContextUrl}";`,
    );
    for (const [from, to] of Object.entries(replacements)) code = code.replace(from, to);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=${file}`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

const renderNotice = async (props = {}) => {
    const { default: Notice } = await loadComponent("./PropMarketAnalysisUnavailable.jsx");
    return renderToStaticMarkup(createElement(Notice, props));
};

test("R1-03 the PROP notice no longer claims a NORMAL-only market architecture", async () => {
    const html = await renderNotice();
    assert.ok(!html.includes("NORMAL-ONLY"));
    assert.ok(!html.includes("通常口座専用"));
    assert.ok(!html.includes("NOT APPLICABLE TO PROP"));
    // Public observations are a shared, read-only source, gated by compatibility.
    assert.ok(html.includes("SHARED PUBLIC DATA"));
    assert.ok(html.includes("銘柄互換性が確認された場合に限り"));
    // Instrument authority stays with the official provider universe.
    assert.ok(html.includes("PROP OFFICIAL UNIVERSE ONLY / PROP公式ユニバースのみ"));
});

test("R1-03 no Bybit dependency is introduced by the notice", async () => {
    const html = await renderNotice();
    assert.ok(!/bybit/i.test(html));
});

test("R1-03 accurate limitations survive the rewrite", async () => {
    const html = await renderNotice();
    assert.ok(html.includes("REPLAY / AI INTELLIGENCE"));
    assert.ok(html.includes("NOT AVAILABLE FOR THIS ACCOUNT / この口座では利用不可"));
    assert.ok(html.includes("READ-ONLY"));
});

test("R1-10 the provider name follows the supplied account context", async () => {
    const html = await renderNotice({ providerLabel: "FutureProp", executionVenue: "FUTUREPROP_MCP" });
    assert.ok(html.includes("FutureProp · PROP"));
    assert.ok(html.includes("FUTUREPROP_MCP"));
    // The supplied label replaces the account-mode default entirely.
    assert.ok(!html.includes("HyroTrader · PROP"));
    // The default keeps the resolved account-mode provider, never a bare guess.
    const fallback = await renderNotice();
    assert.ok(fallback.includes("HyroTrader · PROP"));
});

test("R1-11 order authority is never shown as granted", async () => {
    for (const html of [await renderNotice(), await renderNotice({ orderAuthority: true })]) {
        assert.ok(!/ORDER AUTHORITY \/ 注文権限<\/dt><dd>YES/.test(html));
    }
    assert.ok((await renderNotice()).includes("NO / なし"));
});

test("R1-03 the scope notice names the shared observation limits precisely", async () => {
    globalThis.__HYRO_OPERATOR_STUB__ = { enabled: true, accountMode: "HYRO" };
    const operatorStub = moduleUrl(
        "export const useOptionalHyroTrialOperator=()=>globalThis.__HYRO_OPERATOR_STUB__",
    );
    const { default: Notice } = await loadComponent("./ProviderScopeNotice.jsx", {
        'from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";': `from "${operatorStub}";`,
    });
    const html = renderToStaticMarkup(createElement(Notice));
    assert.ok(html.includes("PROP / HyroTrader"));
    assert.ok(!html.includes("通常口座専用"));
    assert.ok(!/NORMAL-only/i.test(html));
    assert.ok(!/bybit/i.test(html));
    assert.ok(html.includes("共有市場観測は読み取り専用"));
    delete globalThis.__HYRO_OPERATOR_STUB__;
});
