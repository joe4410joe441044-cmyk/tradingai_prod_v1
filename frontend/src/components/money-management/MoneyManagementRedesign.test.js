import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("NORMAL configuration workspace exposes all seven MM cards", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    for (const title of [
        "BASIC MM",
        "SMALL ACCOUNT MM",
        "POSITION SIZING",
        "KELLY CRITERION",
        "BALSARA RISK OF RUIN",
        "ACCOUNT SURVIVAL MM",
        "ADVANCED MM",
    ]) {
        assert.match(source, new RegExp(title));
    }
    assert.match(source, /CONFIGURED ≠ EFFECTIVE/);
    assert.match(source, /NOT AVAILABLE/);
});

test("SMALL ACCOUNT card marks requirement fields as safety fixed", async () => {
    const source = await readSource("MoneyManagementConfigurationCard.jsx");
    assert.match(source, /field\.key\.startsWith\("smallAccountRequire"\)/);
    assert.match(source, /SAFETY FIXED/);
    assert.match(source, /disabled=\{disabled \|\| safetyFixed\}/);
    assert.match(source, /CONFIGURED ON does not imply EFFECTIVE ON/);
});

test("PROP workspace is read-only, not connected, and never renders MM save controls", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    for (const expected of [
        "createPropChallengeViewModel",
        "model.providers",
        "model.challenges",
        "model.phases",
        "NOT CONNECTED",
        "CONTRACT RULES",
        "CONTRACT COMPLIANCE",
        "PROVIDER / CHALLENGE SUPPORT",
        "INTERNAL ACCOUNT SURVIVAL MM",
        "PREVIEW ONLY",
    ]) {
        assert.match(source, new RegExp(expected.replace(/[/]/g, "\\/")));
    }
    assert.doesNotMatch(source, /Save Configuration|updateMoneyManagementConfiguration|onSave/);
    assert.doesNotMatch(source, /placeOrder|createOrder|submitOrder/);
});

test("simulation workspace moves position sizing and compares existing scenarios", async () => {
    const [workspace, comparison] = await Promise.all([
        readSource("MoneyManagementSimulationWorkspace.jsx"),
        readSource("MoneyManagementScenarioComparison.jsx"),
    ]);
    assert.match(workspace, /MoneyManagementPositionSizingCard/);
    assert.match(workspace, /MoneyManagementScenarioComparison/);
    assert.match(workspace, /NO RUNTIME \/ CONFIG \/ ORDER SIDE EFFECTS/);
    assert.match(comparison, /simulateMoneyManagement/);
    for (const scenario of [
        "EXPECTED_SEQUENCE",
        "WORST_LOSS_STREAK",
        "ALL_WINS",
        "ALL_LOSSES",
        "ALTERNATING",
    ]) {
        assert.match(comparison, new RegExp(scenario));
    }
    assert.doesNotMatch(comparison, /survivalProbability|targetProbability|winProbability|PROBABILITY_PERCENT/iu);
});

test("monitoring workspace keeps four graphs and separates decision authority", async () => {
    const source = await readSource("MoneyManagementMonitoringWorkspace.jsx");
    assert.match(source, /MoneyManagementCapitalDrawdownSection/);
    assert.match(source, /MoneyManagementTopSummarySection/);
    assert.match(source, /RUNTIME DECISION AUTHORITY/);
    for (const expected of [
        "Risk State",
        "Entry Permission",
        "Root Blocker",
        "Decision Authority",
        "Decision Evaluated At",
        "Freshness",
        "Recovery State",
        "Account Survival Buffer",
    ]) {
        assert.match(source, new RegExp(expected));
    }
});

test("analysis workspace keeps statistics, projection, history, and P/L analysis", async () => {
    const source = await readSource("MoneyManagementAnalysisWorkspace.jsx");
    assert.match(source, /StatisticsCard/);
    assert.match(source, /ProjectionCard/);
    assert.match(source, /MoneyManagementRuntimeHistoryCard/);
    assert.match(source, /MoneyManagementAnalyticsSection/);
    assert.match(source, /Profit \/ Loss Analysis/);
});


test("design reconciliation exposes compact explanations, interactions, preview controls, and sliders", async () => {
    const [current, card, workspace, risk] = await Promise.all([
        readSource("MoneyManagementCurrentConfiguration.jsx"),
        readSource("MoneyManagementConfigurationCard.jsx"),
        readSource("MoneyManagementConfigurationWorkspace.jsx"),
        readSource("MoneyManagementRiskVisualization.jsx"),
    ]);
    for (const label of ["EFFECTIVE MM VALUES", "MM EFFECT EXPLANATION", "RULE INTERACTION", "PREVIEW CHANGES", "CONFIGURATION PROVENANCE", "RUNTIME DETAILS"]) assert.match(current, new RegExp(label));
    for (const action of ["PREVIEW CHANGES", "RESET", "DISCARD CHANGES", "SAVE CONFIGURATION"]) assert.match(current, new RegExp(action));
    assert.match(card, /type="range"/);
    assert.match(card, /sliderValue/);
    assert.match(workspace, /UNSAVED/);
    assert.match(workspace, /details className="mm-survival-group"/);
    assert.match(risk, /ALL RISK GAUGES/);
});
