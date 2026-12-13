import assert from "node:assert/strict";
import test from "node:test";

import {
  createMoneyManagementMasterStatusViewModel,
  MM_MASTER_RULE_STATE,
  MM_MASTER_RULES,
} from "./moneyManagementMasterStatusViewModel.js";

function configuration(overrides = {}) {
  return {
    available: true,
    enabled: false,
    dailyWarningPercent: "1.00",
    dailyBlockPercent: "3.00",
    weeklyWarningPercent: "2.00",
    weeklyBlockPercent: "3.00",
    monthlyWarningPercent: "3.50",
    monthlyBlockPercent: "4.00",
    maximumDrawdownPercent: "5.00",
    totalExposurePercent: "20.00",
    riskPerTradePercent: "0.50",
    maximumPositionNotional: "100.00",
    singleSymbolExposurePercent: "10.00",
    maximumLeverage: null,
    compoundingEnabled: false,
    smallAccountMinimumContractMode: false,
    revision: 24,
    source: "PERSISTED",
    updatedAt: "2026-11-28T12:30:00Z",
    authority: {
      globalEnabled: false,
      explicit: true,
      source: "PERSISTED",
      needsReconfirmation: false,
      rules: {},
      effectiveRules: [],
    },
    ...overrides,
  };
}

function status(overrides = {}) {
  return {
    available: true,
    blockReasons: [],
    warningReasons: [],
    executionEntryAllowed: true,
    configurationRevision: 24,
    metrics: { metricsGeneratedAt: "2026-11-28T12:30:05Z" },
    generatedAt: "2026-11-28T12:30:05Z",
    provenance: {
      savedRevision: 24,
      savedGlobalEnabled: false,
      savedAuthorityState: "EXPLICIT_OFF",
      savedExplicit: true,
      runtimeAvailable: false,
      effectiveGlobalEnabled: null,
      effectiveRevision: null,
      effectiveRuleStates: null,
      executionAuthority: "UNKNOWN",
    },
    ...overrides,
  };
}

test("no configuration is reported as unknown without inventing defaults", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: null,
    status: null,
    displayState: "UNAVAILABLE",
  });
  assert.equal(vm.hasConfiguration, false);
  assert.equal(vm.savedGlobal.value, "UNKNOWN");
  assert.equal(vm.configuredCount, null);
  assert.equal(vm.unconfiguredCount, null);
  assert.deepEqual(vm.primaryRules.map((rule) => rule.state), [
    MM_MASTER_RULE_STATE.UNKNOWN,
    MM_MASTER_RULE_STATE.UNKNOWN,
    MM_MASTER_RULE_STATE.UNKNOWN,
    MM_MASTER_RULE_STATE.UNKNOWN,
  ]);
  assert.match(vm.explanation, /読み込めていない/);
  assert.doesNotMatch(vm.explanation, /有効です/);
});

test("quarantined rules are never part of the effective rule set", () => {
  const keys = MM_MASTER_RULES.map((rule) => rule.key);
  for (const quarantined of ["profitLock", "cooldowns", "recoveryMultipliers", "multiBot"]) {
    assert.equal(keys.includes(quarantined), false);
  }
});

test("master OFF disables rules but keeps saved per-rule values", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      authority: {
        globalEnabled: false,
        explicit: true,
        rules: { dailyLoss: true, maximumDrawdown: true },
        effectiveRules: [],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: false,
        savedAuthorityState: "EXPLICIT_OFF",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: false,
        effectiveRevision: 24,
        effectiveRuleStates: {},
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.savedGlobal.value, "OFF");
  assert.equal(vm.configuredCount, 2);
  assert.equal(vm.unconfiguredCount, MM_MASTER_RULES.length - 2);
  const daily = vm.primaryRules.find((rule) => rule.key === "dailyLoss");
  assert.equal(daily.state, MM_MASTER_RULE_STATE.NOT_APPLIED);
  assert.equal(daily.value, null);
  assert.match(vm.explanation, /Money ManagementはOFF/);
  assert.match(vm.explanation, /保存済みの個別設定は維持されています/);
});

test("master ON without saved rules reports no implicit restrictions", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: {},
        effectiveRules: [],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 24,
        effectiveRuleStates: {},
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.savedGlobal.value, "ON");
  assert.equal(vm.activeRuleCount, 0);
  assert.equal(vm.primaryRules[0].state, MM_MASTER_RULE_STATE.UNCONFIGURED);
  assert.match(vm.explanation, /適用可能なMMルールは設定されていません/);
});

