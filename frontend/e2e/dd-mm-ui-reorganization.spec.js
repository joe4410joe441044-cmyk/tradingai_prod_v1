import { expect, test } from "@playwright/test";

const tabs = ["OVERVIEW", "CONFIGURATION", "MONITORING", "SIMULATION", "ANALYSIS"];

test("NORMAL and PROP expose ten isolated Money Management screens", async ({ page }) => {
    const pageErrors = [];
    const mutationRequests = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await page.route("**://*/api/**", async (route) => {
        if (route.request().method() !== "GET") mutationRequests.push(route.request().method());
        await route.fulfill({
            status: 503,
            contentType: "application/json",
            body: JSON.stringify({ detail: "ISOLATED_PREVIEW_BACKEND_UNAVAILABLE" }),
        });
    });

    await page.goto("/money-management");
    await expect(page.getByRole("main")).toBeVisible();
    await expect(page.getByRole("button", { name: /NORMAL TRADING/ })).toHaveAttribute("aria-pressed", "true");

    for (const tab of tabs) {
        await page.locator(`[data-tab="${tab.toLowerCase()}"]`).click();
        await expect(page.locator(`#mm-panel-${tab.toLowerCase()}`)).toBeVisible();
    }

    await page.getByRole("button", { name: /PROP CHALLENGE/ }).click();
    await expect(page.getByRole("button", { name: /PROP CHALLENGE/ })).toHaveAttribute("aria-pressed", "true");

    await page.locator('[data-tab="overview"]').click();
    await expect(page.locator('[data-profile="PROP_CHALLENGE"]').first()).toBeVisible();
    await page.locator('[data-tab="configuration"]').click();
    await expect(page.locator('.mm-prop-workspace')).toBeVisible();
    await expect(page.getByRole("heading", { name: "MM STATUS SUMMARY" })).toBeVisible();
    await expect(page.locator(".mm-prop-runtime-status")).toContainText("NOT CONNECTED");
    await expect(page.getByRole("heading", { name: "RISK IMPACT PREVIEW" })).toHaveCount(0);
    const risk = page.getByRole("textbox", { name: /Risk Per Trade/i }).first();
    await risk.fill("0.45");
    await expect(page.getByRole("region", { name: "MM status summary" })).toContainText("UNSAVED CHANGES");
    const compactRisk = page.locator(".mm-prop-compact-risk [data-emphasis='difference'] strong");
    const difference = (await compactRisk.innerText()).trim().split(/\s/)[0];

    const catalog = page.getByRole("region", { name: "PROP challenge catalog" });
    await expect(catalog.getByRole("combobox", { name: "Provider", exact: true })).toHaveValue("hyrotrader");
    await catalog.getByRole("combobox", { name: "Challenge Type", exact: true }).selectOption("two-step");
    await catalog.getByRole("combobox", { name: "Account Size", exact: true }).selectOption("50000");
    await catalog.getByRole("combobox", { name: "Phase", exact: true }).selectOption("verification");
    await expect(catalog.locator('[aria-label="PROP price"]')).toContainText("$379.00");
    await expect(catalog.locator('[data-catalog-rule="profitTarget"]')).toContainText("5%");
    await expect(catalog.locator('[data-catalog-rule="dailyLoss"]')).toContainText("$2,500.00");
    await catalog.getByRole("combobox", { name: "Contract Version", exact: true }).selectOption("two-october");
    await expect(catalog.locator('[data-catalog-rule="minimumDays"]')).toContainText("5 days");
    await catalog.getByRole("combobox", { name: "Contract Version", exact: true }).selectOption("");
    await expect(catalog.locator('[data-catalog-rule="dailyLoss"]')).toContainText("UNKNOWN");
    await catalog.getByRole("combobox", { name: "Contract Version", exact: true }).selectOption("public-current");
    await expect(risk).toHaveValue("0.45");

    await page.locator('[data-tab="simulation"]').click();
    const comparison = page.getByRole("region", { name: "Local risk comparison" });
    await expect(comparison).toContainText("LOCAL PREVIEW");
    await expect(page.getByRole("region", { name: "Selected PROP contract reference" })).toContainText("$50,000");
    await expect(comparison).toContainText(difference);
    await expect(page.locator(".mm-prop-compact-risk")).toHaveCount(0);
    await page.locator('[data-tab="configuration"]').click();
    await expect(risk).toHaveValue("0.45");

    for (const tab of ["MONITORING", "SIMULATION", "ANALYSIS"]) {
        await page.locator(`[data-tab="${tab.toLowerCase()}"]`).click();
        await expect(page.locator(`[data-prop-screen="${tab}"]`)).toBeVisible();
        await expect(page.locator(`[data-prop-screen="${tab}"]`)).toContainText(/NOT CONNECTED|NOT IMPLEMENTED/);
    }

    const models = page.locator("details").filter({ has: page.locator("summary", { hasText: "Risk Models" }) });
    await expect(models).not.toHaveAttribute("open", "");
    await models.locator("summary").click();
    await expect(models).toContainText("Balsara Risk of Ruin");

    await page.locator('[data-tab="monitoring"]').click();
    const groups = page.locator(".mm-prop-phase-grid");
    await page.setViewportSize({ width: 1600, height: 900 });
    await expect.poll(() => groups.evaluate((node) => getComputedStyle(node).gridTemplateColumns.split(" ").length)).toBeGreaterThan(1);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect.poll(() => groups.evaluate((node) => getComputedStyle(node).gridTemplateColumns.split(" ").length)).toBe(1);
    await expect(groups.getByText("Remaining Buffer")).toHaveCount(2);
    await expect(groups).toContainText("5% · PUBLIC REFERENCE");
    await page.locator('[data-tab="overview"]').click();
    await expect(page.getByRole("region", { name: "Selected PROP contract reference" })).toContainText("Phase 2 · Verification");
    await page.locator('[data-tab="configuration"]').click();
    await expect(catalog.getByRole("combobox", { name: "Account Size", exact: true })).toHaveValue("50000");
    await expect.poll(() => catalog.locator(".mm-prop-catalog__grid").first()
        .evaluate((node) => getComputedStyle(node).gridTemplateColumns.split(" ").length)).toBe(1);

    expect(pageErrors).toEqual([]);
    expect(mutationRequests).toEqual([]);
});

