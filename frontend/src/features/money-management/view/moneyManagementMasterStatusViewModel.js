// Read-only presentation model for the V5.5 "MM MASTER CONTROL & CURRENT
// STATUS" panel.
//
// This model never invents a threshold, never infers an explicit ON/OFF and
// never promotes a SAVED value to ACTIVE. It only reclassifies the authority
// and provenance that the backend already exposes:
//
//   SAVED      configuration.enabled / configuration.authority
//   EFFECTIVE  status.provenance.effectiveRuleStates
//   EXECUTED   status.provenance.executionAuthority
//
// When a layer is unavailable the result is UNKNOWN instead of a guess.

import { formatMoneyManagementTime } from "./moneyManagementViewModel.js";

export const MM_MASTER_RULE_STATE = Object.freeze({
  ACTIVE: "ACTIVE",
  DISABLED: "DISABLED",
  UNCONFIGURED: "UNCONFIGURED",
  NOT_APPLIED: "NOT_APPLIED",
  UNKNOWN: "UNKNOWN",
});

export const MM_MASTER_RULE_STATE_LABEL = Object.freeze({
  [MM_MASTER_RULE_STATE.ACTIVE]: "ACTIVE（適用中）",
  [MM_MASTER_RULE_STATE.DISABLED]: "DISABLED（無効）",
  [MM_MASTER_RULE_STATE.UNCONFIGURED]: "UNCONFIGURED（未設定）",
  [MM_MASTER_RULE_STATE.NOT_APPLIED]: "NOT_APPLIED（未適用）",
  [MM_MASTER_RULE_STATE.UNKNOWN]: "UNKNOWN（不明）",
});

// Every rule that can actually act at runtime. Quarantined rules (profit lock,
// cooldowns, recovery multipliers, multi bot) are intentionally excluded: they
// have no runtime consumer and must never be presented as ACTIVE.
export const MM_MASTER_RULES = Object.freeze([
  Object.freeze({
    key: "dailyLoss",
    label: "Daily Loss",
    labelJa: "日次損失",
    valueKey: "dailyBlockPercent",
    unit: "%",
    primary: true,
  }),
  Object.freeze({
    key: "maximumDrawdown",
    label: "Maximum DD",
    labelJa: "最大DD",
    valueKey: "maximumDrawdownPercent",
    unit: "%",
    primary: true,
  }),
  Object.freeze({
    key: "monthlyLoss",
    label: "Monthly Loss",
    labelJa: "月次損失",
    valueKey: "monthlyBlockPercent",
    unit: "%",
    primary: true,
  }),
  Object.freeze({
    key: "riskPerTrade",
    label: "Loss per Trade",
    labelJa: "取引あたり損失",
    valueKey: "riskPerTradePercent",
    unit: "%",
    primary: true,
  }),
  Object.freeze({
    key: "weeklyLoss",
    label: "Weekly Loss",
    labelJa: "週次損失",
    valueKey: "weeklyBlockPercent",
    unit: "%",
    primary: false,
  }),
  Object.freeze({
    key: "totalExposure",
    label: "Total Exposure",
    labelJa: "総エクスポージャー",
    valueKey: "totalExposurePercent",
    unit: "%",
    primary: false,
  }),
  Object.freeze({
    key: "singleSymbolExposure",
    label: "Single Symbol Exposure",
    labelJa: "単一銘柄エクスポージャー",
    valueKey: "singleSymbolExposurePercent",
    unit: "%",
    primary: false,
  }),
  Object.freeze({
    key: "maximumPositionNotional",
    label: "Maximum Position Notional",
    labelJa: "最大ポジション額",
    valueKey: "maximumPositionNotional",
    unit: "USDT",
    primary: false,
  }),
  Object.freeze({
    key: "maximumLeverage",
    label: "Maximum Leverage",
    labelJa: "最大レバレッジ",
    valueKey: "maximumLeverage",
    unit: "x",
    primary: false,
  }),
  Object.freeze({
    key: "compounding",
    label: "Compounding",
    labelJa: "複利",
    valueKey: "compoundingEnabled",
    unit: null,
    primary: false,
  }),
  Object.freeze({
    key: "smallAccount",
    label: "Small Account",
    labelJa: "少額口座",
    valueKey: "smallAccountMinimumContractMode",
    unit: null,
    primary: false,
  }),
]);

const EFFECTIVE_RULE_COUNT = MM_MASTER_RULES.length;

const ACTIVE_RUNTIME_STATES = Object.freeze(new Set([
  "EFFECTIVE",
  "EVALUATED",
  "BLOCKED",
]));

