import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("NORMAL configuration workspace exposes all eight organized MM cards", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    for (const title of [
        "RISK CONTROL",
        "SMALL ACCOUNT MM",
        "POSITION SIZING",
        "KELLY CRITERION",
        "BALSARA RISK OF RUIN",
        "ACCOUNT SURVIVAL MM",
        "EMERGENCY / FAIL-CLOSED",
        "ADVANCED MM",
    ]) {
        assert.match(source, new RegExp(title));
    }
    for (const group of ["RISK CONTROL", "CAPITAL &amp; SIZING", "ADVANCED MM / FUTURE"]) {
        assert.match(source, new RegExp(group));
    }
    assert.match(source, /RUNTIME EFFECTIVE（実行時適用）[\s\S]*?UNKNOWN/);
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

test("PROP workspace is an interactive local-preview configuration with no execution controls", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    for (const expected of [
        "createPropChallengeViewModel",
        "PROP_PROFILE_OPTIONS",
        "PROP_SURVIVAL_GROUPS",
        "PROP_CONTRACT_FIELDS",
        "loadPropConfiguration",
        "savePropConfiguration",
        "savePropDraft",
        "createPropRiskImpactPreview",
        "MoneyManagementPropSurvivalEditor",
        "ACCOUNT SURVIVAL MM",
        "LOCAL PREVIEW · NOT RUNTIME APPLIED",
        "USER_ENTERED_UNVERIFIED",
        "LOCAL SAVED",
        "NOT RUNTIME APPLIED",
        "SAVE LOCAL PREVIEW",
    ]) {
        assert.match(source, new RegExp(expected.replace(/[/]/g, "\\/")));
    }
    assert.doesNotMatch(source, /updateMoneyManagementConfiguration|moneyManagement\.saveConfiguration/);
    assert.doesNotMatch(source, /placeOrder|createOrder|submitOrder|fetch\(/);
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

test("configuration dual-profile refinement keeps eight independent NORMAL cards", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    assert.equal([...source.matchAll(/cardId="[^"]+"/g)].length, 8);
    for (const group of ["RISK CONTROL", "CAPITAL &amp; SIZING", "ACCOUNT SURVIVAL MM", "EMERGENCY / FAIL-CLOSED", "ADVANCED MM"]) assert.match(source, new RegExp(group));
    assert.match(source, /data-config-card=\{cardId\}/);
    assert.match(source, /<details className="mm-config-accordion"/);
    assert.doesNotMatch(source, /exclusive|activeAccordion|setActiveAccordion/);
    for (const action of ["RESET", "DISCARD CHANGES", "PREVIEW CHANGES", "VALIDATE", "SAVE CONFIGURATION"]) {
        assert.match(source, new RegExp(action));
    }
});

test("PROP challenge splits settings and verification into two zones", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    assert.equal([...source.matchAll(/<PropSection\s/g)].length, 6);
    for (const section of [
        "INTERNAL PROP PAPER PROFILE",
        "PROP PROFILE SELECTION",
        "ACCOUNT SURVIVAL MM",
        "PROP CONTRACT RULES",
        "RISK IMPACT PREVIEW",
        "PROP CONTRACT AUTHORITY",
        "CONTRACT COMPLIANCE & DETAILS",
        "MM STATUS SUMMARY",
    ]) {
        assert.match(source, new RegExp(section.replace("&", "&")));
    }
    for (const number of ["00", "01", "02", "03", "05", "06"]) {
        assert.match(source, new RegExp(`number="${number}"`));
    }
    assert.match(source, /PROP CHALLENGE SETTINGS/);
    assert.match(source, /設定・変更エリア/);
    assert.match(source, /PROP MM MONITORING & VERIFICATION/);
    assert.match(source, /設定結果・リスク確認エリア/);
    assert.match(source, /data-prop-zone=\{zone\}/);
    assert.match(source, /data-prop-section-zone=\{zone\}/);
    assert.match(source, /zone="SETTINGS"/);
    assert.match(source, /zone="VERIFICATION"/);
    assert.match(source, /mm-prop-profile-summary/);
    assert.match(source, /PERSISTENCE（保存先）/);
    assert.match(source, /state="NOT_CONNECTED"/);
    assert.match(source, /<PropProfileConfiguration/);
    assert.match(source, /key=\{`\$\{provider\}::\$\{challenge\}::\$\{phase\}`\}/);
    assert.match(source, /model\.providerMatrix/);
    assert.match(source, /model\.challengeMatrix/);
    assert.match(source, /survival\.propCompliance\.rows/);
    assert.match(source, /MoneyManagementPropCompactRiskChange/);
    assert.match(source, /MoneyManagementPropRiskPreview/);
    for (const summary of [
        "SELECTED PROFILE",
        "CONFIGURATION",
        "PERSISTENCE",
        "RUNTIME CONNECTION",
        "EFFECTIVE MM",
        "WARNINGS",
        "BLOCKERS",
        "CONFIGURED ≠ EFFECTIVE",
        "NOT CONNECTED ≠ DISABLED",
        "UNKNOWN ≠ SAFE",
    ]) {
        assert.match(source, new RegExp(summary));
    }
    assert.doesNotMatch(source, /placeOrder|createOrder|submitOrder/);
});

test("PROP compact risk indicator reuses the shared preview values", async () => {
    const source = await readSource("MoneyManagementPropSurvivalEditor.jsx");
    assert.match(source, /MoneyManagementPropCompactRiskChange/);
    assert.match(source, /BEFORE RISK \/ TRADE/);
    assert.match(source, /AFTER RISK \/ TRADE/);
    assert.match(source, /DIFFERENCE/);
    assert.match(source, /PREVIEW ONLY/);
    assert.match(source, /preview\.beforeRisk/);
    assert.match(source, /preview\.afterRisk/);
    assert.match(source, /preview\.riskDifference/);
    assert.match(source, /MoneyManagementPropRiskPreview/);
});

test("PROP survival editor renders numeric inputs, sliders, before/after, and collapsible explanations", async () => {
    const [editor, field] = await Promise.all([
        readSource("MoneyManagementPropSurvivalEditor.jsx"),
        readSource("MoneyManagementPropConfigurationField.jsx"),
    ]);
    for (const expected of [
        "BEFORE / AFTER RISK DETAILS",
        "BEFORE / Risk Per Trade",
        "AFTER / Risk Per Trade",
        "Budget Utilization",
        "Internal Protection Buffer",
        "DYNAMIC RISK SCALING",
        "PROFIT PRESERVATION",
        "RECOVERY CONTROL",
        "NOT CALCULABLE",
        "UNKNOWN",
    ]) {
        assert.match(editor, new RegExp(expected.replace(/[/]/g, "\\/")));
    }
    assert.match(editor, /PROP_SURVIVAL_GROUPS|groups\.map/);
    assert.match(field, /type="range"/);
    assert.match(field, /<details className="mm-prop-field__explain"/);
    for (const label of ["値を上げた場合", "値を下げた場合", "計算方法", "PROP契約との関係", "Runtime適用状態"]) {
        assert.match(field, new RegExp(label));
    }
    assert.doesNotMatch(field, /placeOrder|createOrder|submitOrder/);
});

test("PROP settings open by default, with accessible toggles for both zones", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    assert.equal([...source.matchAll(/<ZoneShell\b/g)].length, 2);
    assert.match(source, /defaultExpanded = false/);
    assert.match(source, /<ZoneShell[\s\S]*?defaultExpanded\s+number="①"/);
    assert.match(source, /useState\(defaultExpanded\)/);
    assert.match(source, /aria-controls=\{bodyId\}/);
    assert.match(source, /aria-expanded=\{expanded\}/);
    assert.match(source, /data-expanded=\{expanded \? "true" : "false"\}/);
    assert.match(source, /mm-prop-zone__toggle/);
    assert.match(source, /mm-prop-zone__indicator/);
    assert.match(source, /hidden=\{!expanded\}/);
    assert.match(source, /data-prop-zone-summary=\{zone\}/);
    assert.match(source, /COLLAPSE（閉じる）/);
    assert.match(source, /EXPAND（開く）/);
});

test("PROP summaries consolidate profile, preview, runtime and effective state", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    assert.match(source, /SELECTED PROFILE[\s\S]*?provider\} \/ \{challenge\} \/ \{phase\}/);
    assert.match(source, /PERSISTENCE[\s\S]*?BROWSER LOCAL/);
    assert.match(source, /RUNTIME[\s\S]*?NOT CONNECTED/);
    assert.match(source, /EFFECTIVE MM[\s\S]*?UNKNOWN/);
    assert.match(source, /WARNINGS[\s\S]*?fieldErrorCount/);
    assert.match(source, /BLOCKERS[\s\S]*?blockers/);
    assert.match(source, /UNSAVED CHANGES/);
    assert.match(source, /CONFIGURED ≠ EFFECTIVE/);
    assert.match(source, /NOT CONNECTED ≠ DISABLED/);
    assert.match(source, /UNKNOWN ≠ SAFE/);
    assert.doesNotMatch(source, /<PropProfileSelection[\s\S]*?RUNTIME（実行時接続）[\s\S]*?<\/PropProfileSelection>/);
});

