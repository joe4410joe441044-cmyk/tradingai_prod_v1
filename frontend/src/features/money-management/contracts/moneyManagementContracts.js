import {
  compareDecimalStrings,
  isIntegralDecimalString,
  isStrictDecimalString,
} from "../utils/moneyManagementDecimal.js";
import { isValidUtcIsoTimestamp } from "../utils/moneyManagementTime.js";

// Editable Small Account / Minimum Contract fields. These mirror the exact
// camelCase keys of the authoritative backend configuration contract
// (backend/money_management/loss_http_api.py `_SMALL_ACCOUNT_FIELDS`).
export const MONEY_MANAGEMENT_SMALL_ACCOUNT_FIELDS = Object.freeze([
  "smallAccountMinimumContractMode",
  "smallAccountAllowedSymbol",
  "smallAccountMaxContracts",
  "smallAccountMaxRiskPercent",
  "smallAccountMaxAbsoluteRiskUsdt",
  "smallAccountMaxLeverage",
  "smallAccountRequireIsolated",
  "smallAccountRequireFlatBeforeEntry",
  "smallAccountRequireNoPending",
  "smallAccountRequireManualSelection",
]);

// Approved Small Account profile bounds. The frontend must not weaken these;
// the backend remains the write authority.
export const APPROVED_SMALL_ACCOUNT_PROFILE = Object.freeze({
  allowedSymbol: "XRPUSDTM",
  maxContracts: "1",
  maxRiskPercent: "2.0",
  maxAbsoluteRiskUsdt: "0.158",
  maxLeverage: "3",
});

const SMALL_ACCOUNT_REQUIREMENT_FIELDS = Object.freeze([
  "smallAccountRequireIsolated",
  "smallAccountRequireFlatBeforeEntry",
  "smallAccountRequireNoPending",
  "smallAccountRequireManualSelection",
]);

const SMALL_ACCOUNT_NUMERIC_RULES = Object.freeze({
  smallAccountMaxContracts: Object.freeze({
    integral: true,
    maximum: APPROVED_SMALL_ACCOUNT_PROFILE.maxContracts,
    code: "SMALL_ACCOUNT_MAX_CONTRACTS",
  }),
  smallAccountMaxRiskPercent: Object.freeze({
    integral: false,
    maximum: APPROVED_SMALL_ACCOUNT_PROFILE.maxRiskPercent,
    code: "SMALL_ACCOUNT_MAX_RISK_PERCENT",
  }),
  smallAccountMaxAbsoluteRiskUsdt: Object.freeze({
    integral: false,
    maximum: APPROVED_SMALL_ACCOUNT_PROFILE.maxAbsoluteRiskUsdt,
    code: "SMALL_ACCOUNT_MAX_ABSOLUTE_RISK_USDT",
  }),
  smallAccountMaxLeverage: Object.freeze({
    integral: true,
    maximum: APPROVED_SMALL_ACCOUNT_PROFILE.maxLeverage,
    code: "SMALL_ACCOUNT_MAX_LEVERAGE",
  }),
});

export const MONEY_MANAGEMENT_RISK_STATE = Object.freeze([
  "NORMAL",
  "CAUTION",
  "DEFENSIVE",
  "LOCKED",
  "RECOVERY_25",
  "RECOVERY_50",
  "UNKNOWN",
]);

export const MONEY_MANAGEMENT_RECOMMENDED_ACTION = Object.freeze([
  "CONTINUE",
  "REDUCE_RISK",
  "HOLD_NEW_ENTRIES",
  "BLOCK_EXECUTION",
  "UNKNOWN",
]);

export const MONEY_MANAGEMENT_LIFECYCLE_STATE = Object.freeze([
  "CREATED",
  "STARTING",
  "RUNNING",
  "STOPPING",
  "STOPPED",
  "FAILED",
  "RECOVERY_REQUIRED",
  "UNAVAILABLE",
  "UNKNOWN",
]);

export const MONEY_MANAGEMENT_METRICS_STATUS = Object.freeze([
  "AVAILABLE",
  "PARTIAL",
  "UNAVAILABLE",
  "STALE",
  "INCONSISTENT",
  "FAILED",
  "UNKNOWN",
]);

export const MONEY_MANAGEMENT_PROJECTION_STATUS = Object.freeze([
  "ALLOW",
  "BLOCK",
  "RECOVERY_REQUIRED",
  "UNKNOWN",
]);

export const MONEY_MANAGEMENT_OPEN_POSITION_STATE = Object.freeze([
  "FLAT",
  "OPEN",
  "LONG",
  "SHORT",
  "UNKNOWN",
]);

// Authoritative configuration provenance values accepted from the backend.
// PERSISTED is emitted when a saved profile has been loaded from disk.
export const MONEY_MANAGEMENT_CONFIGURATION_SOURCE = Object.freeze([
  "DEFAULT",
  "RUNTIME_OVERRIDE",
  "PERSISTED",
]);

