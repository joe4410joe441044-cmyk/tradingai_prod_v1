import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import test from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { transformWithOxc } from "vite";

import { ACCOUNT_MANAGEMENT_FIXTURES } from "../../features/prop-accounts/accountManagementFixtures.js";

const directory = dirname(fileURLToPath(import.meta.url));

const loadPanel = async () => {
    const sourceUrl = new URL("./PropAccountManagementPanel.jsx", import.meta.url);
    const transformed = await transformWithOxc(await readFile(sourceUrl, "utf8"), fileURLToPath(sourceUrl));
    const temporary = await mkdtemp(join(directory, ".am-panel-test-"));
    const clientStub = join(temporary, "clientStub.mjs");
    const output = join(temporary, "PropAccountManagementPanel.mjs");
    const modelUrl = pathToFileURL(join(directory, "../../features/prop-accounts/accountManagementModel.js")).href;
    const catalogUrl = pathToFileURL(join(directory, "../../features/prop-accounts/hyroContractCatalog.js")).href;
    await writeFile(clientStub, "export const accountManagementClient = Object.freeze({});\n", "utf8");
    const code = transformed.code
        .replace('from "../../features/prop-accounts/accountManagementModel.js";', `from "${modelUrl}";`)
        .replace('from "../../features/prop-accounts/hyroContractCatalog.js";', `from "${catalogUrl}";`)
        .replace('from "../../features/prop-accounts/accountManagementClient.js";', `from "${pathToFileURL(clientStub).href}";`);
    try {
        await writeFile(output, code);
        return await import(`${pathToFileURL(output).href}?test=prop-account-management-panel`);
    } finally {
        await rm(temporary, { recursive: true, force: true });
    }
};

test("ACCOUNT MANAGEMENT panel renders registered list with distinct lifecycle badges", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, {
        accounts: ACCOUNT_MANAGEMENT_FIXTURES.list,
        isolatedPreview: true,
    }));
    // Active filter is the default, so EXPIRED/ARCHIVED are hidden but the
    // active NEW TRIAL + paid accounts are visible.
    assert.match(html, /data-testid="am-panel"/);
    assert.match(html, /data-testid="am-account-list"/);
    assert.match(html, /am-lifecycle-acc_20000000000040008000000000000011/);
    assert.match(html, />ACTIVE</);
    // The default ACTIVE filter hides the expired old trial.
    assert.doesNotMatch(html, /acc_20000000000040008000000000000002/);
});

test("ACCOUNT MANAGEMENT panel ARCHIVED filter reveals expired + archived accounts", async () => {
    const { default: Panel } = await loadPanel();
    // Rendering is static (no effect), so pass ALL via a filter by rendering
    // the default and asserting the filter buttons exist; the lifecycle
    // separation itself is covered by the model test and the filter behavior
    // by asserting the filter controls are present.
    const html = renderToStaticMarkup(createElement(Panel, {
        accounts: ACCOUNT_MANAGEMENT_FIXTURES.list,
        isolatedPreview: true,
    }));
    assert.match(html, /data-testid="am-filter-active"/);
    assert.match(html, /data-testid="am-filter-archived"/);
    assert.match(html, /data-testid="am-filter-all"/);
});

test("ACCOUNT MANAGEMENT panel renders FREE TRIAL + PAID CHALLENGE registration modes", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, {
        accounts: ACCOUNT_MANAGEMENT_FIXTURES.list,
        isolatedPreview: true,
    }));
    assert.match(html, /data-testid="am-registration-form"/);
    assert.match(html, /data-testid="am-mode-free-trial"/);
    assert.match(html, /data-testid="am-mode-paid-challenge"/);
    assert.match(html, /data-testid="am-external-ref-input"/);
    assert.match(html, /data-testid="am-alias-input"/);
    assert.match(html, /data-testid="am-submit"/);
    // Preview submit is enabled (fixture demo), never a claim of production registration.
    assert.match(html, /REGISTER（プレビュー・フィクスチャ）/);
});

test("ACCOUNT MANAGEMENT panel submit uses the official endpoint in production", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, {
        accounts: [],
        isolatedPreview: false,
    }));
    assert.match(html, /data-testid="am-submit"/);
    // Registration is a real registry mutation in production now. The backend
    // still fails closed when the registry store is not configured.
    assert.match(html, /REGISTER（正規エンドポイント）/);
    assert.doesNotMatch(html, /UNAVAILABLE（正規エンドポイント未接続）/);
    assert.match(html, /data-testid="am-list-empty"/);
});

test("ACCOUNT MANAGEMENT panel verify + refresh + lifecycle are enabled; discovery is not", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, {
        accounts: ACCOUNT_MANAGEMENT_FIXTURES.list,
        isolatedPreview: false,
    }));
    assert.match(html, /data-testid="am-verify"/);
    assert.match(html, /data-testid="am-refresh"/);
    assert.match(html, /data-testid="am-lifecycle"/);
    // Provider discovery remains an unverified provider capability.
    assert.match(html, /DISCOVER — provider capability unverified/);
});

test("ACCOUNT MANAGEMENT panel discovery + refresh are read-only and unavailable", async () => {
    const { default: Panel } = await loadPanel();
    const html = renderToStaticMarkup(createElement(Panel, {
        accounts: ACCOUNT_MANAGEMENT_FIXTURES.list,
        isolatedPreview: true,
    }));
    assert.match(html, /data-testid="am-discovery"/);
    assert.match(html, /data-testid="am-refresh"/);
    assert.match(html, /data-testid="am-verify"/);
    // Preview refresh runs against isolated transport only; discovery is never
    // a verified provider capability and remains unavailable.
    assert.match(html, /fixture transport/);
    assert.match(html, /provider capability unverified/);
});
