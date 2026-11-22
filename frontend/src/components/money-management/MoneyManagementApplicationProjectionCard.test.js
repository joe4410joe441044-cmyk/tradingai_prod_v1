import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) => readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("shared application projection card exposes status, comparison, projection, consequences, and unified actions", async () => {
    const source = await readSource("MoneyManagementApplicationProjectionCard.jsx");
    for (const expected of [
        "MM configuration application and effect projection",
        "APPLIED SETTINGS",
        "EDITING PREVIEW",
        "PROJECTED EFFECTS",
        "DETAILED PROJECTION",
        "PROJECTED MM VALUES",
        "POSSIBLE CONSEQUENCES",
        "DISCARD CHANGES",
        "PREVIEW CHANGES",
        "VALIDATE",
        "SAVE CONFIGURATION",
    ]) assert.match(source, new RegExp(expected));
    assert.match(source, /moneyManagement\.resetConfigurationDraft/);
    assert.match(source, /moneyManagement\.saveConfiguration/);
    assert.doesNotMatch(source, /botStart|placeOrder|createOrder|setLeverage/);
});

test("page places the shared card after four tabs and before selected content", async () => {
    const source = await readFile(new URL("../../pages/MoneyManagementPage.jsx", import.meta.url), "utf8");
    const tabs = source.indexOf('<nav aria-label="Money Management sections" className="mm-tabs">');
    const shared = source.indexOf("<MoneyManagementApplicationProjectionCard");
    const panel = source.indexOf('<section className="mm-tab-panel"');
    assert.ok(tabs >= 0 && shared > tabs && panel > shared);
    assert.match(source, /createMoneyManagementApplicationProjectionViewModel/);
});

test("configuration workspace renders seven compact numbered card summaries", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    for (const icon of ["01", "02", "03", "04", "05", "06", "07"]) {
        assert.match(source, new RegExp(`icon="${icon}"`));
    }
    assert.match(source, /mm-config-card-heading/);
});

test("risk primitive renders a semicircle meter with a needle", async () => {
    const [source, styles] = await Promise.all([
        readSource("MoneyManagementRiskPrimitives.jsx"),
        readFile(new URL("../../styles/money-management.css", import.meta.url), "utf8"),
    ]);
    assert.match(source, /--mm-gauge-angle/);
    assert.match(source, /mm-gauge__needle/);
    assert.match(styles, /conic-gradient/);
    assert.match(styles, /border-radius: 136px 136px 0 0/);
});
