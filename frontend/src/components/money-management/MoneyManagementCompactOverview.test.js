import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) => readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("NORMAL Overview exposes compact summary, configuration, six risks, effect, and audit levels", async () => {
    const [overview, risk, effect, styles] = await Promise.all([
        readSource("MoneyManagementOverviewWorkspace.jsx"),
        readSource("MoneyManagementRiskVisualization.jsx"),
        readSource("MoneyManagementOverviewEffectSummary.jsx"),
        readFile(new URL("../../styles/money-management-overview.css", import.meta.url), "utf8"),
    ]);
    for (const label of ["MM STATUS SUMMARY", "CURRENT MM CONFIGURATION", "MM RISK DASHBOARD", "MM CONFIGURATION EFFECT", "MM AUTHORITY &amp; RUNTIME DETAILS"]) {
        assert.match(`${overview}${risk}${effect}${await readSource("MoneyManagementCurrentConfiguration.jsx")}`, new RegExp(label));
    }
    assert.match(overview, /Runtime Mode/);
    assert.match(overview, /Data Freshness/);
    assert.match(risk, /model\.main\.map/);
    assert.match(effect, /Saved Configuration/);
    assert.match(effect, /INSUFFICIENT DATA/);
    assert.match(styles, /repeat\(3, minmax\(0, 1fr\)\)/);
    assert.match(styles, /repeat\(2, minmax\(0, 1fr\)\)/);
    assert.match(styles, /grid-template-columns: minmax\(0, 1fr\)/);
});

test("PROP Overview is dedicated, read-only, and never receives NORMAL gauges", async () => {
    const [overview, prop] = await Promise.all([
        readSource("MoneyManagementOverviewWorkspace.jsx"),
        readSource("MoneyManagementPropOverview.jsx"),
    ]);
    assert.match(overview, /isProp && <MoneyManagementPropOverview/);
    for (const label of ["PROP CHALLENGE STATUS", "CHALLENGE PROGRESS", "PROP RISK LIMITS", "CONTRACT RULES", "CHALLENGE PROJECTION", "PROP CONNECTION &amp; AUTHORITY"]) assert.match(prop, new RegExp(label));
    for (const status of ["NOT SELECTED", "NOT CONFIGURED", "NOT_CONNECTED", "INSUFFICIENT DATA", "NOT VERIFIED"]) assert.match(prop, new RegExp(status));
    assert.doesNotMatch(prop, /MoneyManagementRiskVisualization|placeOrder|createOrder|saveConfiguration|fetch\(/);
});

test("Overview disclosure uses native keyboard-accessible details and preserves UNKNOWN", async () => {
    const [risk, prop, effect] = await Promise.all([
        readSource("MoneyManagementRiskPrimitives.jsx"),
        readSource("MoneyManagementPropOverview.jsx"),
        readSource("MoneyManagementOverviewEffectSummary.jsx"),
    ]);
    assert.match(risk, /<details className="mm-gauge__details">/);
    assert.match(prop, /<details className="mm-overview-disclosure"/);
    assert.match(`${risk}${prop}${effect}`, /UNKNOWN/);
    assert.doesNotMatch(`${risk}${prop}${effect}`, /onClick=.*(save|order|runtime)/i);
});
