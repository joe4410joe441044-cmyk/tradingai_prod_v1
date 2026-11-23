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
    for (const label of ["PROP CHALLENGE STATUS", "CHALLENGE PROGRESS", "PROP RISK LIMITS", "CONTRACT RULES", "CHALLENGE PROJECTION", "PROP CONNECTION &amp; AUTHORITY"]) assert.match(prop, new RegExp(label));
    assert.doesNotMatch(prop, /MoneyManagementNormalVisualOverview|MoneyManagementCompactRiskVisualization|placeOrder|createOrder|saveConfiguration|fetch\(/);
});
