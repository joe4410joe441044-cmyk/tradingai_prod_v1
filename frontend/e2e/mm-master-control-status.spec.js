import { test, expect } from "@playwright/test";
import { validMetrics } from "../src/features/money-management/contracts/moneyManagementFixtures.js";
import { monitoringFixture } from "../src/features/money-management/contracts/moneyManagementMonitoringFixtures.js";

const RULE_KEYS = [
    "dailyLoss", "weeklyLoss", "monthlyLoss", "maximumDrawdown",
    "riskPerTrade", "totalExposure", "singleSymbolExposure",
    "maximumPositionNotional", "maximumLeverage", "compounding", "smallAccount",
];

function makeConfiguration({
    enabled = true,
    revision = 24,
    rules = { dailyLoss: true, maximumDrawdown: true },
    overrides = {},
} = {}) {
    return {
        available: true,
        enabled,
        dailyWarningPercent: "1.00",
        dailyBlockPercent: "3.00",
        weeklyWarningPercent: "2.00",
        weeklyBlockPercent: "3.50",
        monthlyWarningPercent: "3.50",
        monthlyBlockPercent: "4.00",
        maximumDrawdownPercent: "5.00",
        totalExposurePercent: "20.00",
        riskPerTradePercent: "0.50",
        maximumPositionNotional: "100.00",
        singleSymbolExposurePercent: "10.00",
        maximumLeverage: "5",
        compoundingEnabled: false,
        smallAccountMinimumContractMode: false,
        smallAccountAllowedSymbol: "XRPUSDTM",
        smallAccountMaxContracts: null,
        smallAccountMaxRiskPercent: null,
        smallAccountMaxAbsoluteRiskUsdt: null,
        smallAccountMaxLeverage: null,
        smallAccountRequireIsolated: true,
        smallAccountRequireFlatBeforeEntry: true,
        smallAccountRequireNoPending: true,
        smallAccountRequireManualSelection: true,
        revision,
        source: "PERSISTED",
        updatedAt: "2026-11-28T12:30:00Z",
        authority: {
            schemaVersion: "money-management-authority/v1",
            globalEnabled: enabled,
            explicit: true,
            source: "PERSISTED",
            needsReconfirmation: false,
            rules: Object.fromEntries(
                RULE_KEYS.map((key) => [key, rules[key] === true]),
            ),
            effectiveRules: RULE_KEYS.filter((key) => rules[key] === true),
            quarantinedRules: [],
        },
        ...overrides,
    };
}

function makeStatus(configuration, {
    runtimeAvailable = true,
    blockReasons = [],
    warningReasons = [],
    effectiveRuleStates = null,
    revision = configuration.revision,
    savedGlobalEnabled = configuration.authority.globalEnabled,
} = {}) {
    return {
        schemaVersion: "money-management-http/v1",
        mode: "LIVE",
        available: true,
        enabled: configuration.enabled,
        lifecycleState: "RUNNING",
        riskState: "NORMAL",
        recommendedAction: "CONTINUE",
        executionEntryAllowed: true,
        warningReasons,
        holdReasons: [],
        blockReasons,
        diagnosticReasons: [],
        metricsStatus: "AVAILABLE",
        projectionStatus: "ALLOW",
        recoveryRequired: false,
        safeReason: null,
        generatedAt: "2026-11-28T12:30:05Z",
        revision: 40,
        sequence: 41,
        configurationRevision: configuration.revision,
        metrics: validMetrics({ metricsGeneratedAt: "2026-11-28T12:30:05Z" }),
        configuration,
        provenance: {
            schemaVersion: "money-management-authority-provenance/v1",
            savedRevision: revision,
            savedGlobalEnabled,
            savedAuthorityState: savedGlobalEnabled ? "EXPLICIT_ON" : "EXPLICIT_OFF",
            savedExplicit: true,
            savedSource: "PERSISTED",
            savedUpdatedAt: "2026-11-28T12:30:00Z",
            savedRuleStates: configuration.authority.rules,
            runtimeMode: "LIVE",
            runtimeAvailable,
            effectiveGlobalEnabled: runtimeAvailable ? savedGlobalEnabled : null,
            effectiveRevision: runtimeAvailable ? revision : null,
            effectiveState: runtimeAvailable
                ? (savedGlobalEnabled ? "ENABLED" : "DISABLED")
                : "UNKNOWN",
            effectiveRules: runtimeAvailable && savedGlobalEnabled
                ? configuration.authority.effectiveRules
                : [],
            effectiveRuleStates: runtimeAvailable && savedGlobalEnabled
                ? (effectiveRuleStates ?? {})
                : Object.fromEntries(RULE_KEYS.map((key) => [key, "UNKNOWN"])),
            executionAuthority: runtimeAvailable ? "KNOWN" : "UNKNOWN",
            executionRevision: runtimeAvailable ? revision : null,
            executionDecision: runtimeAvailable ? "ALLOW" : "UNKNOWN",
            executionTimestamp: runtimeAvailable ? "2026-11-28T12:30:05Z" : null,
            executionReasons: [],
            ruleStates: {},
        },
    };
}

