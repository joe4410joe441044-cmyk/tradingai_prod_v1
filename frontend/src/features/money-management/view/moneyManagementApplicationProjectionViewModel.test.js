import assert from "node:assert/strict";
import test from "node:test";

import { validConfiguration, validStatus } from "../contracts/moneyManagementFixtures.js";
import {
  createCurrentConfigurationViewModel,
  MM_PROFILE,
} from "./moneyManagementAuthorityViewModel.js";
import { createMoneyManagementApplicationProjectionViewModel } from "./moneyManagementApplicationProjectionViewModel.js";

function build({ configuration = validConfiguration({ source: "PERSISTED" }), draft = null, status = validStatus(), profile = MM_PROFILE.NORMAL_TRADING, displayState = "READY", fieldErrors = {} } = {}) {
  const editing = draft ?? configuration;
  const current = createCurrentConfigurationViewModel({
    configuration,
    configurationDraft: editing,
    draftStatus: editing === configuration ? "SAVED" : "UNSAVED CHANGES",
    displayState,
    profile,
    status,
  });
  return createMoneyManagementApplicationProjectionViewModel({
    configuration,
    current,
    draft: editing,
    interaction: { configuration: { fieldErrors } },
    status,
  });
}

test("no changes keeps saved and editing equal without claiming a runtime mutation", () => {
  const result = build();
  assert.equal(result.preview.active, false);
  assert.equal(result.application.pendingChanges, "0 UNSAVED CHANGES");
  assert.match(result.authority.join(" "), /SAVED ≠ EFFECTIVE ≠ EDITING PREVIEW/);
  assert.match(result.projection.rows[0].authority, /THEORETICAL PROJECTION/);
});

test("increased risk calculates a deterministic capital projection and consequence", () => {
  const configuration = validConfiguration({ source: "PERSISTED" });
  const draft = { ...configuration, riskPerTradePercent: "0.75" };
  const result = build({ configuration, draft });
  const risk = result.settings.find((row) => row.key === "riskPerTradePercent");
  const projection = result.projection.rows.find((row) => row.key === "riskPerTradePercent");
  assert.equal(risk.changed, true);
  assert.equal(risk.difference, "+0.25pt");
  assert.ok(Number(projection.editing) > Number(projection.saved));
  assert.match(result.consequences[0].text, /リスク予算が増加/);
});

test("decreased drawdown increases the theoretical survival buffer", () => {
  const configuration = validConfiguration({ source: "PERSISTED" });
  const draft = { ...configuration, maximumDrawdownPercent: "4.00" };
  const result = build({ configuration, draft });
  const buffer = result.projection.rows.find((row) => row.key === "survivalBuffer");
  assert.ok(Number(buffer.editing) > Number(buffer.saved));
  assert.match(result.consequences.find((row) => row.key === "maximumDrawdownPercent").text, /許容範囲が縮小/);
});

test("capital unknown never fabricates projected USDT values", () => {
  const configuration = validConfiguration({ source: "PERSISTED" });
  const result = build({ configuration, status: null, displayState: "UNAVAILABLE" });
  assert.equal(result.projection.capital, "UNKNOWN");
  for (const row of result.projection.rows.filter((entry) => entry.unit === "USDT")) {
    assert.ok(["UNKNOWN", "NOT PROJECTED"].includes(row.editing));
  }
});

test("PROP remains not connected and cannot validate or save NORMAL settings", () => {
  const result = build({ profile: MM_PROFILE.PROP_CHALLENGE });
  assert.equal(result.application.saved, "NOT_CONNECTED");
  assert.equal(result.application.effectiveStatus, "NOT_CONNECTED");
  assert.equal(result.validation.valid, false);
  assert.equal(result.projection.rows[0].authority, "NOT_CONNECTED");
});

test("invalid numeric input blocks local validation", () => {
  const configuration = validConfiguration({ source: "PERSISTED" });
  const draft = { ...configuration, riskPerTradePercent: "invalid" };
  const result = build({ configuration, draft, fieldErrors: { riskPerTradePercent: "invalid decimal" } });
  assert.equal(result.validation.valid, false);
  assert.equal(result.validation.errorCount, 1);
  assert.equal(result.projection.rows.find((row) => row.key === "riskPerTradePercent").editing, "UNKNOWN");
});
