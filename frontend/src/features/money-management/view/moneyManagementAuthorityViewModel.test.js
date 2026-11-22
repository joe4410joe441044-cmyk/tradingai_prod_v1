import assert from "node:assert/strict";
import test from "node:test";

import {
  createAccountSurvivalViewModel,
  createCurrentConfigurationViewModel,
  createPropChallengeViewModel,
  createRiskGaugeViewModel,
  MM_DECISION_AUTHORITY,
  MM_FRESHNESS,
  MM_PROFILE,
  MM_PROVENANCE,
  MM_ZONE,
  parseTradeSettingsRevision,
} from "./moneyManagementAuthorityViewModel.js";
import {
  validConfiguration,
  validStatus,
} from "../contracts/moneyManagementFixtures.js";

function currentInput(overrides = {}) {
  return {
    profile: MM_PROFILE.NORMAL_TRADING,
    status: validStatus(),
    configuration: validConfiguration(),
    displayState: "READY",
    tradeSettingsRevision: 38,
    ...overrides,
  };
}

test("current configuration keeps three revision systems separate", () => {
  const model = createCurrentConfigurationViewModel(currentInput());
  assert.equal(model.isProp, false);
  assert.equal(model.revisions.length, 3);
  assert.deepEqual(
    model.revisions.map((entry) => entry.label),
    ["TRADE SETTINGS REV", "MM CONFIG REV", "RUNTIME REV"],
  );
  assert.equal(model.revisions[0].value, 38);
  assert.equal(model.revisions[1].value, 7);
  assert.equal(model.revisions[2].value, 11);
  assert.match(model.revisions[0].note, /独立/);
  assert.equal(model.decisionAuthority, MM_DECISION_AUTHORITY.CURRENT);
  assert.equal(model.freshness, MM_FRESHNESS.FRESH);
});

test("current configuration surfaces entry permission and root blocker", () => {
  const model = createCurrentConfigurationViewModel(currentInput({
    status: validStatus({
      executionEntryAllowed: false,
      riskState: "LOCKED",
      recommendedAction: "BLOCK_EXECUTION",
      blockReasons: ["MONTHLY_LOSS_BLOCK"],
    }),
  }));
  assert.equal(model.entryPermission, "BLOCK");
  assert.equal(model.rootBlocker, "MONTHLY_LOSS_BLOCK");
  const entry = model.fields.find((field) => field.key === "entry");
  assert.equal(entry.current, "BLOCK");
  const blocker = model.fields.find((field) => field.key === "rootBlocker");
  assert.equal(blocker.current, "MONTHLY_LOSS_BLOCK");
  assert.equal(blocker.note, MM_DECISION_AUTHORITY.CURRENT);
});

test("stale runtime is LAST_RECORDED and never claims current effective values", () => {
  const model = createCurrentConfigurationViewModel(currentInput({
    displayState: "STALE",
  }));
  assert.equal(model.freshness, MM_FRESHNESS.STALE);
  assert.equal(model.decisionAuthority, MM_DECISION_AUTHORITY.LAST);
  assert.equal(model.entryPermission, "UNKNOWN");
  const riskPerTrade = model.fields.find((field) => field.key === "riskPerTrade");
  assert.equal(riskPerTrade.configured, "0.50");
  assert.equal(riskPerTrade.effective, null);
  assert.equal(model.statusLabel.text, "NORMAL (LAST_RECORDED)");
});

test("PROP profile never borrows NORMAL MM configuration", () => {
  const model = createCurrentConfigurationViewModel(currentInput({
    profile: MM_PROFILE.PROP_CHALLENGE,
  }));
  assert.equal(model.isProp, true);
  assert.equal(model.entryPermission, "NOT_CONNECTED");
  assert.equal(model.revisions[1].value, "N/A");
  assert.equal(model.revisions[2].value, "N/A");
  for (const field of model.fields) {
    if (field.key === "profile") continue;
    assert.ok(
      !["0.50", "5.00", "4.00", "20.00"].includes(field.configured),
      `PROP field ${field.key} must not borrow NORMAL values`,
    );
  }
  assert.ok(model.activeRules.some((rule) => rule.includes("NOT_CONNECTED")));
});

