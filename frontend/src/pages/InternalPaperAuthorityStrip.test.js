import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const strip = await readFile(new URL("../components/prop-accounts/InternalPaperAuthorityStrip.jsx", import.meta.url), "utf8");
const dashboard = await readFile(new URL("./Dashboard.jsx", import.meta.url), "utf8");
const account = await readFile(new URL("./AccountStatusPage.jsx", import.meta.url), "utf8");

test("internal paper authority is visible and does not claim a Hyro connection", () => {
    for (const label of [
        "TRADING_MODE",
        "MM_APPLIED_STATUS",
        "PAPER_PROTECTION_STATUS",
        "HYRO_CONNECTION_STATUS",
        "PROP_LIVE_PROTECTION_STATUS",
    ]) {
        assert.match(strip, new RegExp(label));
    }
    for (const state of ["NOT_APPLIED", "READY", "ACTIVE", "STOPPED", "UNVERIFIED"]) {
        assert.match(strip, new RegExp(state));
    }
    assert.match(strip, /protectionDisplayStatus/);
    assert.match(strip, /data-hyro-connection="UNVERIFIED"/);
    assert.match(strip, /data-prop-live-protection="NOT_APPLIED"/);
    assert.match(strip, /HyroTrader口座ではありません/);
    assert.doesNotMatch(strip, /CONNECTED/);
    assert.match(dashboard, /<InternalPaperAuthorityStrip botStatus=\{botStatus\}/);
    assert.match(account, /<InternalPaperAuthorityStrip botStatus=\{botStatus\}/);
});
