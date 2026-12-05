// Read-only presentation models for the redesigned Money Management UI.
//
// These models never mutate authority. They only classify values that the
// backend already exposes into provenance / freshness / zone labels. When a
// value is not exposed, the classification is UNKNOWN instead of a guess.

export const MM_PROFILE = Object.freeze({
  NORMAL_TRADING: "NORMAL_TRADING",
  PROP_CHALLENGE: "PROP_CHALLENGE",
});

export const MM_PROFILE_LABEL = Object.freeze({
  [MM_PROFILE.NORMAL_TRADING]: "NORMAL TRADING",
  [MM_PROFILE.PROP_CHALLENGE]: "PROP CHALLENGE",
});

export const MM_ZONE = Object.freeze({
  SAFE: "SAFE_ZONE",
  CAUTION: "CAUTION_ZONE",
  DANGER: "DANGER_ZONE",
  TOO_STRICT: "SAFE_BUT_TOO_STRICT",
  UNKNOWN: "UNKNOWN",
});

export const MM_ZONE_LABEL = Object.freeze({
  [MM_ZONE.SAFE]: "SAFE（安全域）",
  [MM_ZONE.CAUTION]: "CAUTION（注意）",
  [MM_ZONE.DANGER]: "DANGER（危険）",
  [MM_ZONE.TOO_STRICT]: "TOO STRICT（過度に厳格）",
  [MM_ZONE.UNKNOWN]: "UNKNOWN（不明）",
});

export const MM_ZONE_TONE = Object.freeze({
  [MM_ZONE.SAFE]: "safe",
  [MM_ZONE.CAUTION]: "caution",
  [MM_ZONE.DANGER]: "danger",
  [MM_ZONE.TOO_STRICT]: "too-strict",
  [MM_ZONE.UNKNOWN]: "unknown",
});

export const MM_GAUGE_GROUP = Object.freeze({
  SETTING_SAFETY: "SETTING_SAFETY",
  LIMIT_UTILIZATION: "LIMIT_UTILIZATION",
  SURVIVAL_BUFFER: "SURVIVAL_BUFFER",
});

export const MM_FRESHNESS = Object.freeze({
  FRESH: "FRESH",
  STALE: "STALE",
  UNKNOWN: "UNKNOWN",
});

export const MM_DECISION_AUTHORITY = Object.freeze({
  CURRENT: "CURRENT_EVALUATION",
  LAST: "LAST_RECORDED",
  UNKNOWN: "UNKNOWN",
});

export const MM_PROVENANCE = Object.freeze({
  DEFAULT: "DEFAULT",
  CONFIGURED: "CONFIGURED",
  SAVED: "SAVED",
  EFFECTIVE: "EFFECTIVE",
  CURRENT_RUNTIME: "CURRENT_RUNTIME",
  LAST_DECISION: "PERSISTED_LAST_DECISION",
  EDITING_PREVIEW: "EDITING_PREVIEW",
  SAFETY_FIXED: "SAFETY_FIXED",
  NOT_CONNECTED: "NOT_CONNECTED",
  UNKNOWN: "UNKNOWN",
});

export const MM_PROVENANCE_LABEL = Object.freeze({
  [MM_PROVENANCE.DEFAULT]: "DEFAULT（初期値）",
  [MM_PROVENANCE.CONFIGURED]: "CONFIGURED（保存値 = 初期値相当）",
  [MM_PROVENANCE.SAVED]: "SAVED（明示保存値）",
  [MM_PROVENANCE.EFFECTIVE]: "EFFECTIVE（Runtime実効）",
  [MM_PROVENANCE.CURRENT_RUNTIME]: "CURRENT_RUNTIME（現在値）",
  [MM_PROVENANCE.LAST_DECISION]: "PERSISTED_LAST_DECISION（最終記録）",
  [MM_PROVENANCE.EDITING_PREVIEW]: "EDITING_PREVIEW（未保存）",
  [MM_PROVENANCE.SAFETY_FIXED]: "SAFETY_FIXED（コード固定）",
  [MM_PROVENANCE.NOT_CONNECTED]: "NOT_CONNECTED（未接続）",
  [MM_PROVENANCE.UNKNOWN]: "UNKNOWN（不明）",
});

// Defaults defined by backend/money_management/models.py and the default
// factory. Used only to distinguish "configured but equal to default" from an
// explicitly changed saved value. They are never applied to the runtime.
const DEFAULT_CONFIGURATION = Object.freeze({
  riskPerTradePercent: "0.50",
  maximumDrawdownPercent: "5",
  totalExposurePercent: "20",
  singleSymbolExposurePercent: "10",
  maximumPositionNotional: "100",
  maximumLeverage: "5",
  dailyWarningPercent: "1.00",
  dailyBlockPercent: "1.50",
  weeklyWarningPercent: "2.00",
  weeklyBlockPercent: "3.00",
  monthlyWarningPercent: "3.00",
  monthlyBlockPercent: "4.00",
  slippageReservePercent: "0.05",
  compoundingEnabled: false,
});

const PROP_PROVIDERS = Object.freeze(["HYROTRADER"]);
const PROP_CHALLENGES = Object.freeze([
  "CORE",
  "ONE_STEP",
  "TWO_STEP",
  "INSTANT",
]);
const PROP_PHASES = Object.freeze(["PHASE_1", "PHASE_2", "FUNDED"]);

const DECIMAL_RE = /^-?(?:0|[1-9]\d*)(?:\.\d+)?$/;