const WARNING_REASONS = new Set([
  "DAILY_LOSS_WARNING",
  "WEEKLY_LOSS_WARNING",
  "MONTHLY_LOSS_WARNING",
  "DRAWDOWN_WARNING",
]);
const HOLD_REASONS = new Set([
  "MULTIPLE_LOSS_WARNINGS",
  "LOSS_LIMIT_DEFENSIVE_STATE",
]);
const BLOCK_REASONS = new Set([
  "DAILY_LOSS_BLOCK",
  "WEEKLY_LOSS_BLOCK",
  "MONTHLY_LOSS_BLOCK",
  "DRAWDOWN_BLOCK",
  "NEGATIVE_EQUITY",
  "DRAWDOWN_PERCENT_UNKNOWN",
  "CASH_FLOW_DETECTED",
  "INCOMPLETE_INPUT",
  "UNSAFE_STATE",
  "UNKNOWN_STATE",
  "TRADING_RUNTIME_METRICS_UNAVAILABLE",
]);
const DIAGNOSTIC_REASONS = new Set([
  "STARTING_EQUITY_ZERO",
  "HIGH_WATER_MARK_ZERO",
  "CASH_FLOW_PRESENT",
  "METRIC_UNAVAILABLE",
  "MONEY_MANAGEMENT_DISABLED",
  "MONEY_MANAGEMENT_NOT_REGISTERED",
  "MONEY_MANAGEMENT_UNAVAILABLE",
  "AUTHORITATIVE_METRICS_INCOMPLETE",
  "AUTHORITATIVE_EVALUATION_FAILED",
  "AUTHORITATIVE_EVALUATION_NOT_ESTABLISHED",
  "RUNTIME_MODE_AUTHORITY_UNAVAILABLE",
  "CASH_FLOW_AUTHORITY_UNAVAILABLE",
  "LIVE_MM_EQUITY_NOT_RECONCILED",
  "INTERNAL_STATE_UNAVAILABLE",
  "POSITION_STATE_UNAVAILABLE",
  "EXPOSURE_METRICS_INCOMPLETE",
  "RISK_UTILIZATION_UNAVAILABLE",
  "RISK_LIMIT_UNAVAILABLE",
  "CURRENT_POSITION_RISK_UNAVAILABLE",
  "RESERVED_RISK_UNAVAILABLE",
  "POSITION_SIZE_INPUT_INCOMPLETE",
]);

export class MoneyManagementContractError extends TypeError {
  constructor(reason) {
    super("Money Management response is invalid.");
    this.name = "MoneyManagementContractError";
    this.reason = reason;
  }
}

function object(value, field) {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new MoneyManagementContractError(`${field} must be an object`);
  }
  return value;
}

function bool(value, field) {
  if (typeof value !== "boolean") {
    throw new MoneyManagementContractError(`${field} must be boolean`);
  }
  return value;
}

function text(value, field, nullable = false) {
  if (value === null && nullable) return null;
  if (typeof value !== "string" || value.length === 0) {
    throw new MoneyManagementContractError(`${field} must be text`);
  }
  return value;
}

function positiveInteger(value, field, nullable = false) {
  if (value === null && nullable) return null;
  if (!Number.isInteger(value) || value < 1) {
    throw new MoneyManagementContractError(
      `${field} must be a positive integer`,
    );
  }
  return value;
}

function nullableCount(value, field) {
  if (value === null) return null;
  if (!Number.isInteger(value) || value < 0) {
    throw new MoneyManagementContractError(`${field} must be a count`);
  }
  return value;
}

function decimal(value, field, nullable = false) {
  if (value === null && nullable) return null;
  if (!isStrictDecimalString(value)) {
    throw new MoneyManagementContractError(
      `${field} must be a decimal string`,
    );
  }
  return value;
}

function optionalSmallAccountDecimal(value, field) {
  if (value === null || value === undefined) return null;
  return decimal(value, field);
}

function smallAccountSymbol(value, field) {
  if (value === null || value === undefined) {
    return APPROVED_SMALL_ACCOUNT_PROFILE.allowedSymbol;
  }
  return text(value, field);
}

function smallAccountBoolean(value, field, fallback) {
  if (value === null || value === undefined) return fallback;
  return bool(value, field);
}

function utcTimestamp(value, field, nullable = false) {
  if (value === null && nullable) return null;
  if (!isValidUtcIsoTimestamp(value)) {
    throw new MoneyManagementContractError(
      `${field} must be a UTC timestamp`,
    );
  }
  return value;
}

function enumValue(value, allowed, field, diagnostics) {
  if (typeof value === "string" && allowed.includes(value)) {
    return value;
  }
  diagnostics.push(`UNKNOWN_${field.replace(/([a-z])([A-Z])/g, "$1_$2").toUpperCase()}`);
  return "UNKNOWN";
}

function reasons(value, allowed, field, diagnostics) {
  if (!Array.isArray(value)) {
    throw new MoneyManagementContractError(`${field} must be an array`);
  }
  return Object.freeze(
    value.map((item) => {
      if (typeof item !== "string" || item.length === 0) {
        throw new MoneyManagementContractError(
          `${field} entries must be text`,
        );
      }
      if (!allowed.has(item)) {
        diagnostics.push(`UNKNOWN_${field.toUpperCase()}`);
        return "UNKNOWN";
      }
      return item;
    }),
  );
}