test("provenance separates DEFAULT, CONFIGURED, SAVED, EFFECTIVE, CURRENT, LAST", () => {
  const defaults = createCurrentConfigurationViewModel(currentInput({
    configuration: validConfiguration({ source: "DEFAULT" }),
  }));
  assert.equal(
    defaults.fields.find((field) => field.key === "riskPerTrade").provenance,
    MM_PROVENANCE.DEFAULT,
  );

  const configuredEqual = createCurrentConfigurationViewModel(currentInput({
    configuration: validConfiguration({ source: "PERSISTED" }),
  }));
  assert.equal(
    configuredEqual.fields.find((field) => field.key === "riskPerTrade").provenance,
    MM_PROVENANCE.CONFIGURED,
  );

  const savedDifferent = createCurrentConfigurationViewModel(currentInput({
    configuration: validConfiguration({
      source: "PERSISTED",
      riskPerTradePercent: "0.75",
    }),
  }));
  assert.equal(
    savedDifferent.fields.find((field) => field.key === "riskPerTrade").provenance,
    MM_PROVENANCE.SAVED,
  );
  assert.equal(
    savedDifferent.fields.find((field) => field.key === "riskBudget").provenance,
    MM_PROVENANCE.CURRENT_RUNTIME,
  );

  const lastRecorded = createCurrentConfigurationViewModel(currentInput({
    displayState: "STALE",
  }));
  assert.equal(
    lastRecorded.fields.find((field) => field.key === "entry").provenance,
    MM_PROVENANCE.LAST_DECISION,
  );
  assert.equal(
    lastRecorded.fields.find((field) => field.key === "riskPerTrade").effective,
    null,
  );
});

test("editing preview is explicit and never saved/effective", () => {
  const model = createCurrentConfigurationViewModel(currentInput({
    configurationDraft: {
      ...validConfiguration(),
      riskPerTradePercent: "0.75",
    },
    draftStatus: "UNSAVED CHANGES",
  }));
  assert.equal(model.editingPreview.active, true);
  const entry = model.editingPreview.fields.find((field) => field.key === "riskPerTradePercent");
  assert.equal(entry.configured, "0.50");
  assert.equal(entry.preview, "0.75");
  assert.equal(
    model.fields.find((field) => field.key === "riskPerTrade").configured,
    "0.50",
  );
  assert.equal(
    model.fields.find((field) => field.key === "riskPerTrade").effective,
    "0.50",
  );
});

test("risk gauges expose the six primary and nine expanded metrics", () => {
  const model = createRiskGaugeViewModel(currentInput());
  assert.equal(model.main.length, 6);
  assert.equal(model.expanded.length, 9);
  assert.equal(model.all.length, 15);
  assert.deepEqual(
    model.main.map((gauge) => gauge.id),
    [
      "leverage",
      "maximum-drawdown",
      "risk-per-trade",
      "exposure",
      "daily-loss",
      "account-survival",
    ],
  );
  for (const gauge of model.all) {
    assert.equal(typeof gauge.zoneReason, "string");
    assert.ok(gauge.zoneReason.length > 0);
    assert.equal(typeof gauge.source, "string");
    assert.equal(typeof gauge.freshness, "string");
    assert.ok("configured" in gauge);
    assert.ok("effective" in gauge);
    assert.ok("current" in gauge);
    assert.ok("limit" in gauge);
    assert.ok("buffer" in gauge);
  }
});

test("zones use decision reasons rather than fabricating loss percentages", () => {
  const monthly = createRiskGaugeViewModel(currentInput({
    status: validStatus({
      riskState: "LOCKED",
      recommendedAction: "BLOCK_EXECUTION",
      executionEntryAllowed: false,
      blockReasons: ["MONTHLY_LOSS_BLOCK"],
    }),
  }));
  assert.equal(monthly.zones.monthlyLoss, MM_ZONE.DANGER);
  const monthlyGauge = monthly.all.find((gauge) => gauge.id === "monthly-loss");
  assert.equal(monthlyGauge.current, null);
  assert.match(monthlyGauge.zoneReason, /MONTHLY_LOSS_BLOCK/);

  const safe = createRiskGaugeViewModel(currentInput());
  assert.equal(safe.zones.dailyLoss, MM_ZONE.SAFE);
  assert.equal(safe.zones.weeklyLoss, MM_ZONE.SAFE);
  assert.equal(safe.zones.monthlyLoss, MM_ZONE.SAFE);

  const stale = createRiskGaugeViewModel(currentInput({ displayState: "STALE" }));
  assert.equal(stale.zones.dailyLoss, MM_ZONE.UNKNOWN);
  assert.equal(stale.zones.monthlyLoss, MM_ZONE.UNKNOWN);
  assert.equal(stale.freshness, MM_FRESHNESS.STALE);
});