const DECIMAL_RE = /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/;

function isKnownDecimal(value) {
  return typeof value === "string" && DECIMAL_RE.test(value);
}

function timeOrNull(value) {
  if (value === null || value === undefined) return null;
  const formatted = formatMoneyManagementTime(value);
  return formatted === "—" ? null : formatted;
}

function isZeroDecimal(value) {
  if (!isKnownDecimal(value)) return false;
  const number = Number(value);
  return Number.isFinite(number) && number === 0;
}

function savedRuleStates(configuration, provenance) {
  const authority = configuration?.authority ?? null;
  if (authority && authority.rules && typeof authority.rules === "object") {
    return authority.rules;
  }
  if (provenance && provenance.savedRuleStates && typeof provenance.savedRuleStates === "object") {
    return provenance.savedRuleStates;
  }
  return null;
}

export function formatMasterValue(rule, configuration) {
  const raw = configuration?.[rule.valueKey];
  if (rule.key === "compounding" || rule.key === "smallAccount") {
    if (raw === true) return "ON";
    if (raw === false) return "OFF";
    return null;
  }
  if (!isKnownDecimal(raw)) return null;
  return raw;
}

// Display-only trimming: "3.00" -> "3", "2.50" -> "2.5". Never changes the
// saved value, only the way an existing value is rendered in prose.
function proseValue(value) {
  if (!isKnownDecimal(value)) return value;
  if (!value.includes(".")) return value;
  return value.replace(/\.?0+$/, "");
}

function ruleValueLabel(rule, configuration) {
  const value = formatMasterValue(rule, configuration);
  if (value === null || value === "ON" || value === "OFF") return null;
  return `${proseValue(value)}${rule.unit ?? ""}`;
}

function activeRuleLabel(rule, configuration) {
  const value = ruleValueLabel(rule, configuration);
  if (value !== null) return `${rule.labelJa}${value}`;
  const raw = formatMasterValue(rule, configuration);
  if (raw === "ON") return rule.labelJa;
  return rule.labelJa;
}

function classifyRule({
  rule,
  configuration,
  savedRules,
  globalEnabled,
  needsReconfirmation,
  runtimeRuleStates,
}) {
  if (needsReconfirmation) return MM_MASTER_RULE_STATE.UNKNOWN;
  const savedOn = savedRules ? savedRules[rule.key] === true : false;
  const value = formatMasterValue(rule, configuration);
  const runtimeState = runtimeRuleStates?.[rule.key];

  // A zero threshold is never an active restriction. This is true regardless
  // of the saved switch or a previously-cached runtime observation.
  if (isZeroDecimal(value)) {
    return savedOn
      ? MM_MASTER_RULE_STATE.NOT_APPLIED
      : MM_MASTER_RULE_STATE.DISABLED;
  }

  if (globalEnabled === false) {
    // Master OFF disables every MM restriction while retaining the saved
    // per-rule values.
    return savedOn
      ? MM_MASTER_RULE_STATE.NOT_APPLIED
      : MM_MASTER_RULE_STATE.DISABLED;
  }

  if (globalEnabled !== true) return MM_MASTER_RULE_STATE.UNKNOWN;
  if (!savedOn) return MM_MASTER_RULE_STATE.UNCONFIGURED;

  // ACTIVE is only possible when the runtime EFFECTIVE authority confirms it.
  if (ACTIVE_RUNTIME_STATES.has(runtimeState)) {
    return MM_MASTER_RULE_STATE.ACTIVE;
  }
  if (runtimeState === "NOT_APPLIED") {
    return MM_MASTER_RULE_STATE.NOT_APPLIED;
  }
  if (runtimeState === "ENABLED") {
    // Saved + switched on, but the runtime is not connected / not applying it.
    return MM_MASTER_RULE_STATE.NOT_APPLIED;
  }
  // No runtime confirmation (ENABLED without runtime, missing provenance, ...).
  return MM_MASTER_RULE_STATE.NOT_APPLIED;
}