export function normalizeMoneyManagementMetrics(raw) {
  if (raw === null) return null;
  const value = object(raw, "metrics");
  const diagnostics = [];
  const status = enumValue(
    value.status,
    MONEY_MANAGEMENT_METRICS_STATUS,
    "metricsStatus",
    diagnostics,
  );
  return Object.freeze({
    status,
    equity: decimal(value.equity, "metrics.equity", true),
    availableCapital: decimal(
      value.availableCapital,
      "metrics.availableCapital",
      true,
    ),
    peakEquity: decimal(value.peakEquity, "metrics.peakEquity", true),
    drawdownAmount: decimal(
      value.drawdownAmount,
      "metrics.drawdownAmount",
      true,
    ),
    drawdownPercent: decimal(
      value.drawdownPercent,
      "metrics.drawdownPercent",
      true,
    ),
    dailyPnl: decimal(value.dailyPnl, "metrics.dailyPnl", true),
    weeklyPnl: decimal(value.weeklyPnl, "metrics.weeklyPnl", true),
    monthlyPnl: decimal(value.monthlyPnl, "metrics.monthlyPnl", true),
    dailyTradeCount: nullableCount(
      value.dailyTradeCount,
      "metrics.dailyTradeCount",
    ),
    weeklyTradeCount: nullableCount(
      value.weeklyTradeCount,
      "metrics.weeklyTradeCount",
    ),
    monthlyTradeCount: nullableCount(
      value.monthlyTradeCount,
      "metrics.monthlyTradeCount",
    ),
    openExposure: decimal(
      value.openExposure,
      "metrics.openExposure",
      true,
    ),
    exposureLimit: decimal(
      value.exposureLimit,
      "metrics.exposureLimit",
      true,
    ),
    exposureUtilization: decimal(
      value.exposureUtilization,
      "metrics.exposureUtilization",
      true,
    ),
    openPositionState: enumValue(
      value.openPositionState,
      MONEY_MANAGEMENT_OPEN_POSITION_STATE,
      "openPositionState",
      diagnostics,
    ),
    riskUtilization: decimal(
      value.riskUtilization,
      "metrics.riskUtilization",
      true,
    ),
    riskLimitAmount: decimal(value.riskLimitAmount, "metrics.riskLimitAmount", true),
    currentRiskAmount: decimal(value.currentRiskAmount, "metrics.currentRiskAmount", true),
    reservedRiskAmount: decimal(value.reservedRiskAmount, "metrics.reservedRiskAmount", true),
    riskBudgetRemaining: decimal(value.riskBudgetRemaining, "metrics.riskBudgetRemaining", true),
    recommendedPositionNotional: decimal(
      value.recommendedPositionNotional,
      "metrics.recommendedPositionNotional",
      true,
    ),
    recommendedPositionQuantity: decimal(
      value.recommendedPositionQuantity,
      "metrics.recommendedPositionQuantity",
      true,
    ),
    metricsGeneratedAt: utcTimestamp(
      value.metricsGeneratedAt,
      "metrics.metricsGeneratedAt",
      true,
    ),
    diagnostics: Object.freeze(diagnostics),
  });
}

export const MONEY_MANAGEMENT_EFFECTIVE_RULES = Object.freeze([
  "dailyLoss",
  "weeklyLoss",
  "monthlyLoss",
  "maximumDrawdown",
  "riskPerTrade",
  "totalExposure",
  "singleSymbolExposure",
  "maximumPositionNotional",
  "maximumLeverage",
  "compounding",
  "smallAccount",
]);

export const MONEY_MANAGEMENT_QUARANTINED_RULES = Object.freeze([
  "profitLock",
  "cooldowns",
  "recoveryMultipliers",
  "multiBot",
]);

const AUTHORITY_SOURCES = Object.freeze([
  "PERSISTED",
  "LEGACY_UNKNOWN",
  "UNSET",
  "CORRUPT",
  "RUNTIME_ONLY",
]);

function normalizeMoneyManagementAuthority(raw) {
  if (raw === null || raw === undefined) return null;
  const value = object(raw, "configuration.authority");
  const rules = object(value.rules, "configuration.authority.rules");
  const normalizedRules = {};
  for (const key of [
    ...MONEY_MANAGEMENT_EFFECTIVE_RULES,
    ...MONEY_MANAGEMENT_QUARANTINED_RULES,
  ]) {
    normalizedRules[key] = rules[key] === true;
  }
  const ruleStates = {};
  if (value.ruleStates && typeof value.ruleStates === "object") {
    for (const key of Object.keys(normalizedRules)) {
      ruleStates[key] =
        typeof value.ruleStates[key] === "string"
          ? value.ruleStates[key]
          : "UNKNOWN";
    }
  }
  return Object.freeze({
    schemaVersion: text(
      value.schemaVersion,
      "configuration.authority.schemaVersion",
    ),
    globalEnabled: bool(
      value.globalEnabled,
      "configuration.authority.globalEnabled",
    ),
    explicit: bool(value.explicit, "configuration.authority.explicit"),
    source: AUTHORITY_SOURCES.includes(value.source)
      ? value.source
      : "UNKNOWN",
    needsReconfirmation: bool(
      value.needsReconfirmation,
      "configuration.authority.needsReconfirmation",
    ),
    rules: Object.freeze(normalizedRules),
    ruleStates: Object.freeze(ruleStates),
    effectiveRules: Object.freeze(
      Array.isArray(value.effectiveRules)
        ? value.effectiveRules.filter((key) => typeof key === "string")
        : [],
    ),
    quarantinedRules: Object.freeze(
      Array.isArray(value.quarantinedRules)
        ? value.quarantinedRules.filter((key) => typeof key === "string")
        : MONEY_MANAGEMENT_QUARANTINED_RULES,
    ),
  });
}