async function setup(page, options = {}) {
    const state = {
        configuration: makeConfiguration(options),
        runtimeAvailable: options.runtimeAvailable !== false,
        effectiveRuleStates: options.effectiveRuleStates ?? null,
        blockReasons: options.blockReasons ?? [],
        warningReasons: options.warningReasons ?? [],
    };
    const requests = [];
    await page.route((url) => url.pathname.startsWith("/api/"), async (route) => {
        const request = route.request();
        const url = new URL(request.url());
        const method = request.method();
        const body = method === "PUT" ? request.postDataJSON() : null;
        requests.push({ path: url.pathname, method, body });
        if (url.pathname.endsWith("/status")) {
            return route.fulfill({
                contentType: "application/json",
                body: JSON.stringify(makeStatus(state.configuration, {
                    runtimeAvailable: state.runtimeAvailable,
                    blockReasons: state.blockReasons,
                    warningReasons: state.warningReasons,
                    effectiveRuleStates: state.effectiveRuleStates,
                    revision: state.configuration.revision,
                    savedGlobalEnabled: state.configuration.authority.globalEnabled,
                })),
            });
        }
        if (url.pathname.endsWith("/configuration")) {
            if (method !== "PUT") {
                return route.fulfill({
                    contentType: "application/json",
                    body: JSON.stringify(state.configuration),
                });
            }
            if (body?.expectedRevision !== state.configuration.revision) {
                return route.fulfill({
                    status: 409,
                    contentType: "application/json",
                    body: JSON.stringify({ code: "CONFIGURATION_REVISION_CONFLICT" }),
                });
            }
            const rules = { ...state.configuration.authority.rules, ...(body.rules ?? {}) };
            state.configuration = makeConfiguration({
                enabled: body.enabled === true,
                revision: state.configuration.revision + 1,
                rules,
            });
            const status = makeStatus(state.configuration, {
                runtimeAvailable: state.runtimeAvailable,
                effectiveRuleStates: state.effectiveRuleStates,
                revision: state.configuration.revision,
                savedGlobalEnabled: state.configuration.authority.globalEnabled,
            });
            return route.fulfill({
                contentType: "application/json",
                body: JSON.stringify({
                    applied: true,
                    reevaluated: true,
                    safeReason: "CONFIGURATION_APPLIED",
                    configuration: state.configuration,
                    status,
                }),
            });
        }
        if (url.pathname.endsWith("/monitoring")) {
            const authority = url.searchParams.get("viewAuthority") ?? "PAPER";
            return route.fulfill({
                contentType: "application/json",
                body: JSON.stringify(monitoringFixture(authority)),
            });
        }
        if (url.pathname.endsWith("/history")) {
            return route.fulfill({
                contentType: "application/json",
                body: JSON.stringify({ events: [], hasMore: false, nextCursor: null }),
            });
        }
        return route.fulfill({ status: 404, body: "{}" });
    });
    await page.goto("/e2e/support/mm-monitoring-harness.html");
    return { requests, state };
}

