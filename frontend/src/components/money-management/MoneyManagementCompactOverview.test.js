import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) => readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("NORMAL Overview exposes configuration and effect zones without redundant status summary", async () => {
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
    assert.match(styles, /grid-template-columns: repeat\(2, minmax\(0, 1fr\)\)/);
    assert.match(styles, /@media \(max-width: 480px\)/);
    assert.match(styles, /@media \(prefers-reduced-motion: reduce\)/);
    assert.doesNotMatch(styles, /#[0-9a-f]{3,8}/iu);
});

test("visual explanation is controllable, finite, reduced-motion aware, and read-only", async () => {
    const [animation, comparison, visual] = await Promise.all([
        readSource("MoneyManagementStepAnimation.jsx"),
        readSource("MoneyManagementBeforeAfterAnimation.jsx"),
        readSource("MoneyManagementNormalVisualOverview.jsx"),
    ]);
    for (const control of ["PLAY（再生）", "PAUSE（停止）", "REPLAY（最初から）"]) assert.match(animation, new RegExp(control));
    for (const control of ["PLAY（再生）", "PAUSE（停止）", "REPLAY（最初から）"]) assert.match(comparison, new RegExp(control));
    assert.match(animation, /prefers-reduced-motion: reduce/);
    assert.match(animation, /current >= steps\.length - 1/);
    assert.match(animation, /aria-live="polite"/);
    assert.match(animation, /role="group"/);
    assert.doesNotMatch(animation, /setInterval|loop/i);
    assert.match(comparison, /NO CHANGE（変化なし）/);
    assert.match(comparison, /prefers-reduced-motion: reduce/);
    assert.doesNotMatch(`${animation}${comparison}${visual}`, /fetch\(|placeOrder|createOrder|botStart|setLeverage/);
});

test("visual values preserve provenance and unavailable sizing inputs", async () => {
    const visual = await readSource("MoneyManagementNormalVisualOverview.jsx");
    for (const provenance of ["SAVED", "EFFECTIVE", "CURRENT", "HISTORICAL", "PROJECTION", "EXPLANATION", "NOT EXPOSED", "UNKNOWN"]) assert.match(visual, new RegExp(provenance));
    assert.match(visual, /未算出/);
    assert.match(visual, /survivalTone/);
    assert.doesNotMatch(visual, /\$10,000|0\.50 Lot|\+35%|68%|49%/);
});

test("PROP Overview is dedicated, read-only, and never receives NORMAL visual content", async () => {
    const [overview, prop] = await Promise.all([
        readSource("MoneyManagementOverviewWorkspace.jsx"),
        readSource("MoneyManagementPropOverview.jsx"),
    ]);
    assert.match(overview, /!isProp && <MoneyManagementNormalVisualOverview/);
    assert.match(overview, /isProp && <MoneyManagementPropOverview/);
    for (const label of ["PROP CHALLENGE STATUS", "CHALLENGE PROGRESS", "PROP RISK LIMITS", "CONTRACT RULES", "CHALLENGE PROJECTION", "PROP CONNECTION &amp; AUTHORITY"]) assert.match(prop, new RegExp(label));
    for (const status of ["NOT SELECTED", "NOT CONFIGURED", "NOT_CONNECTED", "INSUFFICIENT DATA", "NOT VERIFIED"]) assert.match(prop, new RegExp(status));
    assert.doesNotMatch(prop, /MoneyManagementNormalVisualOverview|MoneyManagementRiskVisualization|placeOrder|createOrder|saveConfiguration|fetch\(/);
});