export function normalizeMoneyManagementConfiguration(raw) {
  const value = object(raw, "configuration");
  const source = text(value.source, "configuration.source");
  if (!MONEY_MANAGEMENT_CONFIGURATION_SOURCE.includes(source)) {
    throw new MoneyManagementContractError(
      "configuration.source is invalid",
    );
  }
  return Object.freeze({
    available: bool(value.available, "configuration.available"),
    enabled: bool(value.enabled, "configuration.enabled"),
    dailyWarningPercent: decimal(
      value.dailyWarningPercent,
      "configuration.dailyWarningPercent",
    ),
    dailyBlockPercent: decimal(
      value.dailyBlockPercent,
      "configuration.dailyBlockPercent",
    ),
    weeklyWarningPercent: decimal(
      value.weeklyWarningPercent,
      "configuration.weeklyWarningPercent",
    ),
    weeklyBlockPercent: decimal(
      value.weeklyBlockPercent,
      "configuration.weeklyBlockPercent",
    ),
    monthlyWarningPercent: decimal(
      value.monthlyWarningPercent,
      "configuration.monthlyWarningPercent",
    ),
    monthlyBlockPercent: decimal(
      value.monthlyBlockPercent,
      "configuration.monthlyBlockPercent",
    ),
    maximumDrawdownPercent: decimal(
      value.maximumDrawdownPercent,
      "configuration.maximumDrawdownPercent",
    ),
    totalExposurePercent: decimal(
      value.totalExposurePercent,
      "configuration.totalExposurePercent",
    ),
    riskPerTradePercent: decimal(
      value.riskPerTradePercent,
      "configuration.riskPerTradePercent",
    ),
    maximumPositionNotional: decimal(
      value.maximumPositionNotional,
      "configuration.maximumPositionNotional",
    ),
    singleSymbolExposurePercent: decimal(
      value.singleSymbolExposurePercent,
      "configuration.singleSymbolExposurePercent",
    ),
    maximumLeverage: value.maximumLeverage == null
      ? null
      : decimal(value.maximumLeverage, "configuration.maximumLeverage"),
    compoundingEnabled: bool(
      value.compoundingEnabled,
      "configuration.compoundingEnabled",
    ),
    smallAccountMinimumContractMode: smallAccountBoolean(
      value.smallAccountMinimumContractMode,
      "configuration.smallAccountMinimumContractMode",
      false,
    ),
    smallAccountAllowedSymbol: smallAccountSymbol(
      value.smallAccountAllowedSymbol,
      "configuration.smallAccountAllowedSymbol",
    ),
    smallAccountMaxContracts: optionalSmallAccountDecimal(
      value.smallAccountMaxContracts,
      "configuration.smallAccountMaxContracts",
    ),
    smallAccountMaxRiskPercent: optionalSmallAccountDecimal(
      value.smallAccountMaxRiskPercent,
      "configuration.smallAccountMaxRiskPercent",
    ),
    smallAccountMaxAbsoluteRiskUsdt: optionalSmallAccountDecimal(
      value.smallAccountMaxAbsoluteRiskUsdt,
      "configuration.smallAccountMaxAbsoluteRiskUsdt",
    ),
    smallAccountMaxLeverage: optionalSmallAccountDecimal(
      value.smallAccountMaxLeverage,
      "configuration.smallAccountMaxLeverage",
    ),
    smallAccountRequireIsolated: smallAccountBoolean(
      value.smallAccountRequireIsolated,
      "configuration.smallAccountRequireIsolated",
      true,
    ),
    smallAccountRequireFlatBeforeEntry: smallAccountBoolean(
      value.smallAccountRequireFlatBeforeEntry,
      "configuration.smallAccountRequireFlatBeforeEntry",
      true,
    ),
    smallAccountRequireNoPending: smallAccountBoolean(
      value.smallAccountRequireNoPending,
      "configuration.smallAccountRequireNoPending",
      true,
    ),
    smallAccountRequireManualSelection: smallAccountBoolean(
      value.smallAccountRequireManualSelection,
      "configuration.smallAccountRequireManualSelection",
      true,
    ),
    slippageReservePercent: value.slippageReservePercent === null
      || value.slippageReservePercent === undefined
      ? null
      : decimal(value.slippageReservePercent, "configuration.slippageReservePercent"),
    authority: normalizeMoneyManagementAuthority(value.authority),
    revision: positiveInteger(
      value.revision,
      "configuration.revision",
    ),
    source,
    updatedAt: utcTimestamp(
      value.updatedAt,
      "configuration.updatedAt",
    ),
  });
}