const panel = (page) => page.getByRole("region", { name: "MM MASTER CONTROL & CURRENT STATUS", exact: true });
const column = (page, name) => panel(page).locator(`[data-column="${name}"]`);
const masterSwitch = (page) => panel(page).getByRole("group", { name: "NORMAL TRADING master control", exact: true });

test("panel is a full-width four-column surface above the tabs", async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await setup(page);
    await expect(panel(page)).toBeVisible();
    expect(await column(page, "master").count()).toBe(1);
    expect(await column(page, "configuration").count()).toBe(1);
    expect(await column(page, "effective").count()).toBe(1);
    expect(await column(page, "runtime").count()).toBe(1);
    const panelBox = await panel(page).boundingBox();
    const mainBox = await page.locator("main.mm-page").boundingBox();
    expect(panelBox.width).toBeGreaterThanOrEqual(mainBox.width - 32);
    expect(panelBox.x).toBeGreaterThanOrEqual(mainBox.x - 1);
    const columns = await page.locator(".mm-master-panel__grid").evaluate((element) => (
        getComputedStyle(element).gridTemplateColumns.split(" ").length
    ));
    expect(columns).toBe(4);
    const tabsBox = await page.getByRole("tablist").boundingBox();
    expect(tabsBox.y).toBeGreaterThan(panelBox.y + panelBox.height - 1);
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow).toBeLessThanOrEqual(0);
});

for (const [width, expected] of [[900, 2], [600, 1]]) {
    test(`panel collapses to ${expected} column(s) at ${width}px without horizontal scroll`, async ({ page }) => {
        await page.setViewportSize({ width, height: 900 });
        await setup(page);
        await expect(panel(page)).toBeVisible();
        const columns = await page.locator(".mm-master-panel__grid").evaluate((element) => (
            getComputedStyle(element).gridTemplateColumns.split(" ").length
        ));
        expect(columns).toBe(expected);
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow).toBeLessThanOrEqual(0);
    });
}

test("saved, effective and execution status are displayed separately", async ({ page }) => {
    await setup(page, {
        effectiveRuleStates: {
            dailyLoss: "EFFECTIVE",
            maximumDrawdown: "EFFECTIVE",
        },
    });
    await expect(panel(page)).toBeVisible();
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await expect(column(page, "configuration").locator('[data-field="configured"]')).toContainText("2");
    await expect(column(page, "configuration").locator('[data-field="revision"]')).toContainText("24");
    await expect(column(page, "effective").locator('[data-rule="dailyLoss"]')).toContainText("ACTIVE");
    await expect(column(page, "effective").locator('[data-rule="dailyLoss"]')).toContainText("3%");
    await expect(column(page, "effective").locator('[data-rule="maximumDrawdown"]')).toContainText("ACTIVE");
    await expect(column(page, "effective").locator('[data-rule="monthlyLoss"]')).toContainText("UNCONFIGURED");
    await expect(column(page, "effective").locator('[data-rule="riskPerTrade"]')).toContainText("UNCONFIGURED");
    await expect(column(page, "runtime").locator('[data-field="runtimeState"]')).toContainText("ACTIVE");
    await expect(column(page, "runtime").locator('[data-field="effectiveRevision"]')).toContainText("24");
    await expect(column(page, "runtime").locator('[data-field="executionAuthority"]')).toContainText("KNOWN");
    await expect(column(page, "runtime").locator('[data-field="mmBlock"]')).toContainText("NONE");
    await expect(column(page, "runtime").locator('[data-field="warning"]')).toContainText("NONE");
    await expect(page.getByTestId("mm-master-explanation")).toContainText("日次損失3%");
    await expect(page.getByTestId("mm-master-explanation")).toContainText("最大DD5%");
});

