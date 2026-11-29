import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
  MONEY_MANAGEMENT_EFFECTIVE_RULES,
  MONEY_MANAGEMENT_QUARANTINED_RULES,
  buildMoneyManagementConfigurationPayload,
  configurationDraftFromAuthoritative,
  normalizeMoneyManagementConfiguration,
  validateMoneyManagementConfigurationDraft,
} from "./moneyManagementContracts.js";
import { validConfiguration } from "./moneyManagementFixtures.js";

const readSource = (relative) =>
  readFile(new URL(relative, import.meta.url), "utf8");

function authorityConfiguration(overrides = {}) {
  return {
    ...validConfiguration(),
    authority: {
      schemaVersion: "money-management-authority/v1",
      globalEnabled: false,
      explicit: true,
      source: "PERSISTED",
      needsReconfirmation: false,
      rules: {
        ...Object.fromEntries(
          MONEY_MANAGEMENT_EFFECTIVE_RULES.map((key) => [key, true]),
        ),
        ...Object.fromEntries(
          MONEY_MANAGEMENT_QUARANTINED_RULES.map((key) => [key, false]),
        ),
      },
      ruleStates: Object.fromEntries(
        MONEY_MANAGEMENT_EFFECTIVE_RULES.map((key) => [key, "DISABLED"]),
      ),
      effectiveRules: [],
      quarantinedRules: [...MONEY_MANAGEMENT_QUARANTINED_RULES],
    },
    ...overrides,
  };
}

test("authority is normalized into explicit global and per-rule switches", () => {
  const configuration = normalizeMoneyManagementConfiguration(
    authorityConfiguration(),
  );
  assert.ok(configuration.authority);
  assert.equal(configuration.authority.globalEnabled, false);
  assert.equal(configuration.authority.explicit, true);
  assert.equal(
    configuration.authority.rules.dailyLoss,
    true,
  );
  assert.equal(
    configuration.authority.rules.profitLock,
    false,
  );
});

test("legacy configuration without authority stays non-authoritative", () => {
  const configuration = normalizeMoneyManagementConfiguration(
    validConfiguration(),
  );
  assert.equal(configuration.authority, null);
  const draft = configurationDraftFromAuthoritative(configuration);
  assert.equal("rules" in draft, false);
});

test("global OFF and rule toggles are sent as an explicit authority update", () => {
  const configuration = normalizeMoneyManagementConfiguration(
    authorityConfiguration(),
  );
  const draft = {
    ...configurationDraftFromAuthoritative(configuration),
    enabled: false,
    rules: {
      ...configuration.authority.rules,
      monthlyLoss: false,
    },
  };
  assert.equal(
    validateMoneyManagementConfigurationDraft(draft, configuration.revision)
      .valid,
    true,
  );
  const payload = buildMoneyManagementConfigurationPayload(
    draft,
    configuration.revision,
  );
  assert.equal(payload.enabled, false);
  assert.equal(payload.rules.monthlyLoss, false);
  assert.equal(payload.expectedRevision, configuration.revision);
});

test("invalid rule toggle shape is rejected before save", () => {
  const configuration = normalizeMoneyManagementConfiguration(
    authorityConfiguration(),
  );
  const draft = {
    ...configurationDraftFromAuthoritative(configuration),
    rules: { dailyLoss: "yes" },
  };
  const validation = validateMoneyManagementConfigurationDraft(
    draft,
    configuration.revision,
  );
  assert.equal(validation.valid, false);
  assert.equal(validation.errors.rules, "INVALID_RULE_TOGGLE");
});

test("configuration workspace mounts the global authority card and warning", async () => {
  const [workspace, card] = await Promise.all([
    readSource(
      "../../../components/money-management/MoneyManagementConfigurationWorkspace.jsx",
    ),
    readSource(
      "../../../components/money-management/MoneyManagementGlobalAuthorityCard.jsx",
    ),
  ]);
  assert.match(workspace, /MoneyManagementGlobalAuthorityCard/);
  assert.match(card, /GLOBAL MONEY MANAGEMENT/);
  assert.match(card, /MONEY MANAGEMENT DISABLED/);
  assert.match(card, /MONEY_MANAGEMENT_EFFECTIVE_RULES/);
  assert.match(card, /SAVED BUT NOT EFFECTIVE/);
  assert.doesNotMatch(card, /placeOrder|createOrder|setLeverage/);
});

test("monitoring workspace renders SAVED / EFFECTIVE / EXECUTED provenance without promoting last-known", async () => {
  const source = await readSource(
    "../../../components/money-management/MoneyManagementMonitoringWorkspace.jsx",
  );
  assert.match(source, /AUTHORITY PROVENANCE/);
  assert.match(source, /data-testid="mm-authority-provenance"/);
  assert.match(source, /monitoring\?\.provenance/);
  assert.match(source, /monitoring\?\.currentRuntime/);
  assert.match(source, /monitoring\?\.currentMMBlock/);
  assert.doesNotMatch(source, /currentRuntime\s*[:=]\s*["']LIVE["']/);
  assert.doesNotMatch(source, /placeOrder|createOrder|setLeverage/);
});
