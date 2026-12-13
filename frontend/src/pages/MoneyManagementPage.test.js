import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { MONEY_MANAGEMENT_CARD_TITLES } from "../components/money-management/moneyManagementLayout.js";

const readSource = async (path) => readFile(new URL(path, import.meta.url), "utf8");

test("Money Management shell defines the complete R1 card layout", () => {
    assert.equal(MONEY_MANAGEMENT_CARD_TITLES.length, 17);
    assert.deepEqual(MONEY_MANAGEMENT_CARD_TITLES, [
        "Equity / Peak Equity", "Realized PnL", "Drawdown", "Risk / Exposure",
        "Capital", "Risk", "Exposure", "Performance", "Runtime", "Risk State",
        "Configuration", "Recovery", "Statistics", "Projection", "Timeline",
        "History", "Future Chart",
    ]);
    assert.equal(new Set(MONEY_MANAGEMENT_CARD_TITLES).size, 17);
});

test("page composes the five authoritative workspaces and profile selector", async () => {
    const source = await readSource("./MoneyManagementPage.jsx");
    for (const expected of [
        "MoneyManagementHeader", "MoneyManagementPriorityStatus", "MoneyManagementMasterControlStatusPanel", "MoneyManagementOverviewWorkspace",
        "MoneyManagementConfigurationWorkspace", "MoneyManagementPropTabWorkspace",
        "MoneyManagementMonitoringWorkspace",
        "MoneyManagementAnalysisWorkspace", "createCurrentConfigurationViewModel",
        "createRiskGaugeViewModel", "createAccountSurvivalViewModel", "MM_PROFILE",
        "useMoneyManagement", "MoneyManagementProfileSelector", "viewModel.banner", "OVERVIEW", "CONFIGURATION", "MONITORING",
        "SIMULATION", "ANALYSIS",
    ]) assert.match(source, new RegExp(expected));
    assert.match(source, /useState\("OVERVIEW"\)/);
    assert.equal((source.match(/Object\.freeze\(\{ id:/g) ?? []).length, 5);
    assert.doesNotMatch(source, /console\.|canvas|<svg|<table|<form/iu);
});

test("page renders active MM status and five tabs before isolated workspaces", async () => {
    const source = await readSource("./MoneyManagementPage.jsx");
    const markers = [
        "<MoneyManagementHeader", "<MoneyManagementPriorityStatus", "<MoneyManagementMasterControlStatusPanel",
        "<nav aria-label=\"Money Management sections\" className=\"mm-tabs\" role=\"tablist\">",
        "className=\"mm-tab-panel\"",
    ];
    const positions = markers.map((marker) => source.indexOf(marker));
    assert.ok(positions.every((position) => position >= 0), "all markers present");
    for (let index = 1; index < positions.length; index += 1) {
        assert.ok(positions[index - 1] < positions[index], `${markers[index - 1]} must precede ${markers[index]}`);
    }
});

test("priority status separates MM state, trading authority, capital, risk and root blocker", async () => {
    const source = await readSource("../components/money-management/MoneyManagementPriorityStatus.jsx");
    for (const label of ["MM STATUS", "TRADING STATUS", "MODE", "ACCOUNT CAPITAL", "RISK PER TRADE", "DAILY LOSS LIMIT", "MAXIMUM DRAWDOWN", "ACTIVE MM RULES", "ROOT BLOCKER"]) {
        assert.match(source, new RegExp(label));
    }
    assert.match(source, /MM OFFはTRADING READYを意味しません/);
    assert.match(source, /current\?\.freshness === "FRESH"/);
    assert.doesNotMatch(source, /fetch\(|saveConfiguration|placeOrder|createOrder/);
});

test("five-tab navigation preserves ARIA selection and keyboard operation", async () => {
    const source = await readSource("./MoneyManagementPage.jsx");
    for (const expected of ["role=\"tablist\"", "role=\"tab\"", "role=\"tabpanel\"", "aria-selected", "aria-controls", "ArrowLeft", "ArrowRight", "Home", "End", "tabIndex"]) assert.match(source, new RegExp(expected));
});

test("configuration interaction remains draft-only until explicit Save", async () => {
    const source = await readSource("./MoneyManagementPage.jsx");
    assert.match(source, /useMoneyManagement\(\{ allowDraftPersistence: false \}\)/);
});

test("PROP profile uses a dedicated Overview and never receives NORMAL MM gauges", async () => {
    const [overview, prop] = await Promise.all([
        readSource("../components/money-management/MoneyManagementOverviewWorkspace.jsx"),
        readSource("../components/money-management/MoneyManagementPropOverview.jsx"),
    ]);
    assert.match(overview, /!isProp && <MoneyManagementNormalVisualOverview/);
    assert.match(overview, /isProp && <MoneyManagementPropOverview/);
    assert.match(prop, /NOT CONNECTED/);
    assert.match(prop, /NORMAL MM values are not reused as PROP contract facts/);
    assert.doesNotMatch(prop, /MoneyManagementRiskVisualization/);
});

test("PROP has five honest screens and never reuses NORMAL monitoring, simulation, or analysis", async () => {
    const [page, propTabs] = await Promise.all([
        readSource("./MoneyManagementPage.jsx"),
        readSource("../components/money-management/MoneyManagementPropTabWorkspace.jsx"),
    ]);
    assert.match(page, /isProp && tab !== "OVERVIEW"/);
    assert.match(page, /MoneyManagementPropTabWorkspace/);
    assert.match(page, /PROP_RUNTIME_NOT_CONNECTED/);
    assert.match(page, /className="mm-prop-runtime-status"/);
    assert.doesNotMatch(page, /data-paper-protection|PAPER保護/);
    assert.match(page, /保護状態の読み方/);
    for (const screen of ["CONFIGURATION", "MONITORING", "SIMULATION", "ANALYSIS"]) assert.match(propTabs, new RegExp(screen));
    for (const boundary of ["NOT CONNECTED", "NOT IMPLEMENTED", "UNKNOWN"]) assert.match(propTabs, new RegExp(boundary));
    assert.doesNotMatch(propTabs, /MoneyManagementMonitoringWorkspace|MoneyManagementSimulationWorkspace|MoneyManagementAnalysisWorkspace/);
});

test("CardShell supports one header, loading, content, and placeholder states", async () => {
    const source = await readSource("../components/money-management/MoneyManagementCardShell.jsx");
    assert.match(source, /mi-panel mm-card/);
    assert.match(source, /mi-panel__title/);
    assert.match(source, /mi-panel__content/);
    assert.match(source, /mm-card__body/);
    assert.equal(source.match(/Coming Soon/g)?.length, 1);
    assert.equal(source.match(/Loading/g)?.length, 1);
    assert.doesNotMatch(source, /button|input|select|textarea|canvas|svg/iu);
});

test("compact status bar and responsive layout retain console primitives", async () => {
    const [header, styles] = await Promise.all([
        readSource("../components/money-management/MoneyManagementHeader.jsx"),
        readSource("../styles/money-management.css"),
    ]);
    assert.match(header, /mm-status-bar/);
    assert.doesNotMatch(header, /Capital Protection/);
    assert.doesNotMatch(header, /mi-header__title|mi-header__subtitle/);
    for (const expected of ["MoneyManagementStatusBadge", "header.mode", "header.connection", "MoneyManagementManualRefreshControl", "header.updated", "refresh.disabledReason"]) assert.match(header, new RegExp(expected));
    for (const reused of ["mi-page", "mi-panel", "mi-panel__title", "mi-panel__content"]) {
        assert.match(`${await readSource("./MoneyManagementPage.jsx")} ${header} ${await readSource("../components/money-management/MoneyManagementCardShell.jsx")}`, new RegExp(reused));
    }
    assert.match(styles, /repeat\(5, minmax\(0, 1fr\)\)/);
    assert.match(styles, /repeat\(2, minmax\(0, 1fr\)\)/);
    assert.match(styles, /@media \(max-width: 1100px\)/);
    assert.doesNotMatch(styles, /#[0-9a-f]{3,8}/iu);
});

test("redesign adds the dark console gauge, zone, and tab surfaces", async () => {
    const styles = await readSource("../styles/money-management.css");
    for (const expected of [
        ".mm-profile-selector", ".mm-current-config", ".mm-revision-grid", ".mm-gauge",
        ".mm-gauge__meter", ".mm-zone-badge--safe", ".mm-zone-badge--caution",
        ".mm-zone-badge--danger", ".mm-zone-badge--too-strict", ".mm-zone-badge--unknown",
        ".mm-tabs", ".mm-overview-workspace", ".mm-survival-grid", ".mm-prop-table",
    ]) assert.match(styles, new RegExp(expected.replace(/[.[\]]/g, "\\$&")));
    assert.match(styles, /@media \(prefers-reduced-motion: reduce\)/);
    assert.doesNotMatch(styles, /#[0-9a-f]{3,8}/iu);
});

test("App and primary navigation register the Money Management route", async () => {
    const [app, navigation] = await Promise.all([
        readSource("../App.jsx"),
        readSource("../components/appNavigationRoutes.js"),
    ]);
    assert.match(app, /from "\.\/pages\/MoneyManagementPage"/);
    assert.match(app, /MONEY_MANAGEMENT_PATH = "\/money-management"/);
    assert.match(navigation, /MONEY MANAGEMENT/);
    assert.match(navigation, /"\/money-management"/);
});
