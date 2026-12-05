import { expect, test } from "@playwright/test";

const evidenceDirectory = "../docs/dd-mm-ui-visual-reorganization/evidence";

const configuration = {
    available: true,
    enabled: true,
    dailyWarningPercent: "1.00",
    dailyBlockPercent: "1.50",
    weeklyWarningPercent: "2.00",
    weeklyBlockPercent: "3.00",
    monthlyWarningPercent: "3.50",
    monthlyBlockPercent: "4.00",
    maximumDrawdownPercent: "5.00",
    totalExposurePercent: "20.00",
    riskPerTradePercent: "0.50",
    maximumPositionNotional: "100.00",
    singleSymbolExposurePercent: "10.00",
    maximumLeverage: "5",
    compoundingEnabled: false,
    revision: 41,
    source: "PERSISTED",
    updatedAt: "2026-12-05T08:30:00Z",
    authority: {
        schemaVersion: "money-management-authority/v1",
        globalEnabled: true,
        explicit: true,
        source: "PERSISTED",
        needsReconfirmation: false,
        rules: {
            dailyLoss: true,
            weeklyLoss: true,
            monthlyLoss: true,
            maximumDrawdown: true,
            riskPerTrade: true,
            totalExposure: true,
            singleSymbolExposure: true,
            maximumPositionNotional: true,
            maximumLeverage: true,
            compounding: false,
            smallAccount: false,
        },
        ruleStates: {},
        effectiveRules: ["dailyLoss", "weeklyLoss", "monthlyLoss", "maximumDrawdown", "riskPerTrade", "totalExposure"],
        quarantinedRules: ["profitLock", "cooldowns", "recoveryMultipliers", "multiBot"],
    },
};

const status = {
    schemaVersion: "money-management-http/v1",
    mode: "PAPER",
    available: true,
    enabled: true,
    lifecycleState: "RUNNING",
    riskState: "NORMAL",
    recommendedAction: "CONTINUE",
    executionEntryAllowed: true,
    warningReasons: [],
    holdReasons: [],
    blockReasons: [],
    diagnosticReasons: [],
    metricsStatus: "AVAILABLE",
    capitalAuthorityStatus: "AVAILABLE",
    runtimeTradingMetricsStatus: "AVAILABLE",
    projectionStatus: "ALLOW",
    recoveryRequired: false,
    safeReason: null,
    generatedAt: "2026-12-05T08:31:00Z",
    revision: 52,
    sequence: 53,
    configurationRevision: 41,
    configuration,
    metrics: {
        status: "AVAILABLE",
        equity: "1000.25",
        availableCapital: "900.25",
        peakEquity: "1025.40",
        drawdownAmount: "25.15",
        drawdownPercent: "2.45",
        dailyPnl: "-12.50",
        weeklyPnl: "-3.10",
        monthlyPnl: "25.40",
        dailyTradeCount: 2,
        weeklyTradeCount: 5,
        monthlyTradeCount: 8,
        openExposure: "200.00",
        exposureLimit: "20.00",
        exposureUtilization: "40.00",
        openPositionState: "FLAT",
        riskUtilization: "35.00",
        riskLimitAmount: "5.00",
        currentRiskAmount: "1.75",
        reservedRiskAmount: "0.00",
        riskBudgetRemaining: "3.25",
        recommendedPositionNotional: "100.00",
        recommendedPositionQuantity: "1",
        metricsGeneratedAt: "2026-12-05T08:31:00Z",
    },
};

function monitoring(authority) {
    const asOf = "2026-12-05T08:31:00Z";
    const source = "MM_RUNTIME_OBSERVATION";
    return {
        viewAuthority: authority,
        dataAuthority: authority,
        availability: "AVAILABLE",
        semantics: "LAST_KNOWN",
        freshness: "LAST_KNOWN",
        source,
        asOf,
        snapshot: {
            authority,
            accountingAuthoritySource: authority === "PAPER" ? "PAPER_RUNTIME_EQUITY" : "REAL_LIVE_ACCOUNT_EQUITY",
            realizedPnlSemantics: authority === "PAPER" ? "PAPER_ENGINE_REPORTED_REALIZED_PNL" : "REALIZED_PNL_TODAY",
            source,
            capturedAt: asOf,
            riskState: "NORMAL",
            metrics: {
                equity: "1000.25",
                peakEquity: "1025.40",
                drawdownPercent: "2.45",
                realizedPnl: "25.40",
                unrealizedPnl: "0.00",
                openPositionState: "FLAT",
            },
            dailyPnl: "-12.50",
            weeklyPnl: "-3.10",
            monthlyPnl: "25.40",
        },
    };
}