test("zero thresholds are never ACTIVE even when runtime reports EFFECTIVE", async ({ page }) => {
    await setup(page, {
        rules: { dailyLoss: true, riskPerTrade: true },
        overrides: { riskPerTradePercent: "0" },
        effectiveRuleStates: {
            dailyLoss: "EFFECTIVE",
            riskPerTrade: "EFFECTIVE",
        },
    });
    await expect(panel(page)).toBeVisible();
    await expect(column(page, "effective").locator('[data-rule="riskPerTrade"]')).toContainText("NOT_APPLIED");
    await expect(column(page, "effective").locator('[data-rule="riskPerTrade"]')).not.toContainText("ACTIVE");
});

test("runtime not connected is UNKNOWN / NOT_CONNECTED and does not assert execution", async ({ page }) => {
    await setup(page, { runtimeAvailable: false });
    await expect(panel(page)).toBeVisible();
    await expect(column(page, "runtime").locator('[data-field="runtimeState"]')).toContainText("UNKNOWN / NOT_CONNECTED");
    await expect(column(page, "runtime").locator('[data-field="mmBlock"]')).toContainText("UNKNOWN");
    await expect(page.getByTestId("mm-master-explanation")).toContainText("Runtimeへの適用状態は確認できません");
    await expect(page.getByTestId("mm-master-explanation")).not.toContainText("が有効です");
});

test("MASTER OFF persists only the global switch and preserves rules", async ({ page }) => {
    const { requests, state } = await setup(page, {
        effectiveRuleStates: { dailyLoss: "EFFECTIVE", maximumDrawdown: "EFFECTIVE" },
    });
    await expect(panel(page)).toBeVisible();
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await masterSwitch(page).getByRole("button", { name: "OFF", exact: true }).click();
    await expect.poll(() => requests.filter((request) => request.method === "PUT").length).toBe(1);
    const put = requests.find((request) => request.method === "PUT");
    expect(put.body.enabled).toBe(false);
    expect(put.body.expectedRevision).toBe(24);
    expect(put.body.rules.dailyLoss).toBe(true);
    expect(put.body.rules.maximumDrawdown).toBe(true);
    for (const forbidden of [
        "dailyBlockPercent", "maximumDrawdownPercent", "riskPerTradePercent",
        "totalExposurePercent", "maximumPositionNotional",
    ]) {
        expect(Object.hasOwn(put.body, forbidden)).toBe(false);
    }
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("OFF");
    await expect(column(page, "configuration").locator('[data-field="revision"]')).toContainText("25");
    await expect(column(page, "effective").locator('[data-rule="dailyLoss"]')).toContainText("NOT_APPLIED");
    await expect(page.getByTestId("mm-master-explanation")).toContainText("Money ManagementはOFF");
    expect(state.configuration.authority.rules.dailyLoss).toBe(true);
});

test("MASTER ON does not implicitly enable any individual rule", async ({ page }) => {
    const { requests } = await setup(page, {
        enabled: false,
        rules: { dailyLoss: true },
        runtimeAvailable: false,
    });
    await expect(panel(page)).toBeVisible();
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("OFF");
    await masterSwitch(page).getByRole("button", { name: "ON", exact: true }).click();
    await expect.poll(() => requests.filter((request) => request.method === "PUT").length).toBe(1);
    const put = requests.find((request) => request.method === "PUT");
    expect(put.body.enabled).toBe(true);
    expect(put.body.rules.dailyLoss).toBe(true);
    expect(put.body.rules.weeklyLoss).toBe(false);
    expect(put.body.rules.riskPerTrade).toBe(false);
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await expect(column(page, "configuration").locator('[data-field="configured"]')).toContainText("1");
});

