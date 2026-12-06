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

    await page.locator('[data-tab="simulation"]').click();
    const comparison = page.getByRole("region", { name: "Local risk comparison" });
    await expect(comparison).toContainText("LOCAL PREVIEW");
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

    expect(pageErrors).toEqual([]);
    expect(mutationRequests).toEqual([]);
});