function decimalNumber(value) {
  if (typeof value !== "string" || !DECIMAL_RE.test(value)) return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function decimalText(value) {
  return typeof value === "string" && DECIMAL_RE.test(value) ? value : null;
}

function textValue(value) {
  return typeof value === "string" && value.length > 0 ? value : null;
}

function reasonList(status, key) {
  const list = status?.[key];
  return Array.isArray(list) ? list : [];
}

export function resolveFreshness(displayState, status) {
  if (!status) return MM_FRESHNESS.UNKNOWN;
  if (displayState === "READY") return MM_FRESHNESS.FRESH;
  if (displayState === "STALE" || displayState === "UPDATING") {
    return MM_FRESHNESS.STALE;
  }
  return MM_FRESHNESS.UNKNOWN;
}

export function resolveDecisionAuthority(displayState, status) {
  if (!status) return MM_DECISION_AUTHORITY.UNKNOWN;
  return displayState === "READY"
    ? MM_DECISION_AUTHORITY.CURRENT
    : MM_DECISION_AUTHORITY.LAST;
}

function zoneFromReasons(blockReasons, warningReasons, isCurrent) {
  if (blockReasons.length > 0) {
    return Object.freeze({
      zone: MM_ZONE.DANGER,
      reason: `Backend block reason: ${blockReasons[0]}`,
    });
  }
  if (warningReasons.length > 0) {
    return Object.freeze({
      zone: MM_ZONE.CAUTION,
      reason: `Backend warning reason: ${warningReasons[0]}`,
    });
  }
  if (isCurrent) {
    return Object.freeze({
      zone: MM_ZONE.SAFE,
      reason: "No backend warning/block reason for this limit.",
    });
  }
  return Object.freeze({
    zone: MM_ZONE.UNKNOWN,
    reason: "Current decision is not established; last recorded reasons only.",
  });
}

function zoneFromUtilization(utilizationPercent, isCurrent, label) {
  if (!isCurrent || utilizationPercent === null) {
    return Object.freeze({
      zone: MM_ZONE.UNKNOWN,
      reason: utilizationPercent === null
        ? `${label} is not exposed by the runtime.`
        : "Current decision is not established.",
    });
  }
  if (utilizationPercent >= 100) {
    return Object.freeze({
      zone: MM_ZONE.DANGER,
      reason: `${label} reaches or exceeds 100% of the configured limit.`,
    });
  }
  if (utilizationPercent >= 80) {
    return Object.freeze({
      zone: MM_ZONE.CAUTION,
      reason: `${label} is at ${utilizationPercent.toFixed(2)}% of the configured limit (presentation band 80-100%).`,
    });
  }
  return Object.freeze({
    zone: MM_ZONE.SAFE,
    reason: `${label} is at ${utilizationPercent.toFixed(2)}% of the configured limit.`,
  });
}

function remainingBudgetZone(remaining, limit, isCurrent) {
  if (!isCurrent || remaining === null || limit === null || limit <= 0) {
    return Object.freeze({
      zone: MM_ZONE.UNKNOWN,
      reason: "Remaining risk budget ratio is not exposed.",
    });
  }
  const ratio = (remaining / limit) * 100;
  if (ratio <= 0) {
    return Object.freeze({
      zone: MM_ZONE.DANGER,
      reason: "No remaining risk budget is available.",
    });
  }
  if (ratio < 20) {
    return Object.freeze({
      zone: MM_ZONE.CAUTION,
      reason: `Remaining risk budget is ${ratio.toFixed(2)}% of the risk limit.`,
    });
  }
  return Object.freeze({
    zone: MM_ZONE.SAFE,
    reason: `Remaining risk budget is ${ratio.toFixed(2)}% of the risk limit.`,
  });
}

function gauge({
  id,
  label,
  labelJa,
  group,
  unit = null,
  configured = null,
  effective = null,
  current = null,
  limit = null,
  buffer = null,
  zone,
  source,
  freshness,
  evaluatedAt = null,
  note = null,
}) {
  return Object.freeze({
    id,
    label,
    labelJa,
    group,
    unit,
    configured,
    effective,
    current,
    limit,
    buffer,
    zone: zone.zone,
    zoneTone: MM_ZONE_TONE[zone.zone],
    zoneLabel: MM_ZONE_LABEL[zone.zone],
    zoneReason: zone.reason,
    source,
    freshness,
    evaluatedAt,
    note,
  });
}

function utilizationOf(current, limit) {
  const currentNumber = decimalNumber(current);
  const limitNumber = decimalNumber(limit);
  if (currentNumber === null || limitNumber === null || limitNumber <= 0) {
    return null;
  }
  return (currentNumber / limitNumber) * 100;
}

function bufferOf(limit, current) {
  const limitNumber = decimalNumber(limit);
  const currentNumber = decimalNumber(current);
  if (limitNumber === null || currentNumber === null) return null;
  return (limitNumber - currentNumber).toFixed(2);
}

function configuredOrNull(configuration, key) {
  return decimalText(configuration?.[key]);
}

export function createRiskGaugeViewModel({
  status = null,
  configuration = null,
  displayState = "UNAVAILABLE",
  profile = MM_PROFILE.NORMAL_TRADING,
} = {}) {
  const isCurrent = displayState === "READY";
  const freshness = resolveFreshness(displayState, status);
  const decisionAuthority = resolveDecisionAuthority(displayState, status);
  const evaluatedAt = textValue(status?.metrics?.metricsGeneratedAt)
    ?? textValue(status?.generatedAt);
  const metrics = status?.metrics ?? {};
  const capital = status?.capitalEligibility ?? {};
  const blockReasons = reasonList(status, "blockReasons");
  const warningReasons = reasonList(status, "warningReasons");
  const configurationSource = textValue(configuration?.source) ?? "UNKNOWN";

  const maximumDrawdown = configuredOrNull(configuration, "maximumDrawdownPercent");
  const drawdownCurrent = decimalText(metrics.drawdownPercent);
  const drawdownUtilization = utilizationOf(drawdownCurrent, maximumDrawdown);
  const drawdownZone = zoneFromUtilization(
    drawdownUtilization,
    isCurrent,
    "Drawdown",
  );

  const riskUtilization = decimalText(metrics.riskUtilization);
  const riskPerTradeZone = zoneFromUtilization(
    decimalNumber(riskUtilization),
    isCurrent,
    "Risk utilization",
  );

  const exposureUtilization = decimalText(metrics.exposureUtilization);
  const exposureZone = zoneFromUtilization(
    decimalNumber(exposureUtilization),
    isCurrent,
    "Exposure utilization",
  );

  const dailyZone = zoneFromReasons(
    blockReasons.filter((reason) => reason === "DAILY_LOSS_BLOCK"),
    warningReasons.filter((reason) => reason === "DAILY_LOSS_WARNING"),
    isCurrent,
  );
  const weeklyZone = zoneFromReasons(
    blockReasons.filter((reason) => reason === "WEEKLY_LOSS_BLOCK"),
    warningReasons.filter((reason) => reason === "WEEKLY_LOSS_WARNING"),
    isCurrent,
  );
  const monthlyZone = zoneFromReasons(
    blockReasons.filter((reason) => reason === "MONTHLY_LOSS_BLOCK"),
    warningReasons.filter((reason) => reason === "MONTHLY_LOSS_WARNING"),
    isCurrent,
  );

  const drawdownReasonZone = zoneFromReasons(
    blockReasons.filter((reason) => (
      reason === "MAX_DRAWDOWN_BLOCK" || reason === "DRAWDOWN_BLOCK"
    )),
    warningReasons.filter((reason) => reason === "DRAWDOWN_WARNING"),
    isCurrent,
  );
  const resolvedDrawdownZone = drawdownReasonZone.zone === MM_ZONE.UNKNOWN
    ? drawdownZone
    : drawdownReasonZone;

  const riskBudgetRemaining = decimalText(metrics.riskBudgetRemaining)
    ?? decimalText(capital.riskBudget);
  const riskLimitAmount = decimalText(metrics.riskLimitAmount)
    ?? decimalText(capital.riskBudget);
  const remainingBudget = remainingBudgetZone(
    decimalNumber(riskBudgetRemaining),
    decimalNumber(riskLimitAmount),
    isCurrent,
  );

  const riskState = isCurrent ? status?.riskState ?? "UNKNOWN" : "UNKNOWN";
  let survivalZone;
  if (resolvedDrawdownZone.zone === MM_ZONE.DANGER) {
    survivalZone = resolvedDrawdownZone;
  } else if (riskState === "LOCKED") {
    survivalZone = Object.freeze({
      zone: MM_ZONE.DANGER,
      reason: "Runtime risk state is LOCKED.",
    });
  } else if (riskState === "DEFENSIVE") {
    survivalZone = Object.freeze({
      zone: MM_ZONE.CAUTION,
      reason: "Runtime risk state is DEFENSIVE (new entries held).",
    });
  } else if (riskState === "CAUTION") {
    survivalZone = Object.freeze({
      zone: MM_ZONE.CAUTION,
      reason: "Runtime risk state is CAUTION.",
    });
  } else if (riskState === "NORMAL" && remainingBudget.zone === MM_ZONE.SAFE) {
    survivalZone = Object.freeze({
      zone: MM_ZONE.SAFE,
      reason: "Risk state NORMAL with remaining survival buffer.",
    });
  } else if (riskState === "NORMAL") {
    survivalZone = Object.freeze({
      zone: MM_ZONE.CAUTION,
      reason: "Risk state NORMAL but survival buffer is limited or unknown.",
    });
  } else {
    survivalZone = Object.freeze({
      zone: MM_ZONE.UNKNOWN,
      reason: "Current risk state / survival buffer is not established.",
    });
  }

  const recommendedQuantity = decimalText(metrics.recommendedPositionQuantity);
  const riskPolicyTooStrict = isCurrent
    && riskState === "NORMAL"
    && blockReasons.length === 0
    && recommendedQuantity === "0"
    && decimalNumber(riskUtilization) !== null
    && decimalNumber(riskUtilization) < 100
    && (decimalNumber(exposureUtilization) === null
      || decimalNumber(exposureUtilization) < 100);

  const positionNotional = decimalText(metrics.recommendedPositionNotional);
  const maximumNotional = configuredOrNull(configuration, "maximumPositionNotional");
  const positionUtilization = utilizationOf(positionNotional, maximumNotional);
  const positionZone = zoneFromUtilization(
    positionUtilization,
    isCurrent,
    "Position notional utilization",
  );

  const maximumLeverage = configuredOrNull(configuration, "maximumLeverage");
  const proposedLeverageZone = maximumLeverage === null
    ? Object.freeze({
        zone: MM_ZONE.UNKNOWN,
        reason: "No authoritative current leverage metric is exposed.",
      })
    : Object.freeze({
        zone: MM_ZONE.UNKNOWN,
        reason:
          `Configured maximum leverage is ${maximumLeverage}x; ` +
          "current effective leverage is not exposed by the runtime.",
      });

  const leverageGauge = gauge({
    id: "leverage",
    label: "Leverage",
    labelJa: "レバレッジ",
    group: MM_GAUGE_GROUP.SETTING_SAFETY,
    unit: "x",
    configured: maximumLeverage,
    effective: null,
    current: null,
    limit: maximumLeverage,
    buffer: null,
    zone: proposedLeverageZone,
    source: `MM_CONFIG/${configurationSource}`,
    freshness,
    evaluatedAt,
  });

  const main = Object.freeze([
    leverageGauge,
    gauge({
      id: "maximum-drawdown",
      label: "Maximum Drawdown",
      labelJa: "最大ドローダウン",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: maximumDrawdown,
      effective: maximumDrawdown,
      current: drawdownCurrent,
      limit: maximumDrawdown,
      buffer: bufferOf(maximumDrawdown, drawdownCurrent),
      zone: resolvedDrawdownZone,
      source: "MM_CONFIG + MM_RUNTIME",
      freshness,
      evaluatedAt,
    }),
    gauge({
      id: "risk-per-trade",
      label: "Risk Per Trade",
      labelJa: "取引あたりリスク",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: configuredOrNull(configuration, "riskPerTradePercent"),
      effective: configuredOrNull(configuration, "riskPerTradePercent"),
      current: riskUtilization,
      limit: "100",
      buffer: riskUtilization === null
        ? null
        : bufferOf("100", riskUtilization),
      zone: riskPolicyTooStrict
        ? Object.freeze({
            zone: MM_ZONE.TOO_STRICT,
            reason:
              "Risk policy produced no executable quantity while risk/exposure " +
              "utilization is below its limit.",
          })
        : riskPerTradeZone,
      source: "MM_CONFIG + MM_RUNTIME",
      freshness,
      evaluatedAt,
      note: "Current value is risk utilization (current risk / risk limit).",
    }),
    gauge({
      id: "exposure",
      label: "Capital Usage / Exposure",
      labelJa: "資金使用率・エクスポージャー",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: configuredOrNull(configuration, "totalExposurePercent"),
      effective: configuredOrNull(configuration, "totalExposurePercent"),
      current: exposureUtilization,
      limit: "100",
      buffer: exposureUtilization === null
        ? null
        : bufferOf("100", exposureUtilization),
      zone: exposureZone,
      source: "MM_CONFIG + MM_RUNTIME",
      freshness,
      evaluatedAt,
    }),
    gauge({
      id: "daily-loss",
      label: "Daily Loss",
      labelJa: "日次損失",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: configuredOrNull(configuration, "dailyBlockPercent"),
      effective: configuredOrNull(configuration, "dailyBlockPercent"),
      current: null,
      limit: configuredOrNull(configuration, "dailyBlockPercent"),
      buffer: null,
      zone: dailyZone,
      source: "MM_CONFIG + DECISION_REASONS",
      freshness,
      evaluatedAt,
      note: "Current daily loss percent is not exposed; zone uses decision reasons.",
    }),
    gauge({
      id: "account-survival",
      label: "Account Survival",
      labelJa: "口座存続",
      group: MM_GAUGE_GROUP.SURVIVAL_BUFFER,
      unit: null,
      configured: maximumDrawdown,
      effective: maximumDrawdown,
      current: riskState === "UNKNOWN" ? null : riskState,
      limit: maximumDrawdown,
      buffer: bufferOf(maximumDrawdown, drawdownCurrent),
      zone: survivalZone,
      source: "MM_RUNTIME + MM_CONFIG",
      freshness,
      evaluatedAt,
    }),
  ]);

  const remainingBudgetGauge = gauge({
    id: "remaining-risk-budget",
    label: "Remaining Risk Budget",
    labelJa: "残リスクバジェット",
    group: MM_GAUGE_GROUP.SURVIVAL_BUFFER,
    unit: "USDT",
    configured: riskLimitAmount,
    effective: riskLimitAmount,
    current: riskBudgetRemaining,
    limit: riskLimitAmount,
    buffer: riskBudgetRemaining,
    zone: remainingBudget,
    source: "MM_RUNTIME",
    freshness,
    evaluatedAt,
  });

  const expanded = Object.freeze([
    gauge({
      id: "weekly-loss",
      label: "Weekly Loss",
      labelJa: "週次損失",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: configuredOrNull(configuration, "weeklyBlockPercent"),
      effective: configuredOrNull(configuration, "weeklyBlockPercent"),
      current: null,
      limit: configuredOrNull(configuration, "weeklyBlockPercent"),
      buffer: null,
      zone: weeklyZone,
      source: "MM_CONFIG + DECISION_REASONS",
      freshness,
      evaluatedAt,
      note: "Current weekly loss percent is not exposed; zone uses decision reasons.",
    }),
    gauge({
      id: "monthly-loss",
      label: "Monthly Loss",
      labelJa: "月次損失",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: configuredOrNull(configuration, "monthlyBlockPercent"),
      effective: configuredOrNull(configuration, "monthlyBlockPercent"),
      current: null,
      limit: configuredOrNull(configuration, "monthlyBlockPercent"),
      buffer: null,
      zone: monthlyZone,
      source: "MM_CONFIG + DECISION_REASONS",
      freshness,
      evaluatedAt,
      note: "Current monthly loss percent is not exposed; zone uses decision reasons.",
    }),
    gauge({
      id: "position-size",
      label: "Position Size",
      labelJa: "ポジションサイズ",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "USDT",
      configured: maximumNotional,
      effective: maximumNotional,
      current: positionNotional,
      limit: maximumNotional,
      buffer: bufferOf(maximumNotional, positionNotional),
      zone: positionZone,
      source: "MM_CONFIG + MM_RUNTIME",
      freshness,
      evaluatedAt,
    }),
    gauge({
      id: "margin-utilization",
      label: "Margin Utilization",
      labelJa: "証拠金使用率",
      group: MM_GAUGE_GROUP.LIMIT_UTILIZATION,
      unit: "%",
      configured: null,
      effective: null,
      current: null,
      limit: null,
      buffer: null,
      zone: Object.freeze({
        zone: MM_ZONE.UNKNOWN,
        reason: "Margin utilization is not exposed by the MM status contract.",
      }),
      source: "NOT_EXPOSED",
      freshness: MM_FRESHNESS.UNKNOWN,
      evaluatedAt,
    }),
    remainingBudgetGauge,
    gauge({
      id: "kelly-allocation",
      label: "Kelly Allocation",
      labelJa: "ケリー配分",
      group: MM_GAUGE_GROUP.SETTING_SAFETY,
      zone: Object.freeze({
        zone: MM_ZONE.UNKNOWN,
        reason: "Kelly allocation is not implemented in the MM backend.",
      }),
      source: "NOT_IMPLEMENTED",
      freshness: MM_FRESHNESS.UNKNOWN,
      evaluatedAt,
    }),
    gauge({
      id: "balsara-risk-of-ruin",
      label: "Balsara Risk of Ruin",
      labelJa: "バルサラ破産確率",
      group: MM_GAUGE_GROUP.SURVIVAL_BUFFER,
      zone: Object.freeze({
        zone: MM_ZONE.UNKNOWN,
        reason: "Balsara risk of ruin is not implemented/calibrated in the MM backend.",
      }),
      source: "NOT_IMPLEMENTED",
      freshness: MM_FRESHNESS.UNKNOWN,
      evaluatedAt,
    }),
    gauge({
      id: "profit-giveback",
      label: "Profit Giveback",
      labelJa: "利益返上",
      group: MM_GAUGE_GROUP.SURVIVAL_BUFFER,
      zone: Object.freeze({
        zone: MM_ZONE.UNKNOWN,
        reason: "Profit giveback is not exposed by the MM status contract.",
      }),
      source: "NOT_EXPOSED",
      freshness: MM_FRESHNESS.UNKNOWN,
      evaluatedAt,
    }),
    gauge({
      id: "prop-contract-buffer",
      label: "PROP Contract Buffer",
      labelJa: "PROP契約バッファ",
      group: MM_GAUGE_GROUP.SURVIVAL_BUFFER,
      zone: profile === MM_PROFILE.PROP_CHALLENGE
        ? Object.freeze({
            zone: MM_ZONE.UNKNOWN,
            reason: "PROP contract authority is not connected to MM/Execution.",
          })
        : Object.freeze({
            zone: MM_ZONE.UNKNOWN,
            reason: "PROP contract rules do not apply to NORMAL TRADING.",
          }),
      source: "PROP_NOT_CONNECTED",
      freshness: MM_FRESHNESS.UNKNOWN,
      evaluatedAt,
    }),
  ]);

  return Object.freeze({
    profile,
    freshness,
    decisionAuthority,
    evaluatedAt,
    main,
    expanded,
    all: Object.freeze([...main, ...expanded]),
    zones: Object.freeze({
      leverage: leverageGauge.zone,
      maximumDrawdown: resolvedDrawdownZone.zone,
      riskPerTrade: riskPolicyTooStrict ? MM_ZONE.TOO_STRICT : riskPerTradeZone.zone,
      exposure: exposureZone.zone,
      dailyLoss: dailyZone.zone,
      weeklyLoss: weeklyZone.zone,
      monthlyLoss: monthlyZone.zone,
      accountSurvival: survivalZone.zone,
      remainingRiskBudget: remainingBudget.zone,
    }),
  });
}

const CONFIG_FIELD_LABELS = Object.freeze({
  enabled: "Money Management Enabled",
  compoundingEnabled: "Compounding",
  dailyWarningPercent: "Daily Warning",
  dailyBlockPercent: "Daily Block",
  weeklyWarningPercent: "Weekly Warning",
  weeklyBlockPercent: "Weekly Block",
  monthlyWarningPercent: "Monthly Warning",
  monthlyBlockPercent: "Monthly Block",
  maximumDrawdownPercent: "Maximum Drawdown",
  totalExposurePercent: "Total Exposure Limit",
  riskPerTradePercent: "Risk Per Trade",
  maximumPositionNotional: "Maximum Position Notional",
  singleSymbolExposurePercent: "Single Symbol Exposure",
  smallAccountMinimumContractMode: "SMALL ACCOUNT MODE",
  smallAccountAllowedSymbol: "Allowed Symbol",
  smallAccountMaxContracts: "Max Contracts",
  smallAccountMaxRiskPercent: "Max Risk Percent",
  smallAccountMaxAbsoluteRiskUsdt: "Max Absolute Risk USDT",
  smallAccountMaxLeverage: "Max Leverage",
});

function buildEditingPreview(configuration, draft, draftStatus) {
  if (!configuration || !draft || draftStatus !== "UNSAVED CHANGES") {
    return Object.freeze({ active: false, fields: Object.freeze([]) });
  }
  const fields = Object.entries(CONFIG_FIELD_LABELS)
    .filter(([key]) => configuration[key] !== draft[key])
    .map(([key, label]) => Object.freeze({
      key,
      label,
      configured: configuration[key] ?? null,
      preview: draft[key] ?? null,
    }));
  return Object.freeze({
    active: fields.length > 0,
    fields: Object.freeze(fields),
  });
}

const CONFIG_PROVENANCE_KEYS = Object.freeze({
  riskPerTrade: "riskPerTradePercent",
  maximumDrawdown: "maximumDrawdownPercent",
  exposure: "totalExposurePercent",
  dailyLoss: "dailyBlockPercent",
  weeklyLoss: "weeklyBlockPercent",
  monthlyLoss: "monthlyBlockPercent",
  leverage: "maximumLeverage",
});

function runtimeFieldProvenance(key, { configuration, isCurrent, hasStatus }) {
  const configKey = CONFIG_PROVENANCE_KEYS[key];
  if (configKey) return configuredProvenance(configuration, configKey);
  if (key === "profile") return MM_PROVENANCE.CONFIGURED;
  if (!hasStatus) return MM_PROVENANCE.UNKNOWN;
  return isCurrent
    ? MM_PROVENANCE.CURRENT_RUNTIME
    : MM_PROVENANCE.LAST_DECISION;
}

function configuredProvenance(configuration, key) {
  const configured = decimalText(configuration?.[key]);
  if (configured === null) return MM_PROVENANCE.UNKNOWN;
  const source = configuration?.source;
  if (source === "DEFAULT") return MM_PROVENANCE.DEFAULT;
  const defaultValue = DEFAULT_CONFIGURATION[key];
  if (defaultValue !== undefined && configured === defaultValue) {
    return MM_PROVENANCE.CONFIGURED;
  }
  if (source === "PERSISTED" || source === "RUNTIME_OVERRIDE") {
    return MM_PROVENANCE.SAVED;
  }
  return MM_PROVENANCE.CONFIGURED;
}

function field({
  key,
  label,
  configured = null,
  effective = null,
  current = null,
  unit = null,
  source = "NOT_EXPOSED",
  freshness = MM_FRESHNESS.UNKNOWN,
  provenance = MM_PROVENANCE.UNKNOWN,
  note = null,
}) {
  return Object.freeze({
    key,
    label,
    configured,
    effective,
    current,
    unit,
    source,
    freshness,
    provenance,
    note,
  });
}

function activeRules(configuration) {
  if (!configuration) return Object.freeze([]);
  const rules = [
    ["RISK_PER_TRADE", configuration.riskPerTradePercent],
    ["MAX_DRAWDOWN", configuration.maximumDrawdownPercent],
    ["TOTAL_EXPOSURE", configuration.totalExposurePercent],
    ["DAILY_LOSS_BLOCK", configuration.dailyBlockPercent],
    ["WEEKLY_LOSS_BLOCK", configuration.weeklyBlockPercent],
    ["MONTHLY_LOSS_BLOCK", configuration.monthlyBlockPercent],
  ];
  const output = rules
    .filter(([, value]) => decimalText(value) !== null)
    .map(([name, value]) => `${name} ${value}%`);
  if (configuration.smallAccountMinimumContractMode === true) {
    output.push("SMALL_ACCOUNT CONFIGURED（実効はRuntime未公開）");
  }
  return Object.freeze(output);
}

export function createCurrentConfigurationViewModel({
  profile = MM_PROFILE.NORMAL_TRADING,
  status = null,
  configuration = null,
  configurationDraft = null,
  draftStatus = null,
  displayState = "UNAVAILABLE",
  tradeSettingsRevision = null,
} = {}) {
  const isProp = profile === MM_PROFILE.PROP_CHALLENGE;
  const freshness = resolveFreshness(displayState, status);
  const decisionAuthority = resolveDecisionAuthority(displayState, status);
  const isCurrent = displayState === "READY";
  const metrics = status?.metrics ?? {};
  const capital = status?.capitalEligibility ?? {};
  const blockReasons = reasonList(status, "blockReasons");
  const holdReasons = reasonList(status, "holdReasons");
  const warningReasons = reasonList(status, "warningReasons");
  const rootBlocker = blockReasons[0]
    ?? holdReasons[0]
    ?? warningReasons[0]
    ?? textValue(status?.safeReason)
    ?? null;
  const mmStatus = isCurrent
    ? status?.riskState ?? "UNKNOWN"
    : status?.riskState
      ? `${status.riskState} (LAST_RECORDED)`
      : "UNKNOWN";
  const entryPermission = isProp
    ? "NOT_CONNECTED"
    : isCurrent
      ? (status?.executionEntryAllowed === true ? "ALLOW" : "BLOCK")
      : "UNKNOWN";
  const editingPreview = buildEditingPreview(
    configuration,
    configurationDraft,
    draftStatus,
  );

  if (isProp) {
    return Object.freeze({
      profile,
      isProp: true,
      profileLabel: MM_PROFILE_LABEL[profile],
      statusLabel: Object.freeze({ text: "NOT_CONNECTED", tone: "unknown" }),
      decisionAuthority,
      freshness,
      revisions: Object.freeze([
        Object.freeze({
          label: "TRADE SETTINGS REV",
          value: tradeSettingsRevision ?? "UNKNOWN",
          note: "Dashboard localStorage（独立）",
        }),
        Object.freeze({
          label: "MM CONFIG REV",
          value: "N/A",
          note: "NORMAL MM設定はPROPへ流用しない",
        }),
        Object.freeze({
          label: "RUNTIME REV",
          value: "N/A",
          note: "PROP runtime authority未接続",
        }),
      ]),
      fields: Object.freeze([
        field({ key: "profile", label: "Active Profile", configured: "PROP CHALLENGE" }),
        field({ key: "mmStatus", label: "MM Status", configured: "NOT_CONNECTED" }),
        field({ key: "riskPerTrade", label: "Risk Per Trade", configured: "NOT_CONNECTED" }),
        field({ key: "maximumDrawdown", label: "Maximum Drawdown", configured: "NOT_CONNECTED" }),
        field({ key: "exposure", label: "Exposure Limit", configured: "NOT_CONNECTED" }),
        field({ key: "dailyLoss", label: "Daily Loss Limit", configured: "NOT_CONNECTED" }),
        field({ key: "weeklyLoss", label: "Weekly Loss Limit", configured: "NOT_CONNECTED" }),
        field({ key: "monthlyLoss", label: "Monthly Loss Limit", configured: "NOT_CONNECTED" }),
        field({ key: "leverage", label: "Effective Leverage", configured: "NOT_CONNECTED" }),
        field({ key: "riskBudget", label: "Remaining Risk Budget", configured: "NOT_CONNECTED" }),
        field({ key: "survival", label: "Account Survival Status", configured: "NOT_CONNECTED" }),
        field({ key: "entry", label: "Entry Permission", configured: "NOT_CONNECTED" }),
        field({ key: "rootBlocker", label: "Root Blocker", configured: "PROP_CONTRACT_AUTHORITY_NOT_CONNECTED" }),
      ].map((entry) => Object.freeze({
        ...entry,
        provenance: MM_PROVENANCE.NOT_CONNECTED,
      }))),
      activeRules: Object.freeze([
        "PROP_CONTRACT_AUTHORITY NOT_CONNECTED",
        "PROP_RULE_VALUES adoptedRuleValueCount=0",
      ]),
      rootBlocker: "PROP_CONTRACT_AUTHORITY_NOT_CONNECTED",
      entryPermission,
      mmStatus,
      editingPreview: Object.freeze({ active: false, fields: Object.freeze([]) }),
    });
  }

  const maximumDrawdown = configuredOrNull(configuration, "maximumDrawdownPercent");
  const drawdownCurrent = decimalText(metrics.drawdownPercent);
  const riskBudgetRemaining = decimalText(metrics.riskBudgetRemaining)
    ?? decimalText(capital.riskBudget);
  const g = createRiskGaugeViewModel({
    status,
    configuration,
    displayState,
    profile,
  });

  return Object.freeze({
    profile,
    isProp: false,
    profileLabel: MM_PROFILE_LABEL[profile],
    statusLabel: Object.freeze({
      text: mmStatus,
      tone: isCurrent
        ? (status?.riskState === "NORMAL" ? "safe"
          : status?.riskState === "LOCKED" || status?.riskState === "UNKNOWN" ? "danger"
            : "caution")
        : "unknown",
    }),
    decisionAuthority,
    freshness,
    revisions: Object.freeze([
      Object.freeze({
        label: "TRADE SETTINGS REV",
        value: tradeSettingsRevision ?? "UNKNOWN",
        note: "Dashboard localStorage（MM Revisionとは独立）",
      }),
      Object.freeze({
        label: "MM CONFIG REV",
        value: configuration?.revision ?? "UNKNOWN",
        note: "PUT /api/money-management/configuration",
      }),
      Object.freeze({
        label: "RUNTIME REV",
        value: status?.revision ?? "UNKNOWN",
        note: "MM governance projection sequence",
      }),
    ]),
    fields: Object.freeze([
      field({
        key: "profile",
        label: "Active Profile",
        configured: MM_PROFILE_LABEL[profile],
        effective: MM_PROFILE_LABEL[profile],
        current: MM_PROFILE_LABEL[profile],
        source: "UI_SELECTION",
        freshness,
        note: "表示プロファイルのみ。タブ切替はRuntimeを変更しない。",
      }),
      field({
        key: "mmStatus",
        label: "MM Status",
        configured: status?.enabled === true ? "ENABLED" : "UNKNOWN",
        effective: status?.enabled === true ? "ENABLED" : "UNKNOWN",
        current: mmStatus,
        source: "MM_RUNTIME",
        freshness,
      }),
      field({
        key: "riskPerTrade",
        label: "Risk Per Trade",
        configured: configuredOrNull(configuration, "riskPerTradePercent"),
        effective: isCurrent ? configuredOrNull(configuration, "riskPerTradePercent") : null,
        current: decimalText(metrics.riskUtilization),
        unit: "%",
        source: "MM_CONFIG + MM_RUNTIME",
        freshness,
        note: isCurrent ? null : "現在の実効値はRuntime未確立。",
      }),
      field({
        key: "maximumDrawdown",
        label: "Maximum Drawdown",
        configured: maximumDrawdown,
        effective: isCurrent ? maximumDrawdown : null,
        current: drawdownCurrent,
        unit: "%",
        source: "MM_CONFIG + MM_RUNTIME",
        freshness,
      }),
      field({
        key: "exposure",
        label: "Exposure Limit",
        configured: configuredOrNull(configuration, "totalExposurePercent"),
        effective: isCurrent ? configuredOrNull(configuration, "totalExposurePercent") : null,
        current: decimalText(metrics.exposureUtilization),
        unit: "%",
        source: "MM_CONFIG + MM_RUNTIME",
        freshness,
      }),
      field({
        key: "dailyLoss",
        label: "Daily Loss Limit",
        configured: configuredOrNull(configuration, "dailyBlockPercent"),
        effective: isCurrent ? configuredOrNull(configuration, "dailyBlockPercent") : null,
        current: null,
        unit: "%",
        source: "MM_CONFIG + DECISION_REASONS",
        freshness,
        note: "現在の日次損失率は未公開。",
      }),
      field({
        key: "weeklyLoss",
        label: "Weekly Loss Limit",
        configured: configuredOrNull(configuration, "weeklyBlockPercent"),
        effective: isCurrent ? configuredOrNull(configuration, "weeklyBlockPercent") : null,
        current: null,
        unit: "%",
        source: "MM_CONFIG + DECISION_REASONS",
        freshness,
        note: "現在の週次損失率は未公開。",
      }),
      field({
        key: "monthlyLoss",
        label: "Monthly Loss Limit",
        configured: configuredOrNull(configuration, "monthlyBlockPercent"),
        effective: isCurrent ? configuredOrNull(configuration, "monthlyBlockPercent") : null,
        current: null,
        unit: "%",
        source: "MM_CONFIG + DECISION_REASONS",
        freshness,
        note: "現在の月次損失率は未公開。",
      }),
      field({
        key: "leverage",
        label: "Effective Leverage",
        configured: maximumLeverageText(configuration),
        effective: null,
        current: null,
        unit: "x",
        source: "MM_CONFIG",
        freshness,
        note: "Effective leverageはRuntime未公開。",
      }),
      field({
        key: "riskBudget",
        label: "Remaining Risk Budget",
        configured: decimalText(metrics.riskLimitAmount) ?? decimalText(capital.riskBudget),
        effective: decimalText(metrics.riskLimitAmount) ?? decimalText(capital.riskBudget),
        current: riskBudgetRemaining,
        unit: "USDT",
        source: "MM_RUNTIME",
        freshness,
      }),
      field({
        key: "survival",
        label: "Account Survival Status",
        configured: maximumDrawdown,
        effective: maximumDrawdown,
        current: g.zones.accountSurvival,
        unit: null,
        source: "MM_RUNTIME + MM_CONFIG",
        freshness,
      }),
      field({
        key: "entry",
        label: "Entry Permission",
        configured: null,
        effective: null,
        current: entryPermission,
        unit: null,
        source: "MM_RUNTIME",
        freshness,
      }),
      field({
        key: "rootBlocker",
        label: "Root Blocker",
        configured: null,
        effective: null,
        current: rootBlocker ?? "NONE",
        unit: null,
        source: "MM_RUNTIME",
        freshness,
        note: rootBlocker ? decisionAuthority : null,
      }),
    ].map((entry) => Object.freeze({
      ...entry,
      provenance: runtimeFieldProvenance(entry.key, {
        configuration,
        isCurrent,
        hasStatus: Boolean(status),
      }),
    }))),
    activeRules: activeRules(configuration),
    rootBlocker: rootBlocker ?? "NONE",
    entryPermission,
    mmStatus,
    editingPreview,
  });
}

function maximumLeverageText(configuration) {
  return decimalText(configuration?.maximumLeverage);
}

function survivalRow(label, value, options = {}) {
  return Object.freeze({
    label,
    value: value ?? "UNKNOWN",
    unit: options.unit ?? null,
    source: options.source ?? "MM_RUNTIME",
    freshness: options.freshness ?? MM_FRESHNESS.UNKNOWN,
    note: options.note ?? null,
  });
}

export function createAccountSurvivalViewModel({
  status = null,
  configuration = null,
  displayState = "UNAVAILABLE",
  profile = MM_PROFILE.NORMAL_TRADING,
} = {}) {
  const freshness = resolveFreshness(displayState, status);
  const isCurrent = displayState === "READY";
  const metrics = status?.metrics ?? {};
  const capital = status?.capitalEligibility ?? {};
  const riskBudgetRemaining = decimalText(metrics.riskBudgetRemaining)
    ?? decimalText(capital.riskBudget);
  const riskLimitAmount = decimalText(metrics.riskLimitAmount)
    ?? decimalText(capital.riskBudget);
  const drawdownCurrent = decimalText(metrics.drawdownPercent);
  const maximumDrawdown = configuredOrNull(configuration, "maximumDrawdownPercent");

  const groups = [
    Object.freeze({
      id: "survival-budget",
      label: "A. SURVIVAL BUDGET",
      editable: "BASIC MM（READ/WRITE）",
      saveTarget: "PUT /api/money-management/configuration",
      runtimeApplied: isCurrent ? "CURRENT_RUNTIME" : "PERSISTED_LAST_RECORD",
      rows: Object.freeze([
        survivalRow("Risk Budget", riskLimitAmount, { unit: "USDT", source: "MM_RUNTIME", freshness }),
        survivalRow("Remaining Risk Budget", riskBudgetRemaining, { unit: "USDT", source: "MM_RUNTIME", freshness }),
        survivalRow("Risk Budget Remaining", decimalText(metrics.riskBudgetRemaining), { unit: "USDT", source: "MM_RUNTIME", freshness }),
      ]),
    }),
    Object.freeze({
      id: "dynamic-risk-scaling",
      label: "B. DYNAMIC RISK SCALING",
      editable: "READ_ONLY（Runtime）",
      saveTarget: "NOT_APPLICABLE",
      runtimeApplied: isCurrent ? "CURRENT_RUNTIME" : "UNKNOWN",
      rows: Object.freeze([
        survivalRow("Risk Utilization", decimalText(metrics.riskUtilization), { unit: "%", source: "MM_RUNTIME", freshness }),
        survivalRow("Recommended Action", isCurrent ? status?.recommendedAction ?? "UNKNOWN" : "UNKNOWN", { source: "MM_RUNTIME", freshness }),
        survivalRow("Risk State", isCurrent ? status?.riskState ?? "UNKNOWN" : "UNKNOWN", { source: "MM_RUNTIME", freshness }),
      ]),
    }),
    Object.freeze({
      id: "defensive-protect",
      label: "C. DEFENSIVE / PROTECT",
      editable: "BASIC MM（READ/WRITE）",
      saveTarget: "PUT /api/money-management/configuration",
      runtimeApplied: isCurrent ? "EFFECTIVE_WHEN_RUNTIME_EVALUATED" : "UNKNOWN",
      rows: Object.freeze([
        survivalRow("Maximum Drawdown", maximumDrawdown, { unit: "%", source: "MM_CONFIG", freshness }),
        survivalRow("Current Drawdown", drawdownCurrent, { unit: "%", source: "MM_RUNTIME", freshness }),
        survivalRow("Daily Block", configuredOrNull(configuration, "dailyBlockPercent"), { unit: "%", source: "MM_CONFIG", freshness }),
        survivalRow("Weekly Block", configuredOrNull(configuration, "weeklyBlockPercent"), { unit: "%", source: "MM_CONFIG", freshness }),
        survivalRow("Monthly Block", configuredOrNull(configuration, "monthlyBlockPercent"), { unit: "%", source: "MM_CONFIG", freshness }),
      ]),
    }),
    Object.freeze({
      id: "profit-preservation",
      label: "D. PROFIT PRESERVATION",
      editable: "PARTIAL（Compounding only）",
      saveTarget: "PUT /api/money-management/configuration",
      runtimeApplied: "UNKNOWN（Profit Lock not exposed）",
      rows: Object.freeze([
        survivalRow("Profit Lock Start", null, { source: "NOT_EXPOSED", freshness: MM_FRESHNESS.UNKNOWN, note: "Backend config response does not expose profit lock." }),
        survivalRow("Compounding", configuration?.compoundingEnabled === true ? "ON" : configuration?.compoundingEnabled === false ? "OFF" : "UNKNOWN", { source: "MM_CONFIG", freshness }),
      ]),
    }),
    Object.freeze({
      id: "recovery-control",
      label: "E. RECOVERY CONTROL",
      editable: "RECOVERY ACTION（explicit）",
      saveTarget: "POST /api/money-management/recovery",
      runtimeApplied: isCurrent ? "CURRENT_RUNTIME" : "UNKNOWN",
      rows: Object.freeze([
        survivalRow("Recovery Required", typeof status?.recoveryRequired === "boolean" ? (status.recoveryRequired ? "YES" : "NO") : "UNKNOWN", { source: "MM_RUNTIME", freshness }),
        survivalRow("Re-entry After Losses", null, { source: "NOT_EXPOSED", freshness: MM_FRESHNESS.UNKNOWN, note: "Cooldown / recovery multiplier settings are not exposed by the config API." }),
        survivalRow("Last Recovery State", isCurrent ? status?.riskState ?? "UNKNOWN" : "UNKNOWN", { source: "MM_RUNTIME", freshness }),
      ]),
    }),
  ];

  const propCompliance = Object.freeze({
    id: "contract-compliance",
    label: "F. CONTRACT COMPLIANCE（READ-ONLY）",
    connected: false,
    editable: "READ_ONLY（PROP）",
    saveTarget: "NOT_APPLICABLE",
    runtimeApplied: "NOT_CONNECTED",
    rows: Object.freeze([
      survivalRow("PROP Rule Authority", "NOT_CONNECTED", { source: "PROP_NOT_CONNECTED", freshness: MM_FRESHNESS.UNKNOWN, note: "No PROP rule is applied to MM/Execution." }),
      survivalRow("Contract Buffer", null, { source: "PROP_NOT_CONNECTED", freshness: MM_FRESHNESS.UNKNOWN, note: "Contract thresholds are unverified." }),
      survivalRow("Adopted Rule Values", "0", { source: "PROP_READ_ONLY", freshness: MM_FRESHNESS.UNKNOWN }),
    ]),
  });

  return Object.freeze({
    profile,
    freshness,
    groups: Object.freeze(groups),
    propCompliance,
  });
}

export const PROP_PROVIDER_OPTIONS = PROP_PROVIDERS;
export const PROP_CHALLENGE_OPTIONS = PROP_CHALLENGES;
export const PROP_PHASE_OPTIONS = PROP_PHASES;

const PROP_RULE_ROWS = Object.freeze([
  ["Profit Target", "UNKNOWN", "UNVERIFIED"],
  ["Daily Loss Limit", "UNKNOWN", "UNVERIFIED"],
  ["Maximum Loss Limit", "UNKNOWN", "UNVERIFIED"],
  ["Minimum Trading Days", "UNKNOWN", "UNVERIFIED"],
  ["Per-Trade Profit Cap", "UNKNOWN", "UNVERIFIED"],
  ["Maximum Total Margin", "UNKNOWN", "UNVERIFIED"],
  ["Day Boundary Timezone", "UNKNOWN", "UNVERIFIED"],
  ["Breach Policy", "UNKNOWN", "UNVERIFIED"],
]);

export function createPropChallengeViewModel({
  provider = PROP_PROVIDERS[0],
  challenge = PROP_CHALLENGES[0],
  phase = PROP_PHASES[0],
} = {}) {
  const safeProvider = PROP_PROVIDERS.includes(provider)
    ? provider
    : PROP_PROVIDERS[0];
  const safeChallenge = PROP_CHALLENGES.includes(challenge)
    ? challenge
    : PROP_CHALLENGES[0];
  const safePhase = PROP_PHASES.includes(phase) ? phase : PROP_PHASES[0];
  return Object.freeze({
    provider: safeProvider,
    challenge: safeChallenge,
    phase: safePhase,
    providers: PROP_PROVIDERS,
    challenges: PROP_CHALLENGES,
    phases: PROP_PHASES,
    authority: Object.freeze({
      availability: "NOT_CONNECTED",
      ruleAuthority: "NOT_IMPLEMENTED_AS_TRADING_AUTHORITY",
      adoptedRuleValues: false,
      ruleSource: "UNKNOWN",
      connectedToMmOrExecution: false,
    }),
    providerMatrix: Object.freeze(
      PROP_PROVIDERS.map((name) => Object.freeze({
        provider: name,
        support: "UNVERIFIED",
        note: "公式契約の確認が完了するまで対応済みとして扱わない。",
      })),
    ),
    challengeMatrix: Object.freeze(
      PROP_CHALLENGES.map((name) => Object.freeze({
        challenge: name,
        support: "UNVERIFIED",
        note: "Challenge仕様はProviderごとに異なる。未確認。",
      })),
    ),
    ruleSource: "UNKNOWN",
    ruleSourceLegend: Object.freeze([
      Object.freeze({ value: "VERIFIED_OFFICIAL", active: false }),
      Object.freeze({ value: "UNVERIFIED", active: true }),
      Object.freeze({ value: "SYNTHETIC", active: false }),
      Object.freeze({ value: "UNKNOWN", active: false }),
      Object.freeze({ value: "OUTDATED", active: false }),
    ]),
    ruleRows: Object.freeze(
      PROP_RULE_ROWS.map(([label, value, source]) => Object.freeze({
        label,
        value,
        source,
      })),
    ),
    notes: Object.freeze([
      "PROP Contract AuthorityはMM/Executionへ未接続です。",
      "PROP画面の表示はPROP Runtime Authorityの完成を意味しません。",
      "HyroTraderの自動BOT利用は公式許可が確認されるまで実注文可能として表示しません。",
      "NORMAL MM設定をPROPへ自動流用しません。",
      "制限値の推測・自動適用は行いません。",
    ]),
  });
}

export function parseTradeSettingsRevision(storageValue) {
  if (typeof storageValue !== "string" || storageValue.length === 0) {
    return null;
  }
  try {
    const parsed = JSON.parse(storageValue);
    const revision = parsed?.revision;
    return Number.isInteger(revision) && revision >= 0 ? revision : null;
  } catch {
    return null;
  }
}
