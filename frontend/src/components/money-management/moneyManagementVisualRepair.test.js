import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("configuration groups keep a separate header, status, and summary", async () => {
    const source = await readSource("MoneyManagementConfigurationWorkspace.jsx");
    assert.match(source, /mm-config-groups/);
    assert.match(source, /mm-config-group__header/);
    assert.match(source, /mm-config-group__status/);
    assert.equal([...source.matchAll(/cardId="[^"]+"/g)].length, 8);
});

test("control center keeps the compact summary and folds repeated metrics", async () => {
    const source = await readSource("MoneyManagementPriorityStatus.jsx");
    for (const label of ["TRADING STATUS", "MM STATUS", "ACCOUNT CAPITAL", "ACTIVE RULES", "ROOT BLOCKER", "PROP_CONTRACT_AUTHORITY_NOT_CONNECTED"]) {
        assert.match(source, new RegExp(label));
    }
    assert.match(source, /mm-control-center__details/);
    assert.match(source, /mm-control-center__summary/);
    assert.match(source, /現在のモード/);
    assert.doesNotMatch(source, /PROP保護：未適用/);
    assert.doesNotMatch(source, /mm-control-center__sticky/);
    const detailsAt = source.indexOf("<details");
    const explanationAt = source.indexOf("MM OFFはTRADING READYを意味しません");
    assert.ok(detailsAt >= 0 && explanationAt > detailsAt);
    assert.match(source, /runtimeCurrent && current\?\.entryPermission === "BLOCK"/);
});

test("history disconnect stays distinct from an empty history", async () => {
    const [reader, charts, history] = await Promise.all([
        readSource("../../features/money-management/state/moneyManagementMonitoringReader.js"),
        readSource("MoneyManagementCapitalDrawdownSection.jsx"),
        readSource("MoneyManagementRuntimeHistoryCard.jsx"),
    ]);
    assert.match(reader, /historyError/);
    assert.match(charts, /NOT CONNECTED/);
    assert.match(charts, /history request error/);
    assert.match(history, /NOT CONNECTED。履歴エンドポイントに接続できません/);
    assert.match(history, /No runtime history yet/);
});

test("monitoring does not present a stale entry decision as the current permission", async () => {
    const source = await readSource("MoneyManagementMonitoringWorkspace.jsx");
    assert.match(source, /LAST_RECORDED/);
    assert.match(source, /現在の取引可否ではありません/);
    assert.match(source, /Entry Permission/);
});
