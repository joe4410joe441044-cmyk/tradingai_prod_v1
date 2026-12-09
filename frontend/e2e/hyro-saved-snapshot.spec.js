import fs from "node:fs";
import process from "node:process";

import { expect, test } from "@playwright/test";

import { createEmergencyMock } from "./support/emergencyMock.js";

const enabled = process.env.EXPECT_HYRO_SAVED_SNAPSHOT === "true";
const evidenceDirectory = new URL("../../tmp/chatgpt_reviews/work_ff_02_ui_evidence/", import.meta.url);
const evidencePath = new URL("hyro_saved_snapshot_browser_acceptance.json", evidenceDirectory);
const screenshotPath = new URL("hyro_saved_snapshot_browser.png", evidenceDirectory);

const snapshot = () => ({
    schemaVersion: "hyro-saved-snapshot-projection/v1",
    dataSource: "SAVED_SNAPSHOT",
    notLiveObservation: true,
    snapshotSha256: "8d8f209e902316c647d9b8e82aa3e75747fa71c0e2e490640bdde47b36edfa70",
    observedAtUtc: "2026-11-28T07:02:20.883765+00:00",
    provider: "HYROTRADER",
    providerLabel: "HyroTrader",
    accountContext: {
        accountType: "PROP",
        accountScope: "CURRENT_TRIAL_ONLY",
        propProgram: "HYROTRADER",
        propPhase: "CHALLENGE",
        challengeStatus: "active",
        stageType: "evaluation",
        stagePresent: true,
        executionMode: "EXTERNAL_SIMULATION",
        executionVenue: "BYBIT_DEMO",
        officialReadVenue: "HYRO_MCP",
        identityVerified: true,
    },
    freshness: {
        className: "HISTORICAL_SNAPSHOT",
        status: "HISTORICAL_FRESH",
        notLiveObservation: true,
        ageSeconds: 180,
        stale: false,
    },
    stageMetrics: {
        available: true,
        authority: "HISTORICAL_OBSERVATION_NOT_EXECUTABLE_CAPITAL",
        equity: { value: "24999.834525573635", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        currentLoss: { value: "0.165474426365", currency: "USDT", currencyAuthority: "HYROTRADER_PROP_PROGRAM" },
        violations: 0,
        positionsCount: 0,
        openOrdersCount: 0,
    },
    completeness: {
        account: true,
        positions: "COMPLETE",
        positionsPages: 1,
        openOrders: "COMPLETE",
        openOrdersPages: 1,
        conditionalOpenOrders: "UNKNOWN",
        conditionalOpenOrdersSource: "UNCONFIRMED_NOT_CALLED",
        flatClaim: "FLAT_CONFIRMED",
        universe: "UNKNOWN",
        universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0,
        universeAccountVerified: false,
        accountInstrumentAuthority: "UNAVAILABLE",
        propRuleAuthority: "UNAVAILABLE",
        marketDataAuthority: "UNAVAILABLE",
        instrumentMetadataAuthority: "PARTIAL",
    },
    unavailableFields: ["conditionalOpenOrders", "universeCompleteness", "accountInstrumentAuthority", "selectedSymbol"],
    marketSelection: {
        status: "NO_EXECUTABLE_SYMBOL",
        selectionStatus: "NO_EXECUTABLE_SYMBOL",
        stage: "CHALLENGE",
        selectedSymbol: null,
        universeCompleteness: "UNKNOWN",
        universeStatus: "UNKNOWN_UNIVERSE",
        universeInstrumentCount: 0,
        universeCountIsVerifiedEmpty: false,
        accountInstrumentAuthority: "UNAVAILABLE",
        accountInstrumentReasons: ["ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE"],
        propRuleAuthority: "UNAVAILABLE",
        propRuleReason: "PROP_RULE_AUTHORITY_UNAVAILABLE",
        marketDataSource: "BYBIT_DEMO_PUBLIC",
        marketDataAvailable: false,
        marketDataAuthority: "UNAVAILABLE",
        marketDataReason: "BYBIT_DEMO_PUBLIC_MARKET_DATA_SOURCE_UNAVAILABLE",
        marketDataCompatibility: "UNKNOWN",
        liquidityStatus: "NOT_EVALUATED",
        mmEntryLocked: true,
        orderAuthority: false,
        executionAuthority: "NONE",
        requiresExecutionTimeRevalidation: true,
        fallbackApplied: false,
        microEdgeStatus: "NO_EXECUTABLE_SYMBOL",
        microEdgeOrderSent: false,
        reasons: [
            "UNIVERSE_COMPLETENESS_UNKNOWN",
            "SELECTION_NOT_ACTIONABLE",
            "MM_ENTRY_LOCKED",
            "PROP_AUTHORITY_UNAVAILABLE",
            "LIQUIDITY_NOT_EVALUATED",
        ],
    },
    safety: {
        orderAuthority: false,
        executionAuthority: "NONE",
        mutationCallCount: 0,
        orderCallCount: 0,
        productionImpact: "NONE",
        notLiveObservation: true,
    },
});

test.describe("Hyro saved snapshot read-only UI", () => {
    test.skip(!enabled, "Set EXPECT_HYRO_SAVED_SNAPSHOT=true to run the saved snapshot acceptance flow");

    test("authenticated operator sees saved snapshot without live calls or execution authority", async ({ page, context }) => {
        fs.mkdirSync(evidenceDirectory, { recursive: true, mode: 0o700 });
        const evidence = {
            result: "FAIL",
            snapshotRequests: 0,
            nonGetRequests: [],
            externalRequests: [],
            mutationRequests: [],
            pageErrors: [],
        };

        let authenticated = false;
        const emergency = createEmergencyMock();
        await context.addCookies([{ name: "tradingai_csrf", value: "fixture-csrf", domain: "127.0.0.1", path: "/" }]);
        page.on("pageerror", (error) => evidence.pageErrors.push(String(error.message || error)));
        page.on("request", (request) => {
            const url = new URL(request.url());
            if (!["127.0.0.1", "localhost"].includes(url.hostname)) evidence.externalRequests.push(request.url());
            if (/saved-snapshot/.test(url.pathname)) {
                evidence.snapshotRequests += 1;
                if (request.method().toUpperCase() !== "GET") evidence.nonGetRequests.push(request.url());
            }
            if (/(order|start|stop|arm|trade|execute|cancel|close|flatten|preview)/i.test(url.pathname)
                && request.method().toUpperCase() !== "GET") {
                evidence.mutationRequests.push({ method: request.method(), path: url.pathname });
            }
        });

        await emergency.install(page);
        await page.route("**/api/auth/**", async (route) => {
            const path = new URL(route.request().url()).pathname;
            if (path === "/api/auth/status") {
                await route.fulfill({ status: authenticated ? 200 : 401, contentType: "application/json", body: JSON.stringify({ status: authenticated ? "AUTHENTICATED" : "UNAUTHENTICATED" }) });
            } else if (path === "/api/auth/login") {
                authenticated = true;
                await route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "AUTHENTICATED" }) });
            } else {
                await route.fulfill({ status: 404, body: "{}" });
            }
        });
        await page.route("**/api/prop-accounts/hyro-trial/saved-snapshot**", async (route) => {
            await route.fulfill({
                status: 200,
                contentType: "application/json",
                headers: { "cache-control": "no-store" },
                body: JSON.stringify({ ok: true, snapshot: snapshot() }),
            });
        });

        await page.goto("/", { waitUntil: "networkidle" });
        await expect(page.locator("#operator-credential")).toBeVisible();
        await page.locator("#operator-credential").fill("offline-operator");
        await page.getByRole("button", { name: "Login", exact: true }).click();
        await expect(page.getByText("Authenticated（認証済み）")).toBeVisible();

        await page.getByRole("button", { name: "PROP口座 — HyroTrader" }).click();
        await page.getByRole("button", { name: "チャレンジ選択（一覧取得）" }).click();
        await page.getByTestId("hyro-challenge-select").selectOption("hyro-sample-free-trial-a");
        await page.getByRole("button", { name: "ACCOUNT STATUS" }).click();

        const panel = page.getByTestId("hyro-saved-snapshot");
        await expect(panel).toBeVisible();
        await expect(panel.getByTestId("hyro-snapshot-not-live")).toContainText("SAVED_SNAPSHOT");
        await expect(panel.getByTestId("hyro-snapshot-data-source")).toHaveText("SAVED_SNAPSHOT");
        await expect(panel.getByTestId("hyro-snapshot-provider")).toHaveText("HyroTrader");
        await expect(panel.getByTestId("hyro-snapshot-observed-at")).toContainText("2026-11-28T07:02:20.883Z");
        await expect(panel.getByTestId("hyro-snapshot-freshness")).toContainText("HISTORICAL_FRESH");
        await expect(panel.getByTestId("hyro-snapshot-equity")).toContainText("24999.834525573635 USDT");
        await expect(panel.getByTestId("hyro-snapshot-current-loss")).toContainText("0.165474426365 USDT");
        await expect(panel.getByTestId("hyro-snapshot-conditional-orders")).toHaveText("UNKNOWN");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("UNIVERSE_COMPLETENESS=UNKNOWN");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("ACCOUNT_INSTRUMENT_AUTHORITY_UNAVAILABLE");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("PROP_RULE_AUTHORITY_UNAVAILABLE");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("MARKET_DATA_SOURCE_UNAVAILABLE");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("LIQUIDITY_NOT_EVALUATED");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("MM_ENTRY_LOCKED");
        await expect(panel.getByTestId("hyro-snapshot-selection-codes")).toContainText("NO_EXECUTABLE_SYMBOL");
        await expect(panel.getByTestId("hyro-snapshot-safety")).toContainText("ORDER AUTHORITY NONE");
        await expect(panel.getByTestId("hyro-snapshot-safety")).toContainText("EXECUTION AUTHORITY: NONE");
        // ACCOUNT STATUS retains only a compact historical selection summary.
        await expect(panel.getByTestId("hyro-snapshot-market-selection-summary")).toBeVisible();
        await expect(panel.getByTestId("hyro-snapshot-selection-provider")).toHaveText("HyroTrader");
        await expect(panel.getByTestId("hyro-snapshot-selection-symbol")).toHaveText("NO_EXECUTABLE_SYMBOL");
        await expect(panel.getByTestId("hyro-snapshot-market-intelligence-link")).toHaveAttribute("href", "/market-intelligence");
        await expect(panel.getByTestId("auto-market-selection-card")).toHaveCount(0);
        await expect(panel.getByRole("button", { name: /START|STOP|ORDER|CANCEL|CLOSE|注文|発注/i })).toHaveCount(0);

        // The single common provider-aware card now lives in MARKET INTELLIGENCE.
        await page.getByRole("button", { name: "MARKET INTELLIGENCE" }).click();
        const miCard = page.getByTestId("auto-market-selection-card");
        await expect(miCard).toBeVisible();
        await expect(page.getByTestId("ams-account-context")).toContainText("PROP / HyroTrader");
        // KuCoin market analysis is not presented as PROP information.
        await expect(page.getByTestId("prop-market-analysis-unavailable")).toBeVisible();
        await expect(miCard.getByTestId("ams-provider-selection")).toHaveCount(0);
        await miCard.getByTestId("auto-market-selection-provider-toggle").click();
        await expect(page.getByTestId("ams-provider-selection")).toContainText("HYROTRADER");
        await expect(page.getByTestId("ams-provider-selection")).toContainText("UNIVERSE COMPLETENESS");
        await expect(page.getByTestId("ams-provider-selection")).toContainText("NO — READ ONLY");
        await expect(miCard.getByTestId("auto-market-selection-reselect")).toBeDisabled();
        await expect(miCard.getByTestId("ams-saved-snapshot-badge")).toContainText("SAVED_SNAPSHOT · NOT LIVE");
        await expect(miCard.getByRole("button", { name: /START|STOP|ORDER|CANCEL|CLOSE|注文|発注/i })).toHaveCount(0);
        await expect(page.getByTestId("mi-provider-scope-notice")).toBeVisible();

        await page.screenshot({ path: screenshotPath.pathname, fullPage: true });

        await expect(page.locator("text=/acc_FIXTURE000000000000000000000000|0123456789abcdef|secret-token/")).toHaveCount(0);

        evidence.externalRequests.push(...emergency.getExternalRequests());
        evidence.unexpectedApiRequests = emergency.getUnexpectedApiRequests();
        const pass = evidence.snapshotRequests === 3
            && evidence.nonGetRequests.length === 0
            && evidence.externalRequests.length === 0
            && evidence.mutationRequests.length === 0
            && evidence.pageErrors.length === 0
            && evidence.unexpectedApiRequests.length === 0;
        evidence.result = pass ? "PASS" : "FAIL";
        fs.writeFileSync(evidencePath, `${JSON.stringify(evidence, null, 2)}\n`, { mode: 0o600 });

        expect(evidence.snapshotRequests).toBe(3);
        expect(evidence.nonGetRequests).toEqual([]);
        expect(evidence.externalRequests).toEqual([]);
        expect(evidence.mutationRequests).toEqual([]);
        expect(evidence.pageErrors).toEqual([]);
        expect(evidence.unexpectedApiRequests).toEqual([]);
        expect(evidence.result).toBe("PASS");
    });
});