function resolveSavedGlobal({ configuration, provenance }) {
  const authority = configuration?.authority ?? null;
  const savedExplicit = provenance
    ? provenance.savedExplicit === true
    : authority?.explicit === true;
  const needsReconfirmation = provenance
    ? provenance.savedAuthorityState === "UNKNOWN"
      || provenance.savedAuthorityState === "UNSET"
      || provenance.savedAuthorityState === "CORRUPT"
    : authority?.needsReconfirmation === true;
  if (needsReconfirmation) {
    return Object.freeze({
      value: "UNKNOWN",
      savedState: provenance?.savedAuthorityState ?? "UNKNOWN",
      needsReconfirmation: true,
      explicit: false,
    });
  }
  let enabled = null;
  if (provenance && typeof provenance.savedGlobalEnabled === "boolean") {
    enabled = provenance.savedGlobalEnabled;
  } else if (authority && typeof authority.globalEnabled === "boolean" && savedExplicit) {
    enabled = authority.globalEnabled;
  } else if (typeof configuration?.enabled === "boolean" && savedExplicit) {
    enabled = configuration.enabled;
  }
  return Object.freeze({
    value: enabled === true ? "ON" : enabled === false ? "OFF" : "UNKNOWN",
    savedState:
      provenance?.savedAuthorityState
      ?? (savedExplicit ? (enabled ? "EXPLICIT_ON" : "EXPLICIT_OFF") : "UNKNOWN"),
    needsReconfirmation: false,
    explicit: savedExplicit,
  });
}

function resolveRuntimeConnection({ displayState, status, provenance }) {
  if (displayState !== "READY") return false;
  if (!status || status.available !== true) return false;
  return provenance?.runtimeAvailable === true;
}

function blockStatus({ runtimeConnected, status }) {
  if (!runtimeConnected) return "UNKNOWN";
  if (!Array.isArray(status?.blockReasons)) return "UNKNOWN";
  if (status.blockReasons.length > 0) {
    return `BLOCKED: ${status.blockReasons.join(", ")}`;
  }
  if (typeof status?.executionEntryAllowed !== "boolean") return "UNKNOWN";
  return "NONE";
}

function warningStatus({ runtimeConnected, status }) {
  if (!runtimeConnected) return "UNKNOWN";
  if (!Array.isArray(status?.warningReasons)) return "UNKNOWN";
  if (status.warningReasons.length > 0) return status.warningReasons.join(", ");
  return "NONE";
}

function runtimeStateLabel({ runtimeConnected, provenance, status }) {
  if (!runtimeConnected) {
    // A client-side failure (slow request, background tab) is not the same
    // condition as a runtime that is not connected. Never collapse both into
    // one "UNKNOWN / NOT_CONNECTED".
    const clientReason = status?.clientSafeReason;
    if (clientReason) return `UNAVAILABLE / ${clientReason}`;
    const evaluation = status?.runtimeEvaluation;
    if (evaluation?.state === "FAULT") {
      return `FAULT / ${evaluation.reason ?? "EVALUATION_FAULT"}`;
    }
    if (evaluation?.state === "NOT_EVALUATED") {
      return `NOT EVALUATED / ${evaluation.reason ?? "NOT_EVALUATED"}`;
    }
    return "UNKNOWN / NOT_CONNECTED";
  }
  if (provenance?.effectiveGlobalEnabled === false) return "DISABLED";
  if (provenance?.effectiveGlobalEnabled === true) {
    const rules = provenance?.effectiveRules;
    if (Array.isArray(rules) && rules.length === 0) {
      // Global ON with every individual rule OFF applies no MM restriction.
      return "ENABLED / NO ACTIVE RULES";
    }
    return "ACTIVE";
  }
  return "UNKNOWN";
}

function primaryRuleRows({ configuration, savedRules, savedGlobal, provenance }) {
  const runtimeRuleStates = provenance?.effectiveRuleStates ?? null;
  return MM_MASTER_RULES.filter((rule) => rule.primary).map((rule) => {
    const state = classifyRule({
      rule,
      configuration,
      savedRules,
      globalEnabled: savedGlobal.value === "ON"
        ? true
        : savedGlobal.value === "OFF"
          ? false
          : null,
      needsReconfirmation: savedGlobal.needsReconfirmation,
      runtimeRuleStates,
    });
    const rawValue = formatMasterValue(rule, configuration);
    return Object.freeze({
      key: rule.key,
      label: rule.label,
      labelJa: rule.labelJa,
      state,
      stateLabel: MM_MASTER_RULE_STATE_LABEL[state],
      value: state === MM_MASTER_RULE_STATE.ACTIVE
        && rawValue !== null
        && rawValue !== "ON"
        && rawValue !== "OFF"
        ? proseValue(rawValue)
        : null,
      unit: rule.unit,
      active: state === MM_MASTER_RULE_STATE.ACTIVE,
    });
  });
}

