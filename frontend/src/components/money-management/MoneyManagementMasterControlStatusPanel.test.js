import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = async (path) => readFile(new URL(path, import.meta.url), "utf8");

test("master panel renders one full-width four-column status surface", async () => {
    const source = await readSource("./MoneyManagementMasterControlStatusPanel.jsx");
    assert.match(source, /aria-label="MM MASTER CONTROL & CURRENT STATUS"/);
    assert.match(source, /data-testid="mm-master-control-status"/);
    for (const column of ["master", "configuration", "effective", "runtime"]) {
        assert.match(source, new RegExp(`data-column="${column}"`));
    }
    for (const heading of [
        "MASTER CONTROL",
        "CONFIGURATION",
        "EFFECTIVE RULES",
        "RUNTIME / EXECUTION",
        "AUTO EXPLANATION",
    ]) {
        assert.match(source, new RegExp(heading));
    }
    assert.match(source, /data-master-action="ON"/);
    assert.match(source, /data-master-action="OFF"/);
    assert.match(source, /role="group"/);
    assert.doesNotMatch(source, /<form|<table|<svg|<canvas/iu);
});

test("master panel delegates persistence to the MM single writer", async () => {
    const source = await readSource("./MoneyManagementMasterControlStatusPanel.jsx");
    assert.match(source, /moneyManagement\.setGlobalEnabled/);
    assert.doesNotMatch(source, /\/api\/money-management/);
    assert.doesNotMatch(source, /fetch\(|axios/);
    assert.match(source, /UNSAVED DRAFT/);
    assert.match(source, /REVISION CONFLICT/);
});

test("master panel does not hardcode MM thresholds", async () => {
    const source = await readSource("./MoneyManagementMasterControlStatusPanel.jsx");
    // No literal percentages / budgets may be invented by the UI layer.
    assert.doesNotMatch(source, /\b(?:daily|weekly|monthly)BlockPercent\s*:/);
    assert.doesNotMatch(source, /\bmaximumDrawdownPercent\s*:/);
    assert.doesNotMatch(source, /\briskPerTradePercent\s*:/);
    assert.doesNotMatch(source, /\bdailyBlockPercent\s*:\s*"/);
    assert.doesNotMatch(source, /riskBudget\s*:\s*"/);
});

test("production page places the master panel and profile selector above the five-tab workspace", async () => {
    const source = await readSource("../../pages/MoneyManagementPage.jsx");
    const banner = source.indexOf("{viewModel.banner &&");
    const panel = source.indexOf("<MoneyManagementMasterControlStatusPanel");
    const tabs = source.indexOf("<nav aria-label=\"Money Management sections\"");
    assert.ok(banner >= 0);
    assert.ok(panel > banner);
    assert.ok(tabs > panel);
    assert.match(source, /displayState=\{viewModel\.state\}/);
    assert.match(source, /CONFIGURATION/);
    assert.match(source, /MONITORING/);
    assert.match(source, /MM OVERVIEW/);
    assert.match(source, /SIMULATION/);
    assert.match(source, /ANALYSIS & PROJECTION/);
    assert.match(source, /MoneyManagementProfileSelector/);
});

test("master panel CSS is full-width and responsive four/two/one columns", async () => {
    const styles = await readSource("../../styles/money-management.css");
    assert.match(styles, /\.mm-master-panel\s*\{/);
    assert.match(styles, /width:\s*100%/);
    assert.match(styles, /grid-template-columns:\s*repeat\(4,\s*minmax\(0,\s*1fr\)\)/);
    assert.match(styles, /@media \(max-width: 1100px\)[\s\S]*?mm-master-panel__grid[\s\S]*?repeat\(2,\s*minmax\(0,\s*1fr\)\)/);
    assert.match(styles, /@media \(max-width: 760px\)[\s\S]*?mm-master-panel__grid[\s\S]*?minmax\(0,\s*1fr\)/);
    assert.doesNotMatch(styles.match(/\.mm-master-panel[\s\S]*$/)?.[0] ?? "", /#[0-9a-f]{3,8}/iu);
});


test("shared dashboard card is read-only, navigates in-app, and fails closed across account contexts", async () => {
    const source = await readSource("./MoneyManagementStatusCard.jsx");
    assert.match(source, /createMoneyManagementMasterStatusViewModel/);
    assert.equal(source.includes(`navigateTo("/money-management#configuration")`), true);
    assert.match(source, /accountContext === "NORMAL_TRADING"/);
    assert.equal(source.includes(`moneyManagement?.accountContext === accountContext`), true);
    assert.match(source, /contextScopedMoneyManagement/);
    for (const token of ["fetch(", "axios", "updateConfiguration", "saveConfiguration", "setGlobalEnabled"]) {
        assert.equal(source.includes(token), false, token);
    }
    for (const label of ["MM MASTER", "CONFIGURATION", "EFFECTIVE", "RUNTIME", "ACTIVE RULES", "BLOCK REASONS", "AVAILABLE CAPITAL", "CAPITAL BASIS", "RISK BUDGET", "COMPOUNDING"]) {
        assert.match(source, new RegExp(label));
    }
});

test("MM configuration section is a routable in-page target", async () => {
    const source = await readSource("./MoneyManagementBottomSection.jsx");
    assert.match(source, /id="configuration"/);
    assert.match(source, /open=\{configurationOpen\}/);
    assert.match(source, /onToggle=/);
    assert.equal(source.includes(`location?.hash === "#configuration"`), true);
});
