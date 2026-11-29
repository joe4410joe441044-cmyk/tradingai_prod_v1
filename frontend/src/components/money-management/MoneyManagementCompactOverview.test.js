import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) => readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("NORMAL Overview preserves the independent two-column and full-width visual hierarchy", async () => {
    const [workspace, visual, risk, styles] = await Promise.all([
        readSource("MoneyManagementOverviewWorkspace.jsx"),
        readSource("MoneyManagementNormalVisualOverview.jsx"),
        readSource("MoneyManagementCompactRiskVisualization.jsx"),
        readFile(new URL("../../styles/money-management-visual-overview.css", import.meta.url), "utf8"),
    ]);
    assert.match(workspace, /MoneyManagementNormalVisualOverview/);
    for (const label of ["MM CONFIGURATION", "MM EFFECT &amp; RISK", "POSITION SIZING FLOW", "BEFORE / AFTER RISK", "ACCOUNT SURVIVAL MM", "TECHNICAL PROVENANCE &amp; AUDIT"]) assert.match(visual, new RegExp(label));
    assert.doesNotMatch(`${workspace}${visual}`, /MM STATUS SUMMARY/);
    assert.match(risk, /model\.main\.map/);
    assert.match(risk, /data-available=\{percent !== null\}/);
    assert.match(risk, /UNKNOWNは0%として描画しません/);
    assert.match(styles, /align-items: start/);
    assert.match(styles, /mm-effect-visualization \{ grid-column: 1 \/ -1/);
    assert.match(styles, /@media \(max-width: 480px\)/);
    assert.match(styles, /@media \(prefers-reduced-motion: reduce\)/);
    assert.doesNotMatch(styles, /#[0-9a-f]{3,8}/iu);
});

test("four setting cards and six risk gauges have identity accents separate from safety state", async () => {
    const [visual, setting, phaseStyles] = await Promise.all([
        readSource("MoneyManagementNormalVisualOverview.jsx"),
        readSource("MoneyManagementSettingCard.jsx"),
        readFile(new URL("../../styles/money-management-visual-phase3.css", import.meta.url), "utf8"),
    ]);
    assert.match(visual, /configCards\.map/);
    for (const id of ["risk", "daily", "drawdown", "survival"]) assert.match(visual, new RegExp(`id: "${id}"`));
    assert.match(setting, /data-setting-id=\{id\}/);
    for (const id of ["leverage", "maximum-drawdown", "risk-per-trade", "exposure", "daily-loss", "account-survival"]) assert.match(phaseStyles, new RegExp(`data-gauge-id="${id}"`));
    assert.match(phaseStyles, /Item identity is separate from Backend safety state/);
    assert.doesNotMatch(phaseStyles, /#[0-9a-f]{3,8}/iu);
});

test("visual explanations are controllable, finite, reduced-motion aware, and read-only", async () => {
    const [animation, comparison, visual] = await Promise.all([
        readSource("MoneyManagementStepAnimation.jsx"),
        readSource("MoneyManagementBeforeAfterAnimation.jsx"),
        readSource("MoneyManagementNormalVisualOverview.jsx"),
    ]);
    for (const control of ["PLAY（再生）", "PAUSE（停止）", "REPLAY（最初から）"]) assert.match(animation, new RegExp(control));
    for (const control of ["PLAY（再生）", "PAUSE（停止）", "REPLAY（最初から）"]) assert.match(comparison, new RegExp(control));
    assert.match(animation, /prefers-reduced-motion: reduce/);
    assert.match(animation, /current >= steps\.length - 1/);
    assert.match(comparison, /NO CHANGE（変化なし）/);
    assert.match(comparison, /prefers-reduced-motion: reduce/);
    assert.doesNotMatch(`${animation}${comparison}${visual}`, /fetch\(|placeOrder|createOrder|botStart|setLeverage/);
});

test("EXAMPLE mode is explicit, isolated, resets animation children, and never invents quantity", async () => {
    const [visual, comparison] = await Promise.all([
        readSource("MoneyManagementNormalVisualOverview.jsx"),
        readSource("MoneyManagementBeforeAfterAnimation.jsx"),
    ]);
    assert.match(visual, /const EXAMPLE_POSITION_FLOW/);
    assert.match(visual, /EXAMPLE（説明用）/);
    assert.match(visual, /実口座・保存設定・Runtime・注文へ反映しない説明専用データ/);
    assert.match(visual, /key=\{`position-\$\{visualMode\}`\}/);
    assert.match(visual, /key=\{`comparison-\$\{visualMode\}`\}/);
    assert.match(visual, /key=\{`survival-\$\{visualMode\}`\}/);
    assert.match(visual, /Position Quantity[\s\S]*value: "未算出"[\s\S]*SPEC REQUIRED/);
    assert.match(comparison, /const EXAMPLE_ROW/);
    assert.doesNotMatch(`${visual}${comparison}`, /0\.50 Lot|placeOrder|createOrder|saveConfiguration\(/);
});

test("technical audit is collapsed by default and retains all authority fields", async () => {
    const visual = await readSource("MoneyManagementNormalVisualOverview.jsx");
    assert.match(visual, /const \[open, setOpen\] = useState\(false\)/);
    assert.match(visual, /aria-expanded=\{open\}/);
    assert.match(visual, /onToggle=/);
    for (const field of ["Backend Authority", "Data Freshness", "Active Blockers", "Warning Reasons", "Configuration Provenance", "Runtime Source"]) assert.match(visual, new RegExp(field));
});

test("visual values preserve provenance and unavailable sizing inputs", async () => {
    const visual = await readSource("MoneyManagementNormalVisualOverview.jsx");
    for (const provenance of ["SAVED", "EFFECTIVE", "CURRENT", "HISTORICAL", "PROJECTION", "EXAMPLE", "NOT EXPOSED", "UNKNOWN"]) assert.match(visual, new RegExp(provenance));
    assert.match(visual, /未算出/);
    assert.doesNotMatch(visual, /0\.50 Lot|\+35%|68%|49%/);
});

test("PROP Overview is dedicated, read-only, and never receives NORMAL visual content", async () => {
    const [overview, prop] = await Promise.all([readSource("MoneyManagementOverviewWorkspace.jsx"), readSource("MoneyManagementPropOverview.jsx")]);
    assert.match(overview, /!isProp && <MoneyManagementNormalVisualOverview/);
    assert.match(overview, /isProp && <MoneyManagementPropOverview/);
    for (const label of ["PROP CONFIGURATION", "PROP PROGRESS &amp; RISK", "PROP EFFECT VISUALIZATION", "VIEW CONTRACT DETAILS", "CHALLENGE PROJECTION", "PROP CONNECTION &amp; AUTHORITY"]) assert.match(prop, new RegExp(label));
    assert.doesNotMatch(prop, /MoneyManagementNormalVisualOverview|MoneyManagementCompactRiskVisualization|placeOrder|createOrder|saveConfiguration|fetch\(/);
});

test("Phase 4 visualization starts compact and mounts exactly one selected animation", async () => {
    const visual = await readSource("MoneyManagementNormalVisualOverview.jsx");
    assert.match(visual, /const \[activeVisualization, setActiveVisualization\] = useState\(null\)/);
    assert.match(visual, /setActiveVisualization\(\(active\) => active === id \? null : id\)/);
    for (const id of ["position", "comparison", "survival"]) {
        assert.match(visual, new RegExp(`activeVisualization === "${id}"`));
    }
    assert.match(visual, /aria-expanded=\{activeVisualization === choice\.id\}/);
    assert.match(visual, /setActiveVisualization\(null\)/);
    assert.match(visual, /RULE INTERACTION FLOW/);
});

test("Phase 4 profile details are collapsed without losing authority semantics", async () => {
    const profile = await readSource("MoneyManagementProfileSelector.jsx");
    assert.match(profile, /const \[detailsOpen, setDetailsOpen\] = useState\(false\)/);
    assert.match(profile, /PROFILE &amp; RUNTIME DETAILS/);
    assert.match(profile, /aria-expanded=\{detailsOpen\}/);
    for (const field of ["VIEWING PROFILE", "EFFECTIVE RUNTIME PROFILE", "MODE", "DATA FRESHNESS"]) {
        assert.match(profile, new RegExp(field));
    }
    assert.match(profile, /VIEWING_PROFILE \/ EDITING_PROFILE \/ SAVED_PROFILE/);
});

test("Phase 4 internal tabs use five restrained responsive gradients", async () => {
    const [page, styles] = await Promise.all([
        readFile(new URL("../../pages/MoneyManagementPage.jsx", import.meta.url), "utf8"),
        readFile(new URL("../../styles/money-management-visual-phase4.css", import.meta.url), "utf8"),
    ]);
    assert.match(page, /data-tab=\{entry\.id\.toLowerCase\(\)\}/);
    for (const id of ["configuration", "monitoring", "simulation", "analysis"]) {
        assert.match(styles, new RegExp(`data-tab="${id}"`));
    }
    assert.match(styles, /repeat\(5,minmax\(150px,1fr\)\)/);
    assert.match(styles, /font-size:clamp\(16px,1\.05vw,20px\)/);
    assert.match(styles, /overflow-x:auto/);
    assert.doesNotMatch(styles, /#[0-9a-f]{3,8}/iu);
});

test("PROP unified overview preserves fail-closed cards and authority", async () => {
    const [prop, styles] = await Promise.all([
        readSource("MoneyManagementPropOverview.jsx"),
        readFile(new URL("../../styles/money-management-prop-visual.css", import.meta.url), "utf8"),
    ]);
    assert.equal((prop.match(/<PropConfigurationCard /g) ?? []).length, 4);
    assert.equal((prop.match(/<PropRiskCard /g) ?? []).length, 6);
    for (const value of ["NOT SELECTED", "NOT CONFIGURED", "NOT CONNECTED", "INSUFFICIENT DATA", "UNKNOWN"]) assert.match(prop, new RegExp(value));
    assert.match(prop, /NO 0% \/ SAFE COERCION/);
    assert.match(prop, /NORMAL MM values are not reused as PROP contract facts/);
    assert.doesNotMatch(prop, /current\.fields|riskPerTrade|saveConfiguration|fetch\(|placeOrder|createOrder/);
    assert.match(styles, /repeat\(4,minmax\(0,1fr\)\)/);
    assert.match(styles, /repeat\(3,minmax\(0,1fr\)\)/);
    assert.doesNotMatch(styles, /#[0-9a-f]{3,8}/iu);
});

test("PROP visualization is compact, single-select, resettable, and example-isolated", async () => {
    const prop = await readSource("MoneyManagementPropOverview.jsx");
    assert.match(prop, /const \[activeVisualization, setActiveVisualization\] = useState\(null\)/);
    assert.match(prop, /active === id \? null : id/);
    assert.match(prop, /setActiveVisualization\(null\)/);
    assert.match(prop, /aria-expanded=\{activeVisualization === choice\.id\}/);
    assert.match(prop, /key=\{`\$\{activeVisualization\}-\$\{visualMode\}`\}/);
    assert.match(prop, /EXAMPLE · DEMO/);
    assert.match(prop, /Runtime・Saved・Contract・Execution Authorityへ書き込みません/);
    for (const label of ["CHALLENGE PROGRESS", "LOSS LIMIT FLOW", "CHALLENGE PROJECTION"]) assert.match(prop, new RegExp(label));
});

test("PROP final polish removes duplicate banner and collapses secondary risk text", async () => {
    const [prop, styles] = await Promise.all([
        readSource("MoneyManagementPropOverview.jsx"),
        readFile(new URL("../../styles/money-management-prop-visual.css", import.meta.url), "utf8"),
    ]);
    assert.doesNotMatch(prop, /className="mm-overview-blocker"/);
    assert.match(prop, /mm-visual-zone__badge">NOT CONNECTED/);
    assert.match(prop, /data-prop-config=\{id\}/);
    assert.match(prop, /表示選択のみです。契約・MM・Execution Authorityは変更されません。/);
    assert.match(prop, /<details>[\s\S]*<p>\{note\}<\/p>[\s\S]*Data Availability[\s\S]*Contract Information[\s\S]*Authority Source/);
    assert.doesNotMatch(prop, /mm-prop-risk-card__value"><strong[^\n]+<small>\{note\}/);
    assert.match(styles, /min-height:112px/);
    assert.match(styles, /mm-prop-risk-card__details/);
});