test("PROP protects drafts, restores scoped protection, and previews saved and edited values", async ({ page }) => {
    const mutations = [];
    await page.route("**://*/api/**", async (route) => {
        if (route.request().method() !== "GET") mutations.push(route.request().method());
        await route.fulfill({ status: 503, json: { detail: "ISOLATED_PREVIEW_BACKEND_UNAVAILABLE" } });
    });
    const openConfiguration = async () => {
        await page.getByRole("button", { name: /PROP CHALLENGE/ }).click();
        await page.locator('[data-tab="configuration"]').click();
    };
    await page.goto("/money-management");
    await openConfiguration();
    const catalog = page.getByRole("region", { name: "PROP challenge catalog" });
    const choose = (label, value) => catalog.getByRole("combobox", { name: label, exact: true }).selectOption(value);
    await choose("Challenge Type", "two-step");
    await choose("Account Size", "50000");
    const protection = page.getByRole("region", { name: "TradingAI protection setup" });
    const daily = protection.getByRole("region", { name: "Daily Loss Protection" });
    const stop = daily.getByRole("textbox", { name: "Protection STOP", exact: true });
    const slider = daily.getByRole("slider", { name: "Protection STOP slider" });
    const stopMode = daily.getByRole("group", { name: "Protection STOP mode" });
    const save = protection.getByRole("button", { name: "SAVE PROTECTION LOCALLY" });
    const restore = protection.getByRole("button", { name: "RESET TO SAVED" });

    await expect(stop).toHaveValue("4.50");
    await expect(daily.getByRole("checkbox", { name: "OPTIONAL PROTECTION · OFF" })).not.toBeChecked();
    await stopMode.getByRole("button", { name: "CUSTOM" }).click();
    await expect(stop).toBeEnabled();
    await stop.fill("5.00");
    await expect(stop).toHaveAttribute("aria-invalid", "true");
    await expect(save).toBeDisabled();
    await stop.fill("4.20");
    await expect(slider).toHaveValue("4.2");
    await slider.press("ArrowLeft");
    await expect(stop).toHaveValue("4.19");
    await stop.fill("4.20");
    await daily.getByRole("checkbox", { name: "OPTIONAL PROTECTION · OFF" }).check();

    await choose("Phase", "verification");
    const pending = page.getByRole("group", { name: "Unsaved protection changes" });
    await expect(pending).toBeVisible();
    await pending.getByRole("button", { name: "CANCEL SWITCH" }).click();
    await expect(stop).toHaveValue("4.20");
    await choose("Phase", "verification");
    await pending.getByRole("button", { name: "SAVE AND SWITCH" }).click();
    await expect(stop).toHaveValue("4.50");
    await choose("Phase", "challenge");
    await expect(stop).toHaveValue("4.20");
    await expect(protection).toContainText("SAVED LOCALLY · REV 1");
    await daily.getByRole("button", { name: "RESET TO AUTO" }).click();
    await expect(stop).toHaveValue("4.50");
    await restore.click();
    await expect(stop).toHaveValue("4.20");
    await stop.fill("4.30");
    await choose("Account Size", "100000");
    await pending.getByRole("button", { name: "DISCARD AND SWITCH" }).click();
    await expect(stop).toHaveValue("4.50");
    await choose("Account Size", "50000");
    await expect(stop).toHaveValue("4.20");
    await choose("Contract Version", "two-october");
    await expect(stop).toHaveValue("4.50");
    await choose("Contract Version", "public-current");
    await expect(stop).toHaveValue("4.20");

    await stopMode.getByRole("button", { name: "AUTO" }).click();
    await expect(stop).toHaveValue("4.50");
    await stopMode.getByRole("button", { name: "CUSTOM" }).click();
    await expect(stop).toHaveValue("4.20");
    await stop.fill("4.30");
    await page.locator('[data-tab="simulation"]').click();
    await expect(page.getByRole("region", { name: "Local protection preview" })).toContainText("4.30%");
    await expect(page.getByRole("region", { name: "Local protection preview" })).toContainText("NOT RUNTIME APPLIED");
    await page.locator('[data-tab="configuration"]').click();
    await protection.getByRole("button", { name: "DISCARD UNSAVED CHANGES" }).click();
    await expect(stop).toHaveValue("4.20");

    await page.reload();
    await openConfiguration();
    await expect(catalog.getByRole("combobox", { name: "Challenge Type" })).toHaveValue("two-step");
    await expect(catalog.getByRole("combobox", { name: "Account Size" })).toHaveValue("50000");
    await expect(stop).toHaveValue("4.20");
    await expect(daily.getByRole("checkbox", { name: "OPTIONAL PROTECTION · ON" })).toBeChecked();
    await page.evaluate(() => {
        const key = "tradingai.moneyManagement.propProtection.v1";
        const store = JSON.parse(localStorage.getItem(key));
        store.profiles[store.activeScope].fingerprint = "old rules";
        localStorage.setItem(key, JSON.stringify(store));
    });
    await page.reload();
    await openConfiguration();
    await expect(page.getByRole("region", { name: "Protection validation summary" })).toContainText("CUSTOM SETTINGS NEED REVIEW");
    await expect(stop).toHaveValue("4.20");
    expect(mutations).toEqual([]);
});

