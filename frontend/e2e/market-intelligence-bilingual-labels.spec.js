import { test, expect } from "@playwright/test";

const HARNESS = "/e2e/support/mi-bilingual-harness.html";
const EVIDENCE_DIR = globalThis.process?.env?.G6_EVIDENCE_DIR || "/tmp/opencode";

const overflowedCriticalValues = (page) => page.evaluate(() => (
    Array.from(document.querySelectorAll(".ams-field--wrap .ams-field-value"))
        .filter((element) => element.scrollWidth > element.clientWidth + 1)
        .map((element) => element.textContent)
));

test.describe("Market Intelligence bilingual labels", () => {
    test.beforeEach(async ({ page }) => {
        await page.setViewportSize({ width: 1440, height: 900 });
        await page.goto(HARNESS);
    });

    test("MARKET VIEW / DOM / RECENT TRADES labels carry Japanese accompaniment", async ({ page }) => {
        const market = page.locator(".mi-market-view");
        for (const label of [
            "MARKET VIEW / 市場情報", "CURRENT PRICE / 現在価格",
            "BEST BID / 最良買値", "BEST ASK / 最良売値", "SPREAD / スプレッド",
            "ORDER BOOK / DOM（板情報）", "RECENT TRADES（約定履歴）",
            "TIME (LOCAL) / 時刻", "Price / 価格", "Size / 数量", "Total / 累積",
            "Marker / マーカー", "ROWS / 行数", "BOTH / 両方", "ASKS / 売板",
        ]) {
            await expect(market.getByText(label, { exact: false }).first()).toBeVisible();
        }
        await expect(market).toContainText("KUCOIN");
        await expect(market).toContainText("XRPUSDTM");

        const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(pageOverflow).toBeLessThanOrEqual(1);
        await page.screenshot({ path: `${EVIDENCE_DIR}/g6-market-view-bilingual.png`, fullPage: true });
    });

    test("AUTO MARKET SELECTION essential and DETAILS / DIAGNOSTICS are bilingual", async ({ page }) => {
        const card = page.getByTestId("auto-market-selection-card");
        for (const label of [
            "AUTO MARKET SELECTION / 自動市場選定",
            "SELECTION CONTROL / 選定コントロール",
            "MARKET MODE / 市場モード",
            "CAPITAL SAFETY / 資金安全",
            "ORDER AUTHORITY / 注文権限",
            "ACTIVE SYMBOL / 現在銘柄",
            "TOP CANDIDATE / 最有力候補 · PREVIEW",
            "AVAILABLE CAPITAL / 利用可能資金", "RISK BUDGET / リスク予算",
            "CURRENT REASON / 現在の理由",
        ]) {
            await expect(card.getByText(label, { exact: false }).first()).toBeVisible();
        }
        await expect(page.getByTestId("auto-market-selection-capital-toggle-panel")).toHaveCount(0);
        await expect(page.getByTestId("auto-market-selection-ranking-toggle-panel")).toHaveCount(0);
        await expect(page.getByTestId("auto-market-selection-diagnostics-toggle-panel")).toHaveCount(0);
        expect(await overflowedCriticalValues(page)).toEqual([]);
        await page.screenshot({ path: `${EVIDENCE_DIR}/g6-ams-collapsed.png`, fullPage: true });

        // Capital disclosure (bilingual labels + full wrapped values).
        await page.getByTestId("auto-market-selection-capital-toggle").click();
        const capital = page.getByTestId("auto-market-selection-capital-toggle-panel");
        await expect(capital).toBeVisible();
        for (const label of [
            "CAPITAL DETAILS / 資金詳細", "CAPITAL EVIDENCE / 資金証跡",
            "REMAINING EXPOSURE / 残り許容エクスポージャー", "MM REGIME / MM運用状態",
            "CONTRACT CONSTRAINTS / 契約制約",
        ]) {
            await expect(card.getByText(label, { exact: false }).first()).toBeVisible();
        }
        await expect(capital).toContainText("CAPITAL_PROTECTION_STANDARD");

        // Ranking disclosure.
        await page.getByTestId("auto-market-selection-ranking-toggle").click();
        const ranking = page.getByTestId("auto-market-selection-ranking-toggle-panel");
        await expect(ranking).toBeVisible();
        await expect(ranking.getByText("RANKED CANDIDATES / 候補ランキング").first()).toBeVisible();
        await expect(ranking.getByText("SELECTION RESULT / 選定結果").first()).toBeVisible();

        // Diagnostics disclosure.
        await page.getByTestId("auto-market-selection-diagnostics-toggle").click();
        const diagnostics = page.getByTestId("auto-market-selection-diagnostics-toggle-panel");
        await expect(diagnostics).toBeVisible();
        for (const label of [
            "LAST EVALUATED / 最終評価", "SELECTION MODE / 選定モード", "NEXT REQUESTED SYMBOL / 次回要求銘柄",
            "AUTO RUNTIME MODE / 自動実行モード", "CYCLE STATUS / サイクル状態",
            "SCANNER / スキャナー", "DIAGNOSTICS / 詳細診断",
            "SYMBOL SWITCH / 銘柄切替", "LAST CYCLE REASONS / 前回サイクルの理由",
        ]) {
            await expect(card.getByText(label, { exact: false }).first()).toBeVisible();
        }
        await expect(diagnostics).toContainText("MM_STALE");
        expect(await overflowedCriticalValues(page)).toEqual([]);
        const pageOverflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
        expect(pageOverflow).toBeLessThanOrEqual(1);
        await page.screenshot({ path: `${EVIDENCE_DIR}/g6-ams-details-expanded.png`, fullPage: true });
    });
});
