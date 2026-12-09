import { test, expect } from "@playwright/test";

const HARNESS = "/e2e/support/ams-operator-view-harness.html";
const EVIDENCE_DIR = globalThis.process?.env?.G5_EVIDENCE_DIR || "/tmp/opencode";

const overflowedCriticalValues = (page) => page.evaluate(() => (
    Array.from(document.querySelectorAll(".ams-field--wrap .ams-field-value"))
        .filter((element) => element.scrollWidth > element.clientWidth + 1)
        .map((element) => element.textContent)
));

test.describe("AUTO MARKET SELECTION operator view", () => {
    test.beforeEach(async ({ page }) => {
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.goto(HARNESS);
    });

    test("essential view shows full critical values with diagnostics collapsed", async ({ page }) => {
        const essential = page.getByTestId("auto-market-selection-essential");
        await expect(essential).toBeVisible();

        // Primary operator-critical values must be present and full.
        await expect(essential.getByText("ACTIVE SYMBOL / 現在銘柄")).toBeVisible();
        await expect(essential.getByText("XRPUSDTM").first()).toBeVisible();
        await expect(essential.getByText("TOP CANDIDATE / 最有力候補 · PREVIEW")).toBeVisible();
        await expect(essential.getByText("DYMUSDT").first()).toBeVisible();
        await expect(essential.getByText("EXECUTION ELIGIBILITY / 実行適格性")).toBeVisible();
        await expect(page.getByTestId("auto-market-selection-evaluation")).toContainText("ELIGIBLE");
        await expect(essential.getByText("AVAILABLE CAPITAL / 利用可能資金")).toBeVisible();
        await expect(essential.getByText("7.9184").first()).toBeVisible();
        await expect(essential.getByText("RISK BUDGET / リスク予算")).toBeVisible();
        await expect(essential.getByText("0.0396")).toBeVisible();

        // Selection control surfaces mode, always-on capital safety and read-only authority.
        await expect(page.getByTestId("auto-market-selection-mode")).toContainText("AUTO");
        await expect(page.getByTestId("auto-market-selection-capital-safety")).toContainText("ALWAYS ON");
        await expect(page.getByTestId("auto-market-selection-order-authority")).toContainText("NO");

        // Header status badge reflects the observed runtime state.
        await expect(page.getByTestId("auto-market-selection-status-badge")).toContainText("OBSERVING");

        // SKIP / RESELECT remains reachable in the primary view.
        await expect(page.getByTestId("auto-market-selection-reselect")).toBeVisible();

        // Diagnostics (capital / ranking / diagnostics disclosures) are collapsed.
        await expect(page.getByTestId("auto-market-selection-capital-toggle-panel")).toHaveCount(0);
        await expect(page.getByTestId("auto-market-selection-ranking-toggle-panel")).toHaveCount(0);
        await expect(page.getByTestId("auto-market-selection-diagnostics-toggle-panel")).toHaveCount(0);
        await expect(page.getByText("SCANNER / スキャナー", { exact: true })).toHaveCount(0);
        await expect(page.getByText("SYMBOL SWITCH / 銘柄切替", { exact: true })).toHaveCount(0);

        expect(await overflowedCriticalValues(page)).toEqual([]);
        const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(pageOverflow).toBeLessThanOrEqual(1);

        await page.screenshot({ path: `${EVIDENCE_DIR}/g5-essential-collapsed.png`, fullPage: true });
    });

    test("disclosures expand to reveal capital, ranking, scanner, switch, freshness and history", async ({ page }) => {
        // CAPITAL DETAILS
        await page.getByTestId("auto-market-selection-capital-toggle").click();
        const capitalPanel = page.getByTestId("auto-market-selection-capital-toggle-panel");
        await expect(capitalPanel).toBeVisible();
        await expect(capitalPanel.getByText("CONTRACT CONSTRAINTS / 契約制約")).toBeVisible();
        await expect(capitalPanel.getByText("MINIMUM NOTIONAL / 最小取引額")).toBeVisible();
        await expect(capitalPanel.getByText("REQUIRED MARGIN / 必要証拠金")).toBeVisible();
        await expect(capitalPanel.getByText("CAPITAL_PROTECTION_STANDARD").first()).toBeVisible();
        await expect(capitalPanel.getByText("GLOBAL MM STATUS / グローバルMM状態")).toBeVisible();

        // RANKING
        await page.getByTestId("auto-market-selection-ranking-toggle").click();
        const rankingPanel = page.getByTestId("auto-market-selection-ranking-toggle-panel");
        await expect(rankingPanel).toBeVisible();
        await expect(rankingPanel.getByText("RANKED CANDIDATES / 候補ランキング")).toBeVisible();
        await expect(page.getByTestId("auto-market-selection-candidates")).toBeVisible();
        await expect(rankingPanel.getByText("1. DYMUSDT")).toBeVisible();
        await expect(rankingPanel.getByText("2. ETHUSDT")).toBeVisible();
        await expect(rankingPanel.getByText("EXECUTABLE").first()).toBeVisible();
        await expect(rankingPanel.getByText("NOT EXECUTABLE")).toBeVisible();
        await expect(rankingPanel.getByText("MINIMUM_NOTIONAL_EXCEEDS_CAPITAL")).toBeVisible();

        // DIAGNOSTICS
        await page.getByTestId("auto-market-selection-diagnostics-toggle").click();
        const diagnosticsPanel = page.getByTestId("auto-market-selection-diagnostics-toggle-panel");
        await expect(diagnosticsPanel).toBeVisible();
        await expect(diagnosticsPanel.getByText("NEXT REQUESTED SYMBOL / 次回要求銘柄")).toBeVisible();
        await expect(diagnosticsPanel.getByText("MEWUSDT").first()).toBeVisible();
        await expect(diagnosticsPanel.getByText("LIVE_READ_ONLY").first()).toBeVisible();
        await expect(diagnosticsPanel.getByText("SCANNER / スキャナー", { exact: true })).toBeVisible();
        await expect(diagnosticsPanel.getByText("SYMBOL SWITCH / 銘柄切替", { exact: true })).toBeVisible();
        await expect(diagnosticsPanel.getByText("LAST CYCLE REASONS / 前回サイクルの理由")).toBeVisible();
        await expect(diagnosticsPanel.getByText("MM_STALE").first()).toBeVisible();

        expect(await overflowedCriticalValues(page)).toEqual([]);
        await page.screenshot({ path: `${EVIDENCE_DIR}/g5-disclosures-expanded.png`, fullPage: true });
    });

    test("critical symbol and mode values are not CSS-ellipsized", async ({ page }) => {
        // Primary values (active symbol, top candidate, execution, capital) render in full.
        const primaryValues = ["XRPUSDTM", "DYMUSDT", "ELIGIBLE", "7.9184", "0.0396"];
        for (const value of primaryValues) {
            const clipped = await page.evaluate((needle) => {
                const candidates = Array.from(document.querySelectorAll(".ams-primary-value"));
                const match = candidates.find((element) => element.textContent === needle);
                if (!match) return null;
                const style = getComputedStyle(match);
                return {
                    ellipsis: style.textOverflow,
                    clipped: match.scrollWidth > match.clientWidth + 1,
                    overflowWrap: style.overflowWrap,
                };
            }, value);
            expect(clipped, `${value} must render as a primary value`).not.toBeNull();
            expect(clipped.overflowWrap, `${value} must use overflow-wrap:anywhere`).toBe("anywhere");
            expect(clipped.clipped, `${value} must not be visually truncated`).toBe(false);
        }

        // Wrap fields in disclosures must wrap, never ellipsize.
        await page.getByTestId("auto-market-selection-capital-toggle").click();
        await page.getByTestId("auto-market-selection-diagnostics-toggle").click();
        const wrapCheck = async (value) => page.evaluate((needle) => {
            const candidates = Array.from(document.querySelectorAll(".ams-field--wrap .ams-field-value"));
            const match = candidates.find((element) => element.textContent === needle);
            if (!match) return null;
            const style = getComputedStyle(match);
            return {
                ellipsis: style.textOverflow,
                clipped: match.scrollWidth > match.clientWidth + 1,
                whiteSpace: style.whiteSpace,
            };
        }, value);
        for (const value of ["LIVE_READ_ONLY", "CAPITAL_PROTECTION_STANDARD"]) {
            const clipped = await wrapCheck(value);
            expect(clipped, `${value} must render in a critical wrap field`).not.toBeNull();
            expect(clipped.ellipsis, `${value} must not be CSS-ellipsized`).toBe("clip");
            expect(clipped.clipped, `${value} must not be visually truncated`).toBe(false);
        }
    });
});
