import assert from "node:assert/strict";
import test from "node:test";

import {
  createDefaultPropConfiguration,
  createPropProfileKey,
  createPropRiskImpactPreview,
  discardPropDraft,
  isPropConfigurationDirty,
  loadPropConfiguration,
  loadPropDraft,
  PROP_CONFIGURATION_STORAGE_KEY,
  propFieldEffectGuide,
  savePropConfiguration,
  savePropDraft,
  validatePropConfiguration,
} from "./propConfigurationModel.js";

function memoryStorage(initial = {}) {
  const map = new Map(Object.entries(initial));
  return {
    dump: () => Object.fromEntries(map),
    getItem: (key) => (map.has(key) ? map.get(key) : null),
    removeItem: (key) => map.delete(key),
    setItem: (key, value) => map.set(key, String(value)),
  };
}

const PROFILE = Object.freeze({ provider: "HYROTRADER", challenge: "CORE", phase: "PHASE_1" });

test("profile keys separate provider, challenge, and phase", () => {
  assert.equal(createPropProfileKey(PROFILE), "HYROTRADER::CORE::PHASE_1");
  assert.throws(() => createPropProfileKey({ ...PROFILE, provider: "NOPE" }), /invalid provider/);
  assert.throws(() => createPropProfileKey({ ...PROFILE, challenge: "NOPE" }), /invalid challenge/);
  assert.throws(() => createPropProfileKey({ ...PROFILE, phase: "NOPE" }), /invalid phase/);
});

test("backend catalog provider/challenge/phase ids are accepted without translation", () => {
  for (const profile of [
    { provider: "HYROTRADER", challenge: "CORE", phase: "PHASE_1" },
    { provider: "HYROTRADER", challenge: "ONE_STEP", phase: "FUNDED" },
    { provider: "HYROTRADER", challenge: "TWO_STEP", phase: "PHASE_2" },
    { provider: "HYROTRADER", challenge: "INSTANT", phase: "FUNDED" },
  ]) {
    assert.equal(typeof createPropProfileKey(profile), "string");
    assert.equal(createDefaultPropConfiguration(profile).profileKey, createPropProfileKey(profile));
  }
});

test("default configuration exposes five survival groups and contract rules independently", () => {
  const configuration = createDefaultPropConfiguration(PROFILE);
  assert.equal(configuration.schemaVersion, 1);
  assert.equal(configuration.revision, 0);
  assert.equal(configuration.runtimeApplication, "NOT_CONNECTED");
  assert.equal(configuration.configurationSource, "SYNTHETIC_PREVIEW_DEFAULT");
  for (const key of ["riskBudget", "maximumRiskPerTrade", "scalingEnabled", "recoveryEnabled"]) {
    assert.ok(Object.hasOwn(configuration.settings, key));
  }
  assert.ok(Object.hasOwn(configuration.contractRules, "profitTarget"));
  assert.equal(configuration.contractRuleSource, "SYNTHETIC");
  assert.equal(validatePropConfiguration(configuration).valid, true);
});

test("save and reload preserve profile isolation and revisions", () => {
  const storage = memoryStorage();
  const normalKey = "tradingai.moneyManagement.configuration.v1";
  storage.setItem(normalKey, "NORMAL_SETTINGS_UNTOUCHED");

  const first = createDefaultPropConfiguration(PROFILE);
  const saved = savePropConfiguration(
    storage,
    { ...first, settings: { ...first.settings, maximumRiskPerTrade: "7.5" } },
    0,
  );
  assert.equal(saved.revision, 1);
  assert.equal(saved.settings.maximumRiskPerTrade, "7.5");
  assert.equal(saved.runtimeApplication, "NOT_CONNECTED");
  assert.equal(saved.contractRuleSource, "SYNTHETIC");

  const entered = savePropConfiguration(
    storage,
    {
      ...saved,
      contractRuleSource: "USER_ENTERED_UNVERIFIED",
      contractRules: { ...saved.contractRules, profitTarget: "12" },
    },
    saved.revision,
  );
  assert.equal(entered.revision, 2);
  assert.equal(entered.contractRuleSource, "USER_ENTERED_UNVERIFIED");

  const reloaded = loadPropConfiguration(storage, PROFILE);
  assert.equal(reloaded.revision, 2);
  assert.equal(reloaded.settings.maximumRiskPerTrade, "7.5");
  assert.equal(reloaded.contractRules.profitTarget, "12");

  const otherProfile = loadPropConfiguration(storage, { ...PROFILE, challenge: "TWO_STEP" });
  assert.equal(otherProfile.revision, 0);
  assert.notEqual(otherProfile.settings.maximumRiskPerTrade, "7.5");

  const otherChallenge = loadPropConfiguration(storage, { ...PROFILE, challenge: "INSTANT" });
  assert.equal(otherChallenge.revision, 0);

  const otherPhase = loadPropConfiguration(storage, { ...PROFILE, phase: "FUNDED" });
  assert.equal(otherPhase.revision, 0);

  assert.equal(storage.getItem(normalKey), "NORMAL_SETTINGS_UNTOUCHED");
  assert.ok(storage.getItem(PROP_CONFIGURATION_STORAGE_KEY).includes("HYROTRADER::CORE::PHASE_1"));
});