function summarizeRules({ configuration, savedRules, savedGlobal, provenance }) {
  const runtimeRuleStates = provenance?.effectiveRuleStates ?? null;
  const globalEnabled = savedGlobal.value === "ON"
    ? true
    : savedGlobal.value === "OFF"
      ? false
      : null;
  const states = MM_MASTER_RULES.map((rule) => ({
    rule,
    state: classifyRule({
      rule,
      configuration,
      savedRules,
      globalEnabled,
      needsReconfirmation: savedGlobal.needsReconfirmation,
      runtimeRuleStates,
    }),
  }));
  const activeRules = states
    .filter((entry) => entry.state === MM_MASTER_RULE_STATE.ACTIVE)
    .map((entry) => entry.rule);
  const otherActive = activeRules.filter((rule) => !rule.primary);
  return Object.freeze({
    states: Object.freeze(states),
    activeRules: Object.freeze(activeRules),
    activeCount: activeRules.length,
    otherActiveCount: otherActive.length,
  });
}

function countConfigured(savedRules) {
  if (!savedRules) return null;
  return MM_MASTER_RULES.reduce(
    (count, rule) => count + (savedRules[rule.key] === true ? 1 : 0),
    0,
  );
}

function hasRevisionMismatch({ provenance, savedRevision, effectiveRevision }) {
  const saved = provenance?.savedRevision ?? savedRevision;
  const effective = provenance?.effectiveRevision ?? effectiveRevision;
  if (!Number.isInteger(saved) || !Number.isInteger(effective)) return false;
  return saved !== effective;
}

function hasGlobalMismatch({ provenance, savedGlobal }) {
  if (savedGlobal.value === "UNKNOWN") return false;
  if (typeof provenance?.effectiveGlobalEnabled !== "boolean") return false;
  return provenance.effectiveGlobalEnabled !== (savedGlobal.value === "ON");
}

// Auto explanation. Every sentence is derived only from the saved authority,
// the runtime provenance and the effective rule states that actually exist.
// No threshold is invented and no runtime state is asserted when unknown.
export function buildMasterExplanation({
  savedGlobal,
  runtimeConnected,
  mismatch,
  ruleSummary,
  configuredCount = 0,
  configuration,
}) {
  if (!configuration) {
    return "MM設定を読み込めていないため、現在の適用状態を確認できません。";
  }
  if (savedGlobal.needsReconfirmation || savedGlobal.value === "UNKNOWN") {
    return "保存されたMoney ManagementのON/OFF設定を確認できません。設定を再確認してください。";
  }
  if (!runtimeConnected) {
    if (savedGlobal.value === "OFF") {
      return "保存設定ではNORMAL TRADINGのMoney ManagementはOFFです。"
        + "MM由来の取引制限は無効として保存されています。"
        + "設定は保存されていますが、現在のRuntimeへの適用状態は確認できません。";
    }
    return "保存設定ではNORMAL TRADINGのMoney ManagementはONです。"
      + "設定は保存されていますが、現在のRuntimeへの適用状態は確認できません。";
  }
  if (mismatch) {
    return "保存設定とRuntimeで適用中の設定が一致していません。"
      + "保存RevisionとEffective Revisionを確認してください。";
  }
  if (savedGlobal.value === "OFF") {
    return "現在、NORMAL TRADINGのMoney ManagementはOFFです。"
      + "MM由来の取引制限は無効です。保存済みの個別設定は維持されています。";
  }
  if (ruleSummary.activeCount === 0) {
    if (configuredCount > 0) {
      // Rules are saved but the runtime has not proven them applied. Never
      // describe saved rules as "not configured".
      return "現在、Money ManagementはONで、"
        + `${configuredCount}件のMMルールが保存されています。`
        + "ただしRuntimeで適用中であることは確認できていません。"
        + "SAVEDは保存済みですが、EFFECTIVE / EXECUTEDはUNKNOWNです。";
    }
    return "現在、Money ManagementはONですが、適用可能なMMルールは設定されていません。"
      + "MM由来の取引制限はありません。";
  }
  const labels = ruleSummary.activeRules
    .map((rule) => activeRuleLabel(rule, configuration))
    .filter((label) => typeof label === "string" && label.length > 0);
  let sentence = `現在、${labels.join("と")}が有効です。`;
  if (ruleSummary.otherActiveCount > 0) {
    sentence += "加えて、その他のMMルールも適用されています。";
  } else if (ruleSummary.activeCount < EFFECTIVE_RULE_COUNT) {
    sentence += "その他のMM制限は適用されていません。";
  }
  return sentence;
}