test("an unrelated unsaved draft blocks MASTER without saving or discarding it", async ({ page }) => {
    const { requests } = await setup(page);
    await expect(panel(page)).toBeVisible();
    await page.getByRole("tab", { name: /CONFIGURATION/ }).click();
    await page.locator('[data-config-card="small-account-mm"] summary').click();
    const smallRisk = page.locator("#mm-configuration-smallAccountMaxRiskPercent");
    await smallRisk.fill("1.5");
    await masterSwitch(page).getByRole("button", { name: "OFF", exact: true }).click();
    await expect(panel(page).locator(".mm-master-panel__feedback")).toContainText("UNSAVED DRAFT");
    expect(requests.filter((request) => request.method === "PUT")).toHaveLength(0);
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await expect(smallRisk).toHaveValue("1.5");
});

test("revision conflict is surfaced and the saved state is not falsely confirmed", async ({ page }) => {
    await setup(page);
    await page.route("**/api/money-management/configuration", async (route) => {
        if (route.request().method() === "PUT") {
            return route.fulfill({
                status: 409,
                contentType: "application/json",
                body: JSON.stringify({ code: "CONFIGURATION_REVISION_CONFLICT" }),
            });
        }
        return route.fallback();
    });
    await expect(panel(page)).toBeVisible();
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await masterSwitch(page).getByRole("button", { name: "OFF", exact: true }).click();
    await expect(panel(page).locator(".mm-master-panel__feedback")).toContainText("REVISION CONFLICT");
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await expect(panel(page).locator(".mm-master-panel__feedback")).not.toContainText("SAVED（保存済み）");
});

test("a failed save is reported and SAVED is never confirmed", async ({ page }) => {
    await setup(page);
    await page.route("**/api/money-management/configuration", async (route) => {
        if (route.request().method() === "PUT") {
            return route.fulfill({
                status: 503,
                contentType: "application/json",
                body: JSON.stringify({ code: "MONEY_MANAGEMENT_UNAVAILABLE" }),
            });
        }
        return route.fallback();
    });
    await expect(panel(page)).toBeVisible();
    await masterSwitch(page).getByRole("button", { name: "OFF", exact: true }).click();
    await expect(panel(page).locator(".mm-master-panel__feedback")).toContainText("SAVE NOT COMPLETED");
    await expect(column(page, "configuration").locator('[data-field="savedMm"]')).toContainText("ON");
    await expect(panel(page).locator(".mm-master-panel__feedback")).not.toContainText("SAVED（保存済み）");
});

const fullUiViewports = [
    ["desktop-large", 1440, 1000],
    ["desktop", 1280, 900],
    ["laptop", 1024, 900],
    ["tablet", 768, 1024],
    ["mobile", 390, 844],
    ["mobile-small", 320, 720],
];

for (const [name, width, height] of fullUiViewports) {
    test(`four-tab full UI remains usable at ${name}`, async ({ page }) => {
        await page.setViewportSize({ width, height });
        await setup(page);
        await expect(panel(page)).toBeVisible();

        const tabs = page.getByRole("tab");
        await expect(tabs).toHaveCount(4);
        const expectedTabs = ["configuration", "monitoring", "explanation", "prop_challenge"];
        for (const tabId of expectedTabs) {
            const tab = page.locator(`[role="tab"][data-tab="${tabId}"]`);
            await expect(tab).toBeVisible();
            await tab.click();
            await expect(tab).toHaveAttribute("aria-selected", "true");
            await expect(page.locator(`#mm-panel-${tabId}`)).toBeVisible();
        }

        const geometry = await tabs.evaluateAll((nodes) => nodes.map((node) => {
            const rect = node.getBoundingClientRect();
            const style = getComputedStyle(node);
            return { width: rect.width, wordBreak: style.wordBreak, overflowWrap: style.overflowWrap };
        }));
        for (const item of geometry) {
            expect(item.width).toBeGreaterThan(48);
            expect(item.wordBreak).not.toBe("break-all");
        }
        const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(overflow).toBeLessThanOrEqual(1);
    });
}