test("save rejects stale revisions and invalid values", () => {
  const storage = memoryStorage();
  const base = createDefaultPropConfiguration(PROFILE);
  savePropConfiguration(storage, base, 0);
  assert.throws(
    () => savePropConfiguration(storage, base, 0),
    (error) => error.code === "PROP_CONFIGURATION_REVISION_CONFLICT" && error.currentRevision === 1,
  );

  const invalid = {
    ...base,
    settings: { ...base.settings, budgetWarningThreshold: "95", budgetProtectionThreshold: "90" },
  };
  const validation = validatePropConfiguration(invalid);
  assert.equal(validation.valid, false);
  assert.match(validation.errors.budgetProtectionThreshold, /exceed warning/);
});

test("corrupt or schema-mismatched storage falls back to a clean default", () => {
  const storage = memoryStorage({
    [PROP_CONFIGURATION_STORAGE_KEY]: "{not-json",
  });
  assert.equal(loadPropConfiguration(storage, PROFILE).revision, 0);

  const mismatch = memoryStorage({
    [PROP_CONFIGURATION_STORAGE_KEY]: JSON.stringify({ schemaVersion: 999, profiles: {} }),
  });
  assert.equal(loadPropConfiguration(mismatch, PROFILE).configurationSource, "SYNTHETIC_PREVIEW_DEFAULT");
});

test("drafts round-trip, report dirtiness, and can be discarded per profile", () => {
  const storage = memoryStorage();
  const saved = createDefaultPropConfiguration(PROFILE);
  const draft = { ...saved, settings: { ...saved.settings, riskBudget: "75" } };
  assert.equal(isPropConfigurationDirty(saved, draft), true);
  assert.equal(isPropConfigurationDirty(saved, saved), false);
  savePropDraft(storage, draft);
  assert.equal(loadPropDraft(storage, PROFILE).settings.riskBudget, "75");
  assert.equal(loadPropDraft(storage, { ...PROFILE, phase: "FUNDED" }), null);
  discardPropDraft(storage, PROFILE);
  assert.equal(loadPropDraft(storage, PROFILE), null);
});

test("risk preview recalculates before/after while keeping unknown measurements unknown", () => {
  const saved = createDefaultPropConfiguration(PROFILE);
  const draft = { ...saved, settings: { ...saved.settings, maximumRiskPerTrade: "10" } };
  const preview = createPropRiskImpactPreview(saved, draft);
  assert.equal(preview.valid, true);
  assert.equal(preview.beforeRisk, "5.00");
  assert.equal(preview.afterRisk, "10.00");
  assert.equal(preview.riskDifference, "+5.00");
  assert.equal(preview.configuredPerTradeBudgetUse, "20.00");
  assert.equal(preview.estimatedLossCapacity, "5");
  assert.equal(preview.actualRemainingBudget, "UNKNOWN");
  assert.equal(preview.actualLoss, "UNKNOWN");
  assert.equal(preview.currentDrawdown, "UNKNOWN");
  assert.equal(preview.estimatedPositionSize, "NOT CALCULABLE");
  assert.equal(preview.reentryEligibility, "NOT CONNECTED");
  assert.equal(preview.hasSavedConfiguration, false);
  assert.equal(preview.draftCurve.length, 9);
});

test("contract and internal protection are compared without merging data", () => {
  const saved = createDefaultPropConfiguration(PROFILE);
  const draft = {
    ...saved,
    settings: { ...saved.settings, internalMaximumDrawdown: "6" },
    contractRules: { ...saved.contractRules, maximumLossLimit: "5" },
  };
  const preview = createPropRiskImpactPreview(saved, draft);
  assert.equal(preview.contractLimit, "5.00");
  assert.equal(preview.internalProtectionLimit, "6.00");
  assert.equal(preview.protectionMargin, "-1.00");
  assert.equal(preview.protectionState, "INTERNAL LIMIT EXCEEDS CONTRACT");
  assert.equal(preview.contractRuleSource, "SYNTHETIC");
});

test("field effect guide provides up/down guidance for survival and contract fields", () => {
  for (const key of ["riskBudget", "maximumRiskPerTrade", "recoveryTrigger", "maximumLossLimit"]) {
    const guide = propFieldEffectGuide(key);
    assert.ok(guide.up.length > 0);
    assert.ok(guide.down.length > 0);
  }
  const fallback = propFieldEffectGuide("not-a-field");
  assert.ok(fallback.up.length > 0);
});