export function createMoneyManagementMasterStatusViewModel({
  configuration = null,
  status = null,
  displayState = "UNAVAILABLE",
  isProp = false,
  isReadOnlyPreview = false,
  accountContext = isProp ? "PROP" : "NORMAL_TRADING",
} = {}) {
  const provenance = status?.provenance ?? null;
  const savedGlobal = resolveSavedGlobal({ configuration, provenance });
  const savedRules = savedRuleStates(configuration, provenance);
  const configuredCount = countConfigured(savedRules);
  const runtimeConnected = resolveRuntimeConnection({ displayState, status, provenance });
  const savedRevision = provenance?.savedRevision
    ?? configuration?.revision
    ?? null;
  const effectiveRevision = provenance?.effectiveRevision ?? null;
  const revisionMismatch = hasRevisionMismatch({
    provenance,
    savedRevision,
    effectiveRevision,
  });
  const globalMismatch = hasGlobalMismatch({ provenance, savedGlobal });
  const mismatch = revisionMismatch || globalMismatch;
  const ruleSummary = summarizeRules({
    configuration,
    savedRules,
    savedGlobal,
    provenance,
  });
  const primaryRules = primaryRuleRows({
    configuration,
    savedRules,
    savedGlobal,
    provenance,
  });
  const lastSaved = provenance?.savedUpdatedAt
    ?? configuration?.updatedAt
    ?? null;
  const lastVerified = status?.metrics?.metricsGeneratedAt
    ?? status?.generatedAt
    ?? null;
  const explanation = buildMasterExplanation({
    savedGlobal,
    runtimeConnected,
    mismatch,
    ruleSummary,
    configuredCount,
    configuration,
  });

  const configuredRules = savedRules
    ? MM_MASTER_RULES.filter((rule) => savedRules[rule.key] === true).map((rule) => rule.key)
    : [];
  const effectiveRules = ruleSummary.states
    .filter((entry) => entry.state === MM_MASTER_RULE_STATE.ACTIVE)
    .map((entry) => entry.rule.key);
  const configurationStatus = configuration
    ? savedGlobal.value === "UNKNOWN" ? "UNKNOWN" : "SAVED"
    : "UNKNOWN";
  const capitalEligibility = status?.capitalEligibility ?? null;
  const capitalStatus = Object.freeze({
    authority: status?.capitalAuthorityStatus ?? "UNKNOWN",
    availableCapital: capitalEligibility?.availableCapital ?? null,
    capitalBasis: capitalEligibility?.capitalBasis ?? null,
    riskBudget: capitalEligibility?.riskBudget ?? null,
  });
  const blockingReasons = runtimeConnected && Array.isArray(status?.blockReasons)
    ? Object.freeze([...status.blockReasons])
    : Object.freeze([]);
  const revision = Object.freeze({
    saved: savedRevision,
    effective: effectiveRevision,
    executed: provenance?.executionRevision ?? null,
  });
  const freshness = Object.freeze({
    displayState,
    runtimeConnected,
    lastSaved,
    lastVerified: runtimeConnected ? lastVerified : null,
  });

  return Object.freeze({
    accountContext,
    masterControl: savedGlobal.value,
    configurationStatus,
    savedAuthority: savedGlobal.savedState,
    effectiveAuthority: runtimeStateLabel({ runtimeConnected, provenance, status }),
    executionAuthority: provenance?.executionAuthority ?? "UNKNOWN",
    runtimeStatus: runtimeStateLabel({ runtimeConnected, provenance, status }),
    configuredRules: Object.freeze(configuredRules),
    effectiveRules: Object.freeze(effectiveRules),
    capitalStatus,
    blockingReasons,
    autoExplanation: explanation,
    revision,
    freshness,
    isProp: isProp === true,
    isReadOnlyPreview: isReadOnlyPreview === true,
    hasConfiguration: Boolean(configuration),
    savedGlobal,
    configuredCount,
    unconfiguredCount: configuredCount === null
      ? null
      : EFFECTIVE_RULE_COUNT - configuredCount,
    savedRevision,
    effectiveRevision,
    lastSaved,
    lastSavedTime: timeOrNull(lastSaved),
    runtimeConnected,
    runtimeState: runtimeStateLabel({ runtimeConnected, provenance, status }),
    runtimeAvailable: provenance?.runtimeAvailable === true,
    executionRevision: provenance?.executionRevision ?? null,
    mmBlockStatus: blockStatus({ runtimeConnected, status }),
    warningStatus: warningStatus({ runtimeConnected, status }),
    lastVerified: runtimeConnected ? lastVerified : null,
    lastVerifiedTime: runtimeConnected ? timeOrNull(lastVerified) : null,
    revisionMismatch,
    globalMismatch,
    mismatch,
    primaryRules,
    ruleStates: ruleSummary.states,
    activeRuleCount: ruleSummary.activeCount,
    otherActiveRuleCount: ruleSummary.otherActiveCount,
    explanation,
  });
}
