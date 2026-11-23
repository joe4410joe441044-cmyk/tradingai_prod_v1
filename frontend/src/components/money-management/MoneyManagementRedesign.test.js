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

test("configuration dual-profile refinement keeps seven independent NORMAL cards", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    assert.equal([...source.matchAll(/cardId="[^"]+"/g)].length, 7);
    assert.match(source, /data-config-card=\{cardId\}/);
    assert.match(source, /<details className="mm-config-accordion"/);
    assert.doesNotMatch(source, /exclusive|activeAccordion|setActiveAccordion/);
    for (const action of ["RESET", "DISCARD CHANGES", "PREVIEW CHANGES", "VALIDATE", "SAVE CONFIGURATION"]) {
        assert.match(source, new RegExp(action));
    }
});

test("PROP challenge is an independent five-section read-only contract screen", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    assert.equal([...source.matchAll(/<PropSection\s/g)].length, 5);
    for (const section of [
        "PROP PROFILE SELECTION",
        "PROP CONTRACT AUTHORITY",
        "CONTRACT RULES",
        "INTERNAL ACCOUNT SURVIVAL MM",
        "CONTRACT COMPLIANCE & DETAILS",
    ]) {
        assert.match(source, new RegExp(section.replace("&", "&")));
    }
    assert.match(source, /model\.ruleRows\.slice\(0, 4\)/);
    assert.match(source, /model\.ruleRows\.slice\(4\)/);
    assert.match(source, /VIEW ALL CONTRACT RULES/);
    assert.match(source, /model\.providerMatrix/);
    assert.match(source, /model\.challengeMatrix/);
    assert.match(source, /survival\.propCompliance\.rows/);
    assert.doesNotMatch(source, /saveConfiguration|onSave|placeOrder|createOrder|submitOrder/);
});

test("configuration refinement CSS defines desktop, tablet, and mobile layouts", async () => {
    const css = await readFile(new URL("../../styles/money-management.css", import.meta.url), "utf8");
    assert.match(css, /Configuration dual-profile refinement V2/);
    assert.match(css, /\.mm-tab-panel \.mm-config-workspace \{[\s\S]*?repeat\(3,/);
    assert.match(css, /\.mm-prop-authority-grid \{[\s\S]*?repeat\(4,/);
    assert.match(css, /\.mm-prop-compliance-grid \{[\s\S]*?repeat\(3,/);
    assert.match(css, /@media \(max-width: 760px\)/);
});