export function normalizeMoneyManagementStatus(raw) {
  const value = object(raw, "status");
  const diagnostics = [];
  const available = bool(value.available, "status.available");
  const enabled = bool(value.enabled, "status.enabled");
  const lifecycleState = enumValue(
    value.lifecycleState,
    MONEY_MANAGEMENT_LIFECYCLE_STATE,
    "lifecycleState",
    diagnostics,
  );
  const riskState = enumValue(
    value.riskState,
    MONEY_MANAGEMENT_RISK_STATE,
    "riskState",
    diagnostics,
  );
  const recommendedAction = enumValue(
    value.recommendedAction,
    MONEY_MANAGEMENT_RECOMMENDED_ACTION,
    "recommendedAction",
    diagnostics,
  );
  const metricsStatus = enumValue(
    value.metricsStatus,
    MONEY_MANAGEMENT_METRICS_STATUS,
    "metricsStatus",
    diagnostics,
  );
  const capitalAuthorityStatus = enumValue(
    value.capitalAuthorityStatus ?? "UNAVAILABLE",
    MONEY_MANAGEMENT_METRICS_STATUS,
    "capitalAuthorityStatus",
    diagnostics,
  );
  const runtimeTradingMetricsStatus = enumValue(
    value.runtimeTradingMetricsStatus ?? value.metricsStatus,
    MONEY_MANAGEMENT_METRICS_STATUS,
    "runtimeTradingMetricsStatus",
    diagnostics,
  );
  const projectionStatus = enumValue(
    value.projectionStatus,
    MONEY_MANAGEMENT_PROJECTION_STATUS,
    "projectionStatus",
    diagnostics,
  );
  const revision = positiveInteger(value.revision, "status.revision", true);
  const sequence = positiveInteger(value.sequence, "status.sequence", true);
  if ((revision === null) !== (sequence === null)) {
    diagnostics.push("RUNTIME_REVISION_SEQUENCE_MISMATCH");
  }
  const metrics = normalizeMoneyManagementMetrics(value.metrics);
  if (metrics === null) {
    diagnostics.push("METRICS_MISSING");
  }
  if (metrics && metrics.status !== metricsStatus) {
    diagnostics.push("METRICS_STATUS_MISMATCH");
  }
  const configuration = normalizeMoneyManagementConfiguration(
    value.configuration,
  );
  const configurationRevision = positiveInteger(
    value.configurationRevision,
    "status.configurationRevision",
  );
  if (configuration.revision !== configurationRevision) {
    diagnostics.push("CONFIGURATION_REVISION_MISMATCH");
  }
  if (available && revision === null) {
    diagnostics.push("RUNTIME_REVISION_MISSING");
  }
  const normalizedDiagnostics = reasons(
    value.diagnosticReasons,
    DIAGNOSTIC_REASONS,
    "diagnosticReasons",
    diagnostics,
  );
  // SAVED / EFFECTIVE provenance and the Small Account authority are
  // read-only status projections produced by the backend. They are preserved
  // verbatim so read-only consumers (Dashboard) never re-derive or guess a
  // runtime state. Missing blocks stay null so the UI can show UNKNOWN.
  const asReadOnlyObject = (raw) => (
    raw && typeof raw === "object" && !Array.isArray(raw)
      ? Object.freeze({ ...raw })
      : null
  );
  const provenance = asReadOnlyObject(value.provenance);
  const smallAccountAuthority = asReadOnlyObject(value.smallAccountAuthority);
  return Object.freeze({
    schemaVersion: text(value.schemaVersion, "status.schemaVersion"),
    mode: ["PAPER", "LIVE"].includes(value.mode) ? value.mode : null,
    available,
    enabled,
    lifecycleState,
    riskState,
    recommendedAction,
    executionEntryAllowed: bool(
      value.executionEntryAllowed,
      "status.executionEntryAllowed",
    ),
    warningReasons: reasons(
      value.warningReasons,
      WARNING_REASONS,
      "warningReasons",
      diagnostics,
    ),
    holdReasons: reasons(
      value.holdReasons,
      HOLD_REASONS,
      "holdReasons",
      diagnostics,
    ),
    blockReasons: reasons(
      value.blockReasons,
      BLOCK_REASONS,
      "blockReasons",
      diagnostics,
    ),
    diagnosticReasons: Object.freeze([
      ...normalizedDiagnostics,
      ...diagnostics,
      ...(metrics?.diagnostics ?? []),
    ]),
    metricsStatus,
    capitalAuthorityStatus,
    runtimeTradingMetricsStatus,
    capitalEligibility: value.capitalEligibility
      ? Object.freeze({ ...object(value.capitalEligibility, "capitalEligibility") })
      : null,
    projectionStatus,
    recoveryRequired: bool(
      value.recoveryRequired,
      "status.recoveryRequired",
    ),
    safeReason: text(value.safeReason, "status.safeReason", true),
    generatedAt: utcTimestamp(value.generatedAt, "status.generatedAt"),
    revision,
    sequence,
    configurationRevision,
    metrics,
    configuration,
    provenance,
    smallAccountAuthority,
  });
}

export function createFailClosedMoneyManagementStatus(
  rawStatus = null,
  reason = "CLIENT_UNAVAILABLE",
) {
  return Object.freeze({
    ...(rawStatus ?? {}),
    available: false,
    riskState: "UNKNOWN",
    recommendedAction: "UNKNOWN",
    executionEntryAllowed: false,
    clientSafeReason: reason,
  });
}

