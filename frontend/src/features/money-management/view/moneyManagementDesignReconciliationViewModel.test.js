import assert from "node:assert/strict";
import test from "node:test";
import { validConfiguration, validStatus } from "../contracts/moneyManagementFixtures.js";
import { createCurrentConfigurationViewModel } from "./moneyManagementAuthorityViewModel.js";
import { createMoneyManagementDesignReconciliationViewModel } from "./moneyManagementDesignReconciliationViewModel.js";

function model(overrides = {}) {
  const configuration = validConfiguration({ source: "PERSISTED" });
  const status = validStatus();
  const current = createCurrentConfigurationViewModel({ configuration, status, displayState: "READY", ...overrides });
  return createMoneyManagementDesignReconciliationViewModel({
    current, configuration, status, draft: configuration,
    interaction: { configuration: { draftStatus: "SAVED", saveDisabledReason: "no unsaved changes" } },
  });
}

test("compact summary separates viewing, saved, effective and current authority", () => {
  const result = model();
  assert.equal(result.summary.find(row => row.label === "Viewing Profile").value, "NORMAL TRADING");
  assert.equal(result.summary.find(row => row.label === "Effective Status").value, "CURRENT_RUNTIME");
  assert.match(result.summary.find(row => row.label === "Saved Status").value, /PERSISTED/);
});

test("effect explanation covers deterministic and explicitly unavailable controls", () => {
  const result = model();
  assert.ok(result.effects.length >= 12);
  assert.match(result.effects.find(row => row.label === "Kelly Criterion").effect, /NOT IMPLEMENTED/);
  assert.match(result.effects.find(row => row.label === "Monthly Loss").effect, /does not clear/);
});

test("rule interaction preserves backend authority and unknown preview semantics", () => {
  const result = model();
  assert.match(result.note, /Backend MM Authority/);
  assert.equal(result.ruleInteraction.find(row => row.label === "Limiting Rule").value, "NONE REPORTED BY RUNTIME");
});

test("editing preview is unsaved and never reported as effective", () => {
  const configuration = validConfiguration({ source: "PERSISTED" });
  const draft = { ...configuration, riskPerTradePercent: "0.75" };
  const status = validStatus();
  const current = createCurrentConfigurationViewModel({ configuration, configurationDraft: draft, draftStatus: "UNSAVED CHANGES", status, displayState: "READY" });
  const result = createMoneyManagementDesignReconciliationViewModel({ current, configuration, status, draft, interaction: { configuration: { draftStatus: "UNSAVED CHANGES", saveDisabledReason: null } } });
  assert.equal(result.preview.active, true);
  assert.equal(result.preview.rows[0].authority, "EDITING_PREVIEW / NOT SAVED / NOT EFFECTIVE");
});