test("saved rules that runtime has not applied are not called unconfigured", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: { dailyLoss: true },
        effectiveRules: [],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: null,
        effectiveRevision: null,
        effectiveRuleStates: {},
        executionAuthority: "UNKNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.savedGlobal.value, "ON");
  assert.equal(vm.configuredCount, 1);
  assert.equal(vm.activeRuleCount, 0);
  assert.equal(
    vm.primaryRules.find((rule) => rule.key === "dailyLoss").state,
    MM_MASTER_RULE_STATE.NOT_APPLIED,
  );
  assert.match(vm.explanation, /1件のMMルールが保存されています/);
  assert.match(vm.explanation, /EFFECTIVE \/ EXECUTEDはUNKNOWN/);
  assert.doesNotMatch(vm.explanation, /MMルールは設定されていません/);
});

test("ACTIVE requires the runtime EFFECTIVE authority, never SAVED alone", () => {
  const savedOnly = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: { dailyLoss: true },
        effectiveRules: ["dailyLoss"],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: false,
        effectiveGlobalEnabled: null,
        effectiveRevision: null,
        effectiveRuleStates: { dailyLoss: "UNKNOWN" },
        executionAuthority: "UNKNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(
    savedOnly.primaryRules.find((rule) => rule.key === "dailyLoss").state,
    MM_MASTER_RULE_STATE.NOT_APPLIED,
  );

  const confirmed = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: { dailyLoss: true },
        effectiveRules: ["dailyLoss"],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 24,
        effectiveRuleStates: { dailyLoss: "EFFECTIVE" },
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  const daily = confirmed.primaryRules.find((rule) => rule.key === "dailyLoss");
  assert.equal(daily.state, MM_MASTER_RULE_STATE.ACTIVE);
  assert.equal(daily.value, "3");
  assert.match(confirmed.explanation, /日次損失3%/);
});

test("a zero threshold is never ACTIVE even when the runtime reports EFFECTIVE", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      riskPerTradePercent: "0",
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: { riskPerTrade: true },
        effectiveRules: ["riskPerTrade"],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 24,
        effectiveRuleStates: { riskPerTrade: "EFFECTIVE" },
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  const rule = vm.primaryRules.find((entry) => entry.key === "riskPerTrade");
  assert.equal(rule.state, MM_MASTER_RULE_STATE.NOT_APPLIED);
  assert.notEqual(rule.state, MM_MASTER_RULE_STATE.ACTIVE);
});

test("runtime-not-connected separates saved configuration from effective state", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: { dailyLoss: true },
        effectiveRules: [],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: false,
        effectiveGlobalEnabled: null,
        effectiveRevision: null,
        effectiveRuleStates: null,
        executionAuthority: "UNKNOWN",
      },
    }),
    displayState: "STALE",
  });
  assert.equal(vm.runtimeConnected, false);
  assert.equal(vm.runtimeState, "UNKNOWN / NOT_CONNECTED");
  assert.equal(vm.effectiveRevision, null);
  assert.equal(vm.mmBlockStatus, "UNKNOWN");
  assert.equal(vm.warningStatus, "UNKNOWN");
  assert.match(vm.explanation, /Runtimeへの適用状態は確認できません/);
  assert.doesNotMatch(vm.explanation, /が有効です/);
});

test("saved and effective revision mismatch is surfaced explicitly", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      source: "PERSISTED",
      authority: {
        globalEnabled: true,
        explicit: true,
        rules: { dailyLoss: true },
        effectiveRules: ["dailyLoss"],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 23,
        effectiveRuleStates: { dailyLoss: "EFFECTIVE" },
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.revisionMismatch, true);
  assert.equal(vm.mismatch, true);
  assert.match(vm.explanation, /一致していません/);
});

test("MM block and warning are NONE only when current runtime confirms them", () => {
  const current = createMoneyManagementMasterStatusViewModel({
    configuration: configuration(),
    status: status({
      blockReasons: [],
      warningReasons: [],
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: false,
        savedAuthorityState: "EXPLICIT_OFF",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: false,
        effectiveRevision: 24,
        effectiveRuleStates: {},
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(current.mmBlockStatus, "NONE");
  assert.equal(current.warningStatus, "NONE");

  const stale = createMoneyManagementMasterStatusViewModel({
    configuration: configuration(),
    status: status({ blockReasons: [] }),
    displayState: "STALE",
  });
  assert.equal(stale.mmBlockStatus, "UNKNOWN");
  assert.equal(stale.warningStatus, "UNKNOWN");
});

test("unresolved saved authority never guesses ON or OFF", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    configuration: configuration({
      enabled: true,
      authority: {
        globalEnabled: true,
        explicit: false,
        source: "LEGACY_UNKNOWN",
        needsReconfirmation: true,
        rules: {},
        effectiveRules: [],
      },
    }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: null,
        savedAuthorityState: "UNKNOWN",
        savedExplicit: false,
        runtimeAvailable: false,
        effectiveGlobalEnabled: null,
        effectiveRevision: null,
        effectiveRuleStates: null,
        executionAuthority: "UNKNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.savedGlobal.value, "UNKNOWN");
  assert.match(vm.explanation, /再確認/);
});


test("shared contract exposes required fields and keeps SAVED, EFFECTIVE, and EXECUTED separate", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    accountContext: "NORMAL_TRADING",
    configuration: configuration({ enabled: true, authority: { globalEnabled: true, explicit: true, rules: { dailyLoss: true }, effectiveRules: [] } }),
    status: status({
      blockReasons: ["MAXIMUM_DRAWDOWN"],
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: false,
        effectiveRevision: 23,
        effectiveRuleStates: { dailyLoss: "NOT_APPLIED" },
        executionAuthority: "UNKNOWN",
        executionRevision: null,
      },
    }),
    displayState: "READY",
  });
  for (const key of [
    "accountContext", "masterControl", "configurationStatus", "savedAuthority",
    "effectiveAuthority", "executionAuthority", "runtimeStatus", "configuredRules",
    "effectiveRules", "capitalStatus", "blockingReasons", "autoExplanation",
    "revision", "freshness",
  ]) assert.equal(Object.hasOwn(vm, key), true, key);
  assert.equal(vm.accountContext, "NORMAL_TRADING");
  assert.equal(vm.masterControl, "ON");
  assert.equal(vm.configurationStatus, "SAVED");
  assert.equal(vm.savedAuthority, "EXPLICIT_ON");
  assert.equal(vm.effectiveAuthority, "DISABLED");
  assert.equal(vm.executionAuthority, "UNKNOWN");
  assert.deepEqual(vm.revision, { saved: 24, effective: 23, executed: null });
  assert.deepEqual(vm.blockingReasons, ["MAXIMUM_DRAWDOWN"]);
});

