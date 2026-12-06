import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) => readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("shared application projection card exposes status, comparison, projection, consequences, and unified actions", async () => {
    const source = await readSource("MoneyManagementApplicationProjectionCard.jsx");
    for (const expected of ["MM configuration application and effect projection", "APPLIED SETTINGS", "EDITING PREVIEW", "PROJECTED EFFECTS", "DETAILED PROJECTION", "PROJECTED MM VALUES", "POSSIBLE CONSEQUENCES", "DISCARD CHANGES", "PREVIEW CHANGES", "VALIDATE", "SAVE CONFIGURATION"]) assert.match(source, new RegExp(expected));
    assert.match(source, /moneyManagement\.resetConfigurationDraft/);
    assert.match(source, /moneyManagement\.saveConfiguration/);
    assert.doesNotMatch(source, /botStart|placeOrder|createOrder|setLeverage/);
});

test("NORMAL visual overview owns the shared card and the page places five tabs before content", async () => {
    const [page, overview, visual] = await Promise.all([
        readFile(new URL("../../pages/MoneyManagementPage.jsx", import.meta.url), "utf8"),
        readSource("MoneyManagementOverviewWorkspace.jsx"),
        readSource("MoneyManagementNormalVisualOverview.jsx"),
    ]);
    const tabs = page.indexOf(`<nav aria-label="Money Management sections" className="mm-tabs" role="tablist">`);
    const panel = page.indexOf("className=\"mm-tab-panel\"");
    assert.ok(tabs >= 0 && panel > tabs);
    assert.match(page, /MoneyManagementOverviewWorkspace/);
    assert.match(page, /createMoneyManagementApplicationProjectionViewModel/);
    for (const tab of ["OVERVIEW", "CONFIGURATION", "MONITORING", "SIMULATION", "ANALYSIS"]) assert.match(page, new RegExp(tab));
    assert.match(page, /MoneyManagementProfileSelector/);
    assert.match(overview, /MoneyManagementNormalVisualOverview/);
    assert.match(visual, /<MoneyManagementApplicationProjectionCard/);
    assert.match(visual, /overviewOnly/);
});

test("configuration workspace renders seven compact numbered card summaries", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    for (const icon of ["01", "02", "03", "04", "05", "06", "07"]) assert.match(source, new RegExp(`icon="${icon}"`));
    assert.match(source, /mm-config-card-heading/);
});

test("risk primitive renders an explicitly labelled compact utilization bar with disclosure", async () => {
    const [source, styles] = await Promise.all([
        readSource("MoneyManagementRiskPrimitives.jsx"),
        readFile(new URL("../../styles/money-management-overview.css", import.meta.url), "utf8"),
    ]);
    assert.match(source, /LIMIT UTILIZATION（上限使用率）/);
    assert.match(source, /CURRENT VALUE（現在値）/);
    assert.match(source, /VIEW RISK DETAILS（リスク詳細を表示）/);
    assert.match(source, /percent === null \? "UNKNOWN"/);
    assert.match(styles, /mm-gauge__meter-track/);
    assert.doesNotMatch(source, /percent === null \? "0/);
});