test("PROP collapse CSS hides closed bodies and keeps responsive summaries", async () => {
    const css = await readFile(new URL("../../styles/money-management.css", import.meta.url), "utf8");
    assert.match(css, /\.mm-prop-zone__body\[hidden\] \{\s*display: none;/);
    assert.match(css, /\.mm-prop-zone__toggle:focus-visible/);
    assert.match(css, /\.mm-prop-zone__indicator/);
    assert.match(css, /\.mm-prop-zone__summary-grid/);
    assert.match(css, /\.mm-prop-zone\.is-collapsed/);
    assert.match(css, /mm-prop-zone__summary-grid \{ grid-template-columns:repeat\(2/);
});

test("configuration refinement CSS defines desktop, tablet, and mobile layouts", async () => {
    const css = await readFile(new URL("../../styles/money-management.css", import.meta.url), "utf8");
    assert.match(css, /Configuration dual-profile refinement V2/);
    assert.match(css, /\.mm-tab-panel \.mm-config-workspace \{[\s\S]*?repeat\(3,/);
    assert.match(css, /\.mm-prop-authority-grid \{[\s\S]*?repeat\(4,/);
    assert.match(css, /\.mm-prop-compliance-grid \{[\s\S]*?repeat\(3,/);
    assert.match(css, /@media \(max-width: 760px\)/);
});