test("unexposed metrics remain UNKNOWN instead of being converted to SAFE", () => {
  const model = createRiskGaugeViewModel(currentInput());
  for (const id of [
    "margin-utilization",
    "kelly-allocation",
    "balsara-risk-of-ruin",
    "profit-giveback",
    "prop-contract-buffer",
  ]) {
    const gauge = model.all.find((entry) => entry.id === id);
    assert.equal(gauge.zone, MM_ZONE.UNKNOWN, `${id} must be UNKNOWN`);
  }
  const leverage = model.all.find((entry) => entry.id === "leverage");
  assert.equal(leverage.zone, MM_ZONE.UNKNOWN);
  assert.equal(leverage.effective, null);
});

test("TOO_STRICT is only raised with an explicit executable-quantity basis", () => {
  const tooStrict = createRiskGaugeViewModel(currentInput({
    status: validStatus({
      metrics: {
        ...validStatus().metrics,
        riskUtilization: "40.00",
        exposureUtilization: "40.00",
        recommendedPositionQuantity: "0",
      },
    }),
  }));
  assert.equal(tooStrict.zones.riskPerTrade, MM_ZONE.TOO_STRICT);
  const risk = tooStrict.all.find((gauge) => gauge.id === "risk-per-trade");
  assert.match(risk.zoneReason, /no executable quantity/);
});

test("account survival exposes five editable-view groups and read-only PROP compliance", () => {
  const model = createAccountSurvivalViewModel(currentInput());
  assert.equal(model.groups.length, 5);
  assert.deepEqual(
    model.groups.map((group) => group.label.slice(0, 2)),
    ["A.", "B.", "C.", "D.", "E."],
  );
  assert.equal(model.propCompliance.connected, false);
  for (const group of model.groups) {
    assert.equal(typeof group.editable, "string");
    assert.equal(typeof group.saveTarget, "string");
    assert.equal(typeof group.runtimeApplied, "string");
  }
  assert.ok(model.propCompliance.rows.every((row) => row.source === "PROP_NOT_CONNECTED"
    || row.source === "PROP_READ_ONLY"));
  const profitLock = model.groups
    .find((group) => group.id === "profit-preservation")
    .rows.find((row) => row.label === "Profit Lock Start");
  assert.equal(profitLock.value, "UNKNOWN");
  assert.equal(profitLock.source, "NOT_EXPOSED");
});

test("PROP challenge model is explicitly not connected and never invents rules", () => {
  const model = createPropChallengeViewModel();
  assert.equal(model.authority.availability, "NOT_CONNECTED");
  assert.equal(model.authority.ruleAuthority, "NOT_IMPLEMENTED_AS_TRADING_AUTHORITY");
  assert.equal(model.authority.adoptedRuleValues, false);
  assert.equal(model.authority.connectedToMmOrExecution, false);
  assert.ok(model.ruleRows.length >= 8);
  assert.ok(model.ruleRows.every((row) => row.value === "UNKNOWN"));
  assert.ok(model.ruleRows.every((row) => row.source === "UNVERIFIED"));
  assert.ok(model.providerMatrix.every((row) => row.support === "UNVERIFIED"));
  assert.deepEqual(
    model.ruleSourceLegend.map((entry) => entry.value),
    ["VERIFIED_OFFICIAL", "UNVERIFIED", "SYNTHETIC", "UNKNOWN", "OUTDATED"],
  );
  assert.equal(
    model.ruleSourceLegend.find((entry) => entry.active).value,
    "UNVERIFIED",
  );
  assert.ok(model.notes.some((note) => note.includes("HyroTrader")));
});

test("trade settings revision parsing is defensive", () => {
  assert.equal(parseTradeSettingsRevision(null), null);
  assert.equal(parseTradeSettingsRevision("not json"), null);
  assert.equal(parseTradeSettingsRevision(JSON.stringify({ revision: 38 })), 38);
  assert.equal(parseTradeSettingsRevision(JSON.stringify({ revision: -1 })), null);
  assert.equal(parseTradeSettingsRevision(JSON.stringify({ revision: "38" })), null);
});
