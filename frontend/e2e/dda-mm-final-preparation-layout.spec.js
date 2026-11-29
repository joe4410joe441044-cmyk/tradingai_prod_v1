import { expect, test } from "@playwright/test";
import { createEmergencyMock, ENDPOINTS } from "./support/emergencyMock.js";

const viewports = [
    ["desktop-large", 1440, 1000],
    ["desktop", 1280, 900],
    ["laptop", 1024, 900],
    ["tablet", 768, 1024],
    ["mobile", 390, 844],
    ["mobile-small", 320, 720],
];

const longStatuses = [
    "EXECUTION_AUTHORITY_UNKNOWN",
    "CONFIGURATION_REVISION_MISMATCH",
    "MONTHLY_LOSS_BLOCK",
    "NOT_SUPPORTED",
];

for (const [name, width, height] of viewports) {
    test(`DDA MM card spans the Final Preparation grid at ${name}`, async ({ page }) => {
        const mock = createEmergencyMock();
        await mock.install(page);
        await page.route("**/api/auth/status", async (route) => {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                body: JSON.stringify({ status: "AUTHENTICATED" }),
            });
        });
        await page.setViewportSize({ width, height });
        await page.goto("/");

        const section = page.getByTestId("final-prep-money-management");
        const layout = section.getByTestId("mm-card-layout");
        const card = layout.getByTestId("dashboard-mm-status-card");
        await expect(section).toBeVisible();
        await expect(layout).toBeVisible();
        await expect(card).toBeVisible();

        await card.locator("dd").evaluateAll((nodes, values) => {
            nodes.slice(0, values.length).forEach((node, index) => {
                node.textContent = values[index];
            });
        }, longStatuses);

        const geometry = await layout.evaluate((node) => {
            const parent = node.parentElement;
            const nodeRect = node.getBoundingClientRect();
            const parentRect = parent.getBoundingClientRect();
            const style = getComputedStyle(node);
            return {
                gridColumnStart: style.gridColumnStart,
                gridColumnEnd: style.gridColumnEnd,
                width: nodeRect.width,
                parentWidth: parentRect.width,
                overflow: node.scrollWidth - node.clientWidth,
            };
        });
        expect(geometry.gridColumnStart).toBe("1");
        expect(geometry.gridColumnEnd).toBe("-1");
        expect(geometry.width).toBeGreaterThanOrEqual(geometry.parentWidth - 1);
        expect(geometry.overflow).toBeLessThanOrEqual(1);

        const wrapping = await card.locator("dd").evaluateAll((nodes) => nodes.slice(0, 4).map((node) => {
            const style = getComputedStyle(node);
            const lineHeight = Number.parseFloat(style.lineHeight) || (Number.parseFloat(style.fontSize) * 1.2);
            const rect = node.getBoundingClientRect();
            return {
                lines: rect.height / lineHeight,
                width: rect.width,
            };
        }));
        for (const item of wrapping) {
            expect(item.width).toBeGreaterThan(24);
            expect(item.lines).toBeLessThanOrEqual(6);
        }

        await expect(section.locator("input, select, textarea")).toHaveCount(0);
        for (const testId of [
            "final-prep-trading-mode",
            "final-prep-market-selection",
            "final-prep-trade-execution",
            "final-prep-automation",
            "final-prep-start-readiness",
        ]) {
            await expect(page.getByTestId(testId)).toBeAttached();
        }

        expect(mock.getCallCount(ENDPOINTS.botStart)).toBe(0);
        expect(mock.getCallCount(ENDPOINTS.execution)).toBe(0);
        expect(mock.getExternalRequests()).toEqual([]);
        expect(mock.getUnexpectedApiRequests()).toEqual([]);
        await page.screenshot({
            fullPage: true,
            path: `/tmp/dda-04-mm-layout-${name}.png`,
        });
    });
}
