import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("PHASE 3 NORMAL configuration groups existing cards without a new save contract", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    assert.match(source, /data-config-group=\{groupId\}/);
    for (const groupId of ["survival", "guards", "capital", "emergency"]) {
        assert.match(source, new RegExp(`groupId="${groupId}"`));
    }
    assert.match(source, /<details className="mm-config-group"/);
    for (const label of [
        "ACCOUNT SURVIVAL MM",
        "RISK CONTROL",
        "CAPITAL / SIZING",
        "EMERGENCY / FAIL-CLOSED",
        "Entry Guard",
        "Close Guard",
        "Reversal Guard",
        "Pending Guard",
        "Position Guard",
        "Operator Override",
        "MM Available Capital",
        "Risk Budget",
        "Sizing Capital Input",
        "Paper Capital",
    ]) {
        assert.match(source, new RegExp(label));
    }
    assert.equal([...source.matchAll(/cardId="[^"]+"/g)].length, 8);
    assert.match(source, /moneyManagement\.saveConfiguration\(\)/);
    assert.match(source, /configuration\?\.enabled === true \? "ON"/);
    assert.match(source, /NOT AVAILABLE/);
    assert.match(source, /SAVED ≠ RUNTIME/);
    assert.doesNotMatch(source, /exclusive|activeAccordion|setActiveAccordion/);
});

test("PHASE 3 PROP configuration keeps contract rules separate from personal MM", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    assert.match(source, /data-prop-config-groups="phase3"/);
    assert.match(source, /Contract Rules と Personal MM は別データです/);
    assert.match(source, /data-prop-config-group="emergency"/);
    assert.match(source, /EMERGENCY \/ SAFETY/);
    assert.match(source, /NOT CONNECTED/);
    assert.equal([...source.matchAll(/<PropSection\s/g)].length, 7);
    assert.doesNotMatch(source, /MoneyManagementConfigurationWorkspace/);
    assert.doesNotMatch(source, /updateMoneyManagementConfiguration|moneyManagement\.saveConfiguration/);
    assert.doesNotMatch(source, /placeOrder|createOrder|submitOrder|fetch\(/);
});