test("PROP explains draft thresholds and keeps unverifiable saves separate", async ({ page }) => {
    const mutations = [];
    await page.route("**://*/api/**", async (route) => {
        if (route.request().method() !== "GET") mutations.push(route.request().method());
        await route.fulfill({ status: 503, json: { detail: "ISOLATED_PREVIEW_BACKEND_UNAVAILABLE" } });
    });
    async function openConfiguration() {
        await page.getByRole("button", { name: /PROP CHALLENGE/ }).click();
        await page.locator('[data-tab="configuration"]').click();
    }
    await page.goto("/money-management");
    await openConfiguration();
    const catalog = page.getByRole("region", { name: "PROP challenge catalog" });
    await catalog.getByLabel("Challenge Type").selectOption("two-step");
    await catalog.getByLabel("Account Size").selectOption("50000");
    const protection = page.getByRole("region", { name: "TradingAI protection setup" });
    const daily = protection.getByRole("region", { name: "Daily Loss Protection" });
    const summary = page.getByRole("region", { name: "Protection validation summary" });
    const guide = daily.getByRole("complementary", { name: "Contract and safety guide" });
    const stop = daily.getByRole("textbox", { name: "Protection STOP", exact: true });
    const save = protection.getByRole("button", { name: "SAVE PROTECTION LOCALLY" });
    const draftSave = protection.getByRole("button", { name: "SAVE PROTECTION AS DRAFT" });
    await expect(guide.locator('[data-protection-explanation="auto"]')).toContainText("4.50%");
    await expect(guide.locator('[data-protection-explanation="off"]')).toBeVisible();
    await daily.getByRole("checkbox", { name: "OPTIONAL PROTECTION · OFF" }).check();
    await expect(guide.locator('[data-protection-explanation="off"]')).toHaveCount(0);
    await guide.getByText("公式出典と損失の計算方法").click();
    await expect(guide.getByRole("link", { name: "Daily drawdown FAQ" })).toBeVisible();
    await expect(guide.getByText("00:00 UTC", { exact: true })).toBeVisible();
    await guide.getByText("STOPの範囲・解除・再開条件").click();
    await expect(guide).toContainText("日次リセット（00:00 UTC）後に");
    await expect(guide).toContainText("自動決済 · NOT IMPLEMENTED");
    await expect(guide).toContainText("Current public rules");
    await page.setViewportSize({ width: 1550, height: 1000 });
    const columns = daily.locator(".mm-prop-protection-columns");
    const trackCount = () => columns.evaluate((node) => getComputedStyle(node).gridTemplateColumns.split(" ").length);
    await expect.poll(trackCount).toBe(2);
    await page.setViewportSize({ width: 390, height: 844 });
    await expect.poll(trackCount).toBe(1);

    await daily.getByRole("group", { name: "Protection STOP mode" }).getByRole("button", { name: "CUSTOM" }).click();
    await stop.fill("5.00");
    await expect(summary).toContainText("CRITICAL · CONFIGURATION VALIDATION · INVALID");
    await expect(save).toBeDisabled();
    const settings = page.locator('[data-prop-zone="SETTINGS"] .mm-prop-zone__toggle');
    await settings.click();
    await expect(summary).toBeVisible();
    await settings.click();
    await stop.fill("4.30");
    await expect(guide.locator('[data-protection-explanation="custom"]')).toContainText("0.70 pp");
    const warning = daily.getByRole("textbox", { name: "Warning Threshold", exact: true });
    await daily.getByRole("group", { name: "Warning Threshold mode" }).getByRole("button", { name: "CUSTOM" }).click();
    await warning.fill("4.29");
    await expect(summary).toContainText("WARNING · CONFIGURATION VALIDATION · WARNING");
    await expect(guide).toContainText("警告からSTOPまで 0.01 pp");
    await expect(save).toBeEnabled();
    await save.click();
    await expect(protection).toContainText("SAVED LOCALLY · REV 1 · VALIDATED");

    await catalog.getByLabel(/Purchase Date/).fill("2026-10-01");
    await stop.fill("4.25");
    await expect(summary).toContainText("UNVERIFIABLE");
    await expect(save).toHaveCount(0);
    await draftSave.click();
    await expect(protection).toContainText("DRAFT SAVED LOCALLY");
    await page.reload();
    await openConfiguration();
    await expect(stop).toHaveValue("4.25");
    await expect(summary).toContainText("UNVERIFIABLE");
    await expect(protection).toContainText("SAVED LOCALLY · REV 1 · VALIDATED");

    await page.locator('[data-tab="monitoring"]').click();
    await expect(page.getByRole("region", { name: "PROP protection authority" })).toContainText("LOCAL DRAFT AVAILABLE");
    await expect(page.getByRole("region", { name: "PROP protection authority" })).toContainText("NOT CONNECTED · UNKNOWN");
    await page.locator('[data-tab="overview"]').click();
    await expect(page.getByRole("region", { name: "PROP protection authority" })).toContainText("SELECTED CONTRACT");
    await page.locator('[data-tab="simulation"]').click();
    await expect(page.getByRole("region", { name: "Local protection preview" })).toContainText("UNVERIFIABLE");
    await page.locator('[data-tab="configuration"]').click();
    await protection.getByRole("button", { name: "RESET TO SAVED" }).click();
    await expect(stop).toHaveValue("4.30");
    await page.getByRole("button", { name: /NORMAL TRADING/ }).click();
    await expect(summary).toHaveCount(0);
    expect(mutations).toEqual([]);
});
