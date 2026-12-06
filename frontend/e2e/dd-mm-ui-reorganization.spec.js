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
    for (const tab of ["MONITORING", "SIMULATION", "ANALYSIS"]) {
        await page.locator(`[data-tab="${tab.toLowerCase()}"]`).click();
        await expect(page.locator(`[data-prop-screen="${tab}"]`)).toBeVisible();
        await expect(page.locator(`[data-prop-screen="${tab}"]`)).toContainText(/NOT CONNECTED|NOT IMPLEMENTED/);
    }

    expect(pageErrors).toEqual([]);
    expect(mutationRequests).toEqual([]);
});