test("account context is explicit and never inferred from NORMAL configuration", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    accountContext: "PROP",
    configuration: null,
    status: null,
    displayState: "UNAVAILABLE",
    isProp: true,
  });
  assert.equal(vm.accountContext, "PROP");
  assert.equal(vm.masterControl, "UNKNOWN");
  assert.equal(vm.configurationStatus, "UNKNOWN");
  assert.equal(vm.effectiveAuthority, "UNKNOWN / NOT_CONNECTED");
  assert.equal(vm.executionAuthority, "UNKNOWN");
});

test("a client-side failure is never collapsed into NOT_CONNECTED", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    accountContext: "NORMAL_TRADING",
    configuration: configuration({ enabled: true }),
    status: status({
      available: false,
      clientSafeReason: "CLIENT_STALE",
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 24,
        effectiveRules: [],
        effectiveRuleStates: {},
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.effectiveAuthority, "UNAVAILABLE / CLIENT_STALE");
  assert.equal(vm.runtimeStatus, "UNAVAILABLE / CLIENT_STALE");
});

test("an evaluated runtime distinguishes FAULT from NOT_EVALUATED", () => {
  const fault = createMoneyManagementMasterStatusViewModel({
    accountContext: "NORMAL_TRADING",
    configuration: configuration({ enabled: true }),
    status: status({
      available: false,
      runtimeEvaluation: { state: "FAULT", reason: "METRICS_STALE" },
      provenance: { runtimeAvailable: false, effectiveGlobalEnabled: null },
    }),
    displayState: "READY",
  });
  assert.equal(fault.effectiveAuthority, "FAULT / METRICS_STALE");

  const notEvaluated = createMoneyManagementMasterStatusViewModel({
    accountContext: "NORMAL_TRADING",
    configuration: configuration({ enabled: true }),
    status: status({
      available: false,
      runtimeEvaluation: { state: "NOT_EVALUATED", reason: "MONEY_MANAGEMENT_NOT_RUNNING" },
      provenance: { runtimeAvailable: false, effectiveGlobalEnabled: null },
    }),
    displayState: "READY",
  });
  assert.equal(notEvaluated.effectiveAuthority, "NOT EVALUATED / MONEY_MANAGEMENT_NOT_RUNNING");
});

test("global ON with every individual rule OFF reads as no active restriction", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    accountContext: "NORMAL_TRADING",
    configuration: configuration({ enabled: true }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 24,
        effectiveRules: [],
        effectiveRuleStates: {},
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.effectiveAuthority, "ENABLED / NO ACTIVE RULES");
});

test("global ON with an effective rule still reads as ACTIVE", () => {
  const vm = createMoneyManagementMasterStatusViewModel({
    accountContext: "NORMAL_TRADING",
    configuration: configuration({ enabled: true }),
    status: status({
      provenance: {
        savedRevision: 24,
        savedGlobalEnabled: true,
        savedAuthorityState: "EXPLICIT_ON",
        savedExplicit: true,
        runtimeAvailable: true,
        effectiveGlobalEnabled: true,
        effectiveRevision: 24,
        effectiveRules: ["dailyLoss"],
        effectiveRuleStates: { dailyLoss: "EFFECTIVE" },
        executionAuthority: "KNOWN",
      },
    }),
    displayState: "READY",
  });
  assert.equal(vm.effectiveAuthority, "ACTIVE");
});
