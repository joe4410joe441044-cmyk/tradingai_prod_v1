import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("PHASE 4 monitoring keeps charts and does not invent a restart procedure", async () => {
    const [monitoring, charts] = await Promise.all([
        readSource("MoneyManagementMonitoringWorkspace.jsx"),
        readSource("MoneyManagementCapitalDrawdownSection.jsx"),
    ]);
    for (const label of [
        "Account / Capital",
        "Profit & Loss",
        "Drawdown",
        "Active Rules",
        "BLOCK / WARNING",
        "Remaining Risk Capacity",
        "STOP / RESTART",
        "推測しません",
    ]) {
        assert.match(monitoring, new RegExp(label));
    }
    assert.match(monitoring, /riskPrimary/);
    assert.match(charts, /title="Risk \/ Exposure"/);
    assert.match(charts, /mm-chart-secondary/);
});

test("PHASE 5 simulation labels hypothetical results and unimplemented comparisons", async () => {
    const source = await readSource("MoneyManagementSimulationWorkspace.jsx");
    for (const label of [
        "Before / After Risk",
        "Scenario Comparison",
        "Capital Impact",
        "Drawdown Projection",
        "Risk Reduction",
        "NOT IMPLEMENTED",
        "NO RUNTIME / CONFIG / ORDER SIDE EFFECTS",
    ]) {
        assert.match(source, new RegExp(label.replaceAll("/", "\\/")));
    }
});

test("PHASE 6 analysis separates history from unimplemented efficiency", async () => {
    const source = await readSource("MoneyManagementAnalysisWorkspace.jsx");
    for (const label of [
        "Profit / Loss Analysis",
        "Drawdown Analysis",
        "Risk Efficiency",
        "Historical Performance",
        "Period Comparison",
        "NOT IMPLEMENTED",
        "MoneyManagementAnalyticsSection",
    ]) {
        assert.match(source, new RegExp(label.replaceAll("/", "\\/")));
    }
});

test("PHASE 4 to 6 PROP screens stay disconnected from NORMAL workspaces", async () => {
    const source = await readSource("MoneyManagementPropTabWorkspace.jsx");
    for (const label of [
        "Contract Status",
        "Daily Loss Remaining",
        "Maximum Loss Remaining",
        "Personal MM Status",
        "Challenge Scenario",
        "Contract Loss Simulation",
        "Profit Target Scenario",
        "Personal MM Scenario",
        "Challenge Performance",
        "Contract Compliance",
        "Loss Distribution",
        "Progress Analysis",
        "Personal MM Effectiveness",
        "NOT CONNECTED",
        "NOT IMPLEMENTED",
    ]) {
        assert.match(source, new RegExp(label));
    }
    assert.doesNotMatch(source, /MoneyManagementMonitoringWorkspace|MoneyManagementSimulationWorkspace|MoneyManagementAnalysisWorkspace/);
});