export function createSafeMoneyManagementStatus(rawStatus, client = {}) {
  let unsafeReason = null;

  if (!rawStatus) {
    unsafeReason = "STATUS_MISSING";
  } else if (!rawStatus.available || !rawStatus.enabled) {
    unsafeReason = "BACKEND_UNAVAILABLE";
  } else if (rawStatus.lifecycleState !== "RUNNING") {
    unsafeReason = "LIFECYCLE_NOT_RUNNING";
  } else if (rawStatus.metricsStatus !== "AVAILABLE") {
    unsafeReason = "METRICS_NOT_AVAILABLE";
  } else if (rawStatus.riskState === "UNKNOWN") {
    unsafeReason = "RISK_STATE_UNKNOWN";
  } else if (rawStatus.projectionStatus === "UNKNOWN") {
    unsafeReason = "PROJECTION_UNKNOWN";
  } else if (
    rawStatus.riskState === "LOCKED" &&
    rawStatus.recommendedAction !== "BLOCK_EXECUTION"
  ) {
    unsafeReason = "PROJECTION_INCONSISTENT";
  } else if (
    rawStatus.executionEntryAllowed &&
    (rawStatus.projectionStatus !== "ALLOW" ||
      rawStatus.riskState === "LOCKED")
  ) {
    unsafeReason = "PROJECTION_INCONSISTENT";
  } else if (
    rawStatus.diagnosticReasons.some(
      (item) =>
        item.endsWith("_MISMATCH") ||
        item.startsWith("UNKNOWN_") ||
        item === "METRICS_MISSING" ||
        item === "RUNTIME_REVISION_MISSING",
    )
  ) {
    unsafeReason = "CONTRACT_INCONSISTENT";
  } else if (client.clientStale) {
    unsafeReason = "CLIENT_STALE";
  } else if (client.requestFailed) {
    unsafeReason = "REQUEST_FAILED";
  } else if (client.pollingState !== "RUNNING") {
    unsafeReason = "POLLING_NOT_RUNNING";
  } else if (client.configurationUpdating) {
    unsafeReason = "CONFIGURATION_UPDATING";
  } else if (client.recoveryRunning) {
    unsafeReason = "RECOVERY_RUNNING";
  } else if (client.manualRefreshing) {
    unsafeReason = "MANUAL_REFRESH_RUNNING";
  } else if (client.configurationConflict) {
    unsafeReason = "CONFIGURATION_CONFLICT";
  } else if (client.configurationInvalid) {
    unsafeReason = "CONFIGURATION_INVALID";
  } else if (client.configurationUnavailable) {
    unsafeReason = "CONFIGURATION_UNAVAILABLE";
  }

  return unsafeReason
    ? createFailClosedMoneyManagementStatus(rawStatus, unsafeReason)
    : Object.freeze({
        ...rawStatus,
        clientSafeReason: null,
      });
}

export function configurationDraftFromAuthoritative(configuration) {
  if (!configuration) return null;
  return Object.freeze({
    enabled: configuration.enabled,
    ...(configuration.authority?.explicit
      ? { rules: configuration.authority.rules }
      : {}),
    dailyWarningPercent: configuration.dailyWarningPercent,
    dailyBlockPercent: configuration.dailyBlockPercent,
    weeklyWarningPercent: configuration.weeklyWarningPercent,
    weeklyBlockPercent: configuration.weeklyBlockPercent,
    monthlyWarningPercent: configuration.monthlyWarningPercent,
    monthlyBlockPercent: configuration.monthlyBlockPercent,
    maximumDrawdownPercent: configuration.maximumDrawdownPercent,
    totalExposurePercent: configuration.totalExposurePercent,
    riskPerTradePercent: configuration.riskPerTradePercent,
    maximumPositionNotional: configuration.maximumPositionNotional,
    singleSymbolExposurePercent: configuration.singleSymbolExposurePercent,
    compoundingEnabled: configuration.compoundingEnabled,
    smallAccountMinimumContractMode:
      configuration.smallAccountMinimumContractMode === true,
    smallAccountAllowedSymbol:
      configuration.smallAccountAllowedSymbol
      ?? APPROVED_SMALL_ACCOUNT_PROFILE.allowedSymbol,
    smallAccountMaxContracts: configuration.smallAccountMaxContracts ?? null,
    smallAccountMaxRiskPercent: configuration.smallAccountMaxRiskPercent ?? null,
    smallAccountMaxAbsoluteRiskUsdt:
      configuration.smallAccountMaxAbsoluteRiskUsdt ?? null,
    smallAccountMaxLeverage: configuration.smallAccountMaxLeverage ?? null,
    smallAccountRequireIsolated:
      configuration.smallAccountRequireIsolated !== false,
    smallAccountRequireFlatBeforeEntry:
      configuration.smallAccountRequireFlatBeforeEntry !== false,
    smallAccountRequireNoPending:
      configuration.smallAccountRequireNoPending !== false,
    smallAccountRequireManualSelection:
      configuration.smallAccountRequireManualSelection !== false,
  });
}

const PERCENTAGE_FIELDS = Object.freeze([
  "dailyWarningPercent",
  "dailyBlockPercent",
  "weeklyWarningPercent",
  "weeklyBlockPercent",
  "monthlyWarningPercent",
  "monthlyBlockPercent",
  "maximumDrawdownPercent",
  "totalExposurePercent",
  "riskPerTradePercent",
  "singleSymbolExposurePercent",
]);