function history(authority) {
    return [0, 1, 2, 3].map((index) => ({
        ...monitoring(authority).snapshot,
        eventId: `fixture-${authority}-${index + 1}`,
        sequence: index + 1,
        timestamp: `2026-12-0${index + 2}T08:31:00Z`,
        state: "NORMAL",
        eventType: "RUNTIME_METRICS_UPDATED",
        metrics: {
            ...monitoring(authority).snapshot.metrics,
            equity: String(970 + index * 10),
            peakEquity: "1025.40",
            realizedPnl: String(-10 + index * 8),
            drawdownPercent: String(5.5 - index),
            riskUtilization: String(20 + index * 5),
            exposureUtilization: String(30 + index * 4),
        },
    }));
}

async function installReadOnlyFixture(page, mutationRequests) {
    await page.route("**://*/api/**", async (route) => {
        const request = route.request();
        if (request.method() !== "GET") mutationRequests.push(`${request.method()} ${request.url()}`);
        const url = new URL(request.url());
        let body;
        if (url.pathname === "/api/money-management/status") body = status;
        else if (url.pathname === "/api/money-management/configuration") body = configuration;
        else if (url.pathname === "/api/money-management/monitoring") body = monitoring(url.searchParams.get("viewAuthority") ?? "PAPER");
        else if (url.pathname === "/api/money-management/history") body = { events: history(url.searchParams.get("authority") ?? "PAPER"), hasMore: false, nextCursor: null };
        else body = { detail: "ISOLATED_VISUAL_FIXTURE_NOT_AVAILABLE" };
        await route.fulfill({
            status: url.pathname.startsWith("/api/money-management/") ? 200 : 503,
            contentType: "application/json",
            body: JSON.stringify(body),
        });
    });
}

test("priority overview, charts, gauges and synchronized controls pass responsive acceptance", async ({ page }) => {
    const pageErrors = [];
    const mutationRequests = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await installReadOnlyFixture(page, mutationRequests);
    await page.goto("/money-management");
    await expect(page.locator(".mm-priority-status")).toBeVisible();
    await expect(page.locator(".mm-priority-status")).toContainText("ACCOUNT CAPITAL");
    await expect(page.locator(".mm-priority-status")).toContainText("1000.25 USDT");
    await expect(page.locator(".mm-compact-risk-grid--priority .mm-compact-risk")).toHaveCount(4);
    await expect(page.locator(".mm-overview-charts")).toBeVisible();
    await expect(page.locator(".mm-overview-charts svg.recharts-surface")).toHaveCount(4);
    await expect(page.locator(".mm-before-after-primary")).toBeVisible();

    await page.locator('[data-tab="configuration"]').click();
    await page.locator('[data-config-card="basic-mm"] > summary').click();
    const numberInput = page.locator("#mm-configuration-riskPerTradePercent");
    const slider = page.getByRole("slider", { name: "Risk Per Trade slider" });
    await numberInput.fill("0.75");
    await expect(slider).toHaveValue("0.75");
    await slider.focus();
    for (let step = 0; step < 5; step += 1) await slider.press("ArrowRight");
    await expect(numberInput).toHaveValue("0.8");
    await expect(page.getByLabel("Risk Per Trade before and after")).toContainText(/BEFORE[\s\S]*AFTER[\s\S]*DIFFERENCE/);

    await page.locator('[data-tab="overview"]').click();
    for (const viewport of [
        { name: "desktop", width: 1440, height: 900 },
        { name: "laptop", width: 1280, height: 800 },
        { name: "tablet", width: 768, height: 1024 },
        { name: "mobile", width: 390, height: 844 },
    ]) {
        await page.setViewportSize({ width: viewport.width, height: viewport.height });
        await expect(page.locator(".mm-priority-status")).toBeVisible();
        const overflow = await page.evaluate(() => ({
            client: document.documentElement.clientWidth,
            scroll: document.documentElement.scrollWidth,
        }));
        expect(overflow.scroll).toBeLessThanOrEqual(overflow.client + 1);
        await page.screenshot({ path: `${evidenceDirectory}/${viewport.name}-normal-overview.png`, fullPage: true });
    }

    await page.getByRole("button", { name: /PROP CHALLENGE/ }).click();
    await expect(page.locator(".mm-priority-status")).toContainText("PROP CHALLENGE");
    await expect(page.locator(".mm-priority-status")).toContainText("NOT CONNECTED");
    for (const tab of ["overview", "configuration", "monitoring", "simulation", "analysis"]) {
        await page.locator(`[data-tab="${tab}"]`).click();
        await expect(page.locator(`#mm-panel-${tab}`)).toBeVisible();
    }
    await page.screenshot({ path: `${evidenceDirectory}/desktop-prop-analysis.png`, fullPage: true });

    expect(pageErrors).toEqual([]);
    expect(mutationRequests).toEqual([]);
});