function validateSmallAccountDraft(draft, errors) {
  const mode = draft.smallAccountMinimumContractMode;
  if (mode !== undefined && typeof mode !== "boolean") {
    errors.smallAccountMinimumContractMode = "INVALID_BOOLEAN";
  }
  const enabled = mode === true;

  const symbol = draft.smallAccountAllowedSymbol;
  if (symbol === undefined || symbol === null) {
    if (enabled) errors.smallAccountAllowedSymbol = "INVALID_SYMBOL";
  } else if (typeof symbol !== "string" || symbol.trim().length === 0) {
    errors.smallAccountAllowedSymbol = "INVALID_SYMBOL";
  } else if (
    enabled
    && symbol.trim().toUpperCase()
      !== APPROVED_SMALL_ACCOUNT_PROFILE.allowedSymbol
  ) {
    errors.smallAccountAllowedSymbol = "UNSUPPORTED_SYMBOL";
  }

  for (const [field, rule] of Object.entries(SMALL_ACCOUNT_NUMERIC_RULES)) {
    const value = draft[field];
    const absent = value === undefined || value === null || value === "";
    if (absent) {
      // A stored-but-unconfigured value is preserved when the mode is off.
      if (enabled) errors[field] = rule.code;
      continue;
    }
    if (
      !isStrictDecimalString(value)
      || compareDecimalStrings(value, "0") <= 0
    ) {
      errors[field] = "INVALID_POSITIVE_DECIMAL";
      continue;
    }
    if (rule.integral && !isIntegralDecimalString(value)) {
      errors[field] = "INVALID_INTEGER";
      continue;
    }
    if (enabled && compareDecimalStrings(value, rule.maximum) > 0) {
      errors[field] = rule.code;
    }
  }

  for (const field of SMALL_ACCOUNT_REQUIREMENT_FIELDS) {
    const value = draft[field];
    if (value !== undefined && typeof value !== "boolean") {
      errors[field] = "INVALID_BOOLEAN";
    } else if (enabled && value !== true) {
      errors[field] = "SMALL_ACCOUNT_REQUIREMENT";
    }
  }
}

export function validateMoneyManagementConfigurationDraft(
  draft,
  expectedRevision,
) {
  const errors = {};
  if (!draft || typeof draft !== "object" || Array.isArray(draft)) {
    return Object.freeze({
      valid: false,
      errors: Object.freeze({ draft: "MISSING" }),
    });
  }
  if (typeof draft.enabled !== "boolean") {
    errors.enabled = "INVALID_BOOLEAN";
  }
  if (typeof draft.compoundingEnabled !== "boolean") {
    errors.compoundingEnabled = "INVALID_BOOLEAN";
  }
  if (draft.rules !== undefined) {
    if (!draft.rules || typeof draft.rules !== "object" || Array.isArray(draft.rules)) {
      errors.rules = "INVALID_OBJECT";
    } else {
      const allowedRules = new Set([
        ...MONEY_MANAGEMENT_EFFECTIVE_RULES,
        ...MONEY_MANAGEMENT_QUARANTINED_RULES,
      ]);
      for (const [key, value] of Object.entries(draft.rules)) {
        if (!allowedRules.has(key) || typeof value !== "boolean") {
          errors.rules = "INVALID_RULE_TOGGLE";
          break;
        }
      }
    }
  }
  for (const field of PERCENTAGE_FIELDS) {
    const maximum = ["totalExposurePercent", "singleSymbolExposurePercent"].includes(field) ? "500" : "100";
    if (!isStrictDecimalString(draft[field]) ||
        compareDecimalStrings(draft[field], "0") <= 0 ||
        compareDecimalStrings(draft[field], maximum) > 0) {
      errors[field] = "INVALID_PERCENTAGE";
    }
  }
  if (
    !errors.riskPerTradePercent &&
    compareDecimalStrings(draft.riskPerTradePercent, "5") > 0
  ) {
    errors.riskPerTradePercent = "RISK_PERCENT_EXCEEDS_MAXIMUM";
  }
  if (
    !isStrictDecimalString(draft.maximumPositionNotional) ||
    compareDecimalStrings(draft.maximumPositionNotional, "0") <= 0
  ) {
    errors.maximumPositionNotional = "INVALID_POSITIVE_DECIMAL";
  }
  for (const [warning, block] of [
    ["dailyWarningPercent", "dailyBlockPercent"],
    ["weeklyWarningPercent", "weeklyBlockPercent"],
    ["monthlyWarningPercent", "monthlyBlockPercent"],
  ]) {
    if (
      !errors[warning] &&
      !errors[block] &&
      compareDecimalStrings(draft[warning], draft[block]) >= 0
    ) {
      errors[warning] = "WARNING_MUST_BE_BELOW_BLOCK";
    }
  }
  if (
    !errors.dailyBlockPercent &&
    !errors.weeklyBlockPercent &&
    compareDecimalStrings(
      draft.dailyBlockPercent,
      draft.weeklyBlockPercent,
    ) >= 0
  ) {
    errors.dailyBlockPercent = "DAILY_BLOCK_MUST_BE_BELOW_WEEKLY";
  }
  if (
    !errors.weeklyBlockPercent &&
    !errors.monthlyBlockPercent &&
    compareDecimalStrings(
      draft.weeklyBlockPercent,
      draft.monthlyBlockPercent,
    ) > 0
  ) {
    errors.weeklyBlockPercent = "WEEKLY_BLOCK_EXCEEDS_MONTHLY";
  }
  if (
    !errors.monthlyBlockPercent &&
    !errors.maximumDrawdownPercent &&
    compareDecimalStrings(
      draft.monthlyBlockPercent,
      draft.maximumDrawdownPercent,
    ) >= 0
  ) {
    errors.monthlyBlockPercent = "MONTHLY_BLOCK_MUST_BE_BELOW_DRAWDOWN";
  }
  if (!errors.singleSymbolExposurePercent && !errors.totalExposurePercent &&
      compareDecimalStrings(draft.singleSymbolExposurePercent, draft.totalExposurePercent) > 0) {
    errors.singleSymbolExposurePercent = "SYMBOL_EXPOSURE_EXCEEDS_TOTAL";
  }
  validateSmallAccountDraft(draft, errors);
  if (!Number.isInteger(expectedRevision) || expectedRevision < 1) {
    errors.expectedRevision = "MISSING";
  }
  return Object.freeze({
    valid: Object.keys(errors).length === 0,
    errors: Object.freeze(errors),
  });
}

export function buildMoneyManagementConfigurationPayload(
  draft,
  expectedRevision,
) {
  const validation = validateMoneyManagementConfigurationDraft(
    draft,
    expectedRevision,
  );
  if (!validation.valid) {
    throw new MoneyManagementContractError(
      "configuration draft is invalid",
    );
  }
  return Object.freeze({
    enabled: draft.enabled,
    ...(draft.rules
      ? {
          rules: Object.freeze(
            Object.fromEntries(
              Object.entries(draft.rules).map(([key, value]) => [
                key,
                value === true,
              ]),
            ),
          ),
        }
      : {}),
    dailyWarningPercent: draft.dailyWarningPercent,
    dailyBlockPercent: draft.dailyBlockPercent,
    weeklyWarningPercent: draft.weeklyWarningPercent,
    weeklyBlockPercent: draft.weeklyBlockPercent,
    monthlyWarningPercent: draft.monthlyWarningPercent,
    monthlyBlockPercent: draft.monthlyBlockPercent,
    maximumDrawdownPercent: draft.maximumDrawdownPercent,
    totalExposurePercent: draft.totalExposurePercent,
    riskPerTradePercent: draft.riskPerTradePercent,
    maximumPositionNotional: draft.maximumPositionNotional,
    singleSymbolExposurePercent: draft.singleSymbolExposurePercent,
    compoundingEnabled: draft.compoundingEnabled,
    smallAccountMinimumContractMode:
      draft.smallAccountMinimumContractMode === true,
    smallAccountAllowedSymbol: draft.smallAccountAllowedSymbol,
    smallAccountRequireIsolated: draft.smallAccountRequireIsolated !== false,
    smallAccountRequireFlatBeforeEntry:
      draft.smallAccountRequireFlatBeforeEntry !== false,
    smallAccountRequireNoPending:
      draft.smallAccountRequireNoPending !== false,
    smallAccountRequireManualSelection:
      draft.smallAccountRequireManualSelection !== false,
    ...buildSmallAccountNumericPayload(draft),
    expectedRevision,
  });
}

function buildSmallAccountNumericPayload(draft) {
  const payload = {};
  for (const field of [
    "smallAccountMaxContracts",
    "smallAccountMaxRiskPercent",
    "smallAccountMaxAbsoluteRiskUsdt",
    "smallAccountMaxLeverage",
  ]) {
    const value = draft[field];
    // The backend rejects null for the required small-account decimals, so an
    // unconfigured (null) value is omitted and preserved server-side instead.
    if (value !== undefined && value !== null && value !== "") {
      payload[field] = value;
    }
  }
  return payload;
}

export function normalizeConfigurationUpdateResponse(raw) {
  const value = object(raw, "configuration update");
  return Object.freeze({
    applied: bool(value.applied, "update.applied"),
    reevaluated: bool(value.reevaluated, "update.reevaluated"),
    safeReason: text(value.safeReason, "update.safeReason"),
    configuration: normalizeMoneyManagementConfiguration(
      value.configuration,
    ),
    status: normalizeMoneyManagementStatus(value.status),
  });
}

export function normalizeRecoveryResponse(raw) {
  const value = object(raw, "recovery");
  const accepted = bool(value.accepted, "recovery.accepted");
  const recovered = bool(value.recovered, "recovery.recovered");
  const safeReason = text(value.safeReason, "recovery.safeReason");
  const outcome =
    safeReason === "ALREADY_EVALUATED"
      ? "ALREADY_EVALUATED"
      : recovered
        ? "RECOVERED"
        : accepted
          ? "NOT_RECOVERED"
          : "UNKNOWN";
  return Object.freeze({
    accepted,
    recovered,
    outcome,
    previousState: text(value.previousState, "recovery.previousState"),
    currentState: text(value.currentState, "recovery.currentState"),
    recommendedAction: text(
      value.recommendedAction,
      "recovery.recommendedAction",
    ),
    executionEntryAllowed: bool(
      value.executionEntryAllowed,
      "recovery.executionEntryAllowed",
    ),
    safeReason,
    generatedAt: utcTimestamp(
      value.generatedAt,
      "recovery.generatedAt",
    ),
    revision: positiveInteger(
      value.revision,
      "recovery.revision",
      true,
    ),
    sequence: positiveInteger(
      value.sequence,
      "recovery.sequence",
      true,
    ),
  });
}
