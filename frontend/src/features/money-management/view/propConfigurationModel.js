import Decimal from "decimal.js-light";

export const PROP_CONFIGURATION_STORAGE_KEY = "tradingai.moneyManagement.propConfiguration.v1";
export const PROP_CONFIGURATION_DRAFT_KEY = "tradingai.moneyManagement.propConfigurationDraft.v1";
export const PROP_CONFIGURATION_SCHEMA_VERSION = 1;
export const PROP_ACCOUNT_UNLINKED = "UNLINKED";

export const PROP_PROFILE_OPTIONS = Object.freeze({
  providers: Object.freeze(["HyroTrader", "Cryptonite"]),
  challenges: Object.freeze(["CORE", "ONE_STEP", "TWO_STEP", "INSTANT"]),
  phases: Object.freeze(["EVALUATION", "FUNDED"]),
});

const numeric = (key, label, unit, min, max, step, defaultValue, explanation) => Object.freeze({
  key, label, type: "number", unit, min, max, step, defaultValue, explanation,
});
const toggle = (key, label, defaultValue, explanation) => Object.freeze({
  key, label, type: "boolean", defaultValue, explanation,
});
const choice = (key, label, options, defaultValue, explanation) => Object.freeze({
  key, label, type: "select", options: Object.freeze(options), defaultValue, explanation,
});

export const PROP_SURVIVAL_GROUPS = Object.freeze([
  Object.freeze({
    id: "survival-budget", code: "A", title: "SURVIVAL BUDGET", titleJa: "存続リスク予算",
    fields: Object.freeze([
      numeric("riskBudget", "Risk Budget", "USDT", "1", "10000", "0.01", "50", "内部保護に使用するプレビュー上の総リスク予算。実残高やRuntime予算ではありません。"),
      numeric("maximumRiskPerTrade", "Maximum Risk Per Trade", "USDT", "0.01", "1000", "0.01", "5", "1取引あたりの最大想定損失。小さくすると参考損失許容回数が増えます。"),
      numeric("budgetWarningThreshold", "Budget Warning Threshold", "%", "1", "99", "0.1", "70", "予算使用率がこの値に達した場合の注意ライン。Runtimeには未接続です。"),
      numeric("budgetProtectionThreshold", "Budget Protection Threshold", "%", "1", "100", "0.1", "90", "内部保護を想定する予算使用率。警告値より大きい必要があります。"),
      numeric("minimumRemainingBudget", "Minimum Remaining Budget", "USDT", "0", "10000", "0.01", "10", "内部的に残したい最低予算。実測残存予算がUNKNOWNなら到達判定を行いません。"),
    ]),
  }),
  Object.freeze({
    id: "dynamic-risk-scaling", code: "B", title: "DYNAMIC RISK SCALING", titleJa: "動的リスク縮小",
    fields: Object.freeze([
      toggle("scalingEnabled", "Scaling Enabled", true, "Drawdownに応じたリスク縮小のプレビューを有効化します。Executionには接続しません。"),
      numeric("riskReductionStart", "Risk Reduction Start", "% DD", "0.1", "20", "0.1", "1", "リスク縮小曲線を開始するDrawdown。"),
      numeric("riskReductionEnd", "Risk Reduction End", "% DD", "0.2", "50", "0.1", "4", "最低倍率へ到達するDrawdown。開始点より大きい必要があります。"),
      numeric("minimumRiskMultiplier", "Minimum Risk Multiplier", "x", "0.1", "1", "0.01", "0.25", "縮小後の最低リスク倍率。0.25はBase Riskの25%を意味します。"),
      choice("scalingCurve", "Scaling Curve", ["LINEAR", "CONSERVATIVE", "AGGRESSIVE"], "LINEAR", "プレビュー曲線の形状。実行アルゴリズムではありません。"),
    ]),
  }),
  Object.freeze({
    id: "defensive-protect", code: "C", title: "DEFENSIVE / PROTECT", titleJa: "内部防御ライン",
    fields: Object.freeze([
      numeric("internalMaximumDrawdown", "Internal Maximum Drawdown", "%", "0.1", "50", "0.1", "3", "PROP契約上限より手前に置く内部防御ライン。実際の損失を変更しません。"),
      numeric("dailyProtectionThreshold", "Daily Protection Threshold", "%", "0.1", "25", "0.1", "1.2", "日次損失に対する内部防御の参考ライン。"),
      numeric("weeklyProtectionThreshold", "Weekly Protection Threshold", "%", "0.1", "50", "0.1", "2", "週次損失に対する内部防御の参考ライン。"),
      numeric("monthlyProtectionThreshold", "Monthly Protection Threshold", "%", "0.1", "50", "0.1", "2.5", "月次損失に対する内部防御の参考ライン。"),
      numeric("emergencyProtectionThreshold", "Emergency Protection Threshold", "%", "0.1", "50", "0.1", "2.8", "内部最大DD直前の緊急参考ライン。Emergency Authorityは変更しません。"),
    ]),
  }),
  Object.freeze({
    id: "profit-preservation", code: "D", title: "PROFIT PRESERVATION", titleJa: "利益保護",
    fields: Object.freeze([
      toggle("profitProtectionEnabled", "Profit Protection Enabled", true, "利益保護のシナリオ計算を有効化します。実利益がUNKNOWNなら実測判定を行いません。"),
      numeric("profitLockStart", "Profit Lock Start", "%", "0.1", "100", "0.1", "3", "利益保護シナリオを開始する利益率。"),
      numeric("profitLockRatio", "Profit Lock Ratio", "%", "0", "100", "1", "50", "開始利益のうち保護対象と仮定する割合。"),
      numeric("protectedProfitThreshold", "Protected Profit Threshold", "%", "0", "100", "0.1", "2", "保護済みとみなす参考利益ライン。"),
      numeric("profitGivebackLimit", "Profit Giveback Limit", "%", "0", "100", "0.1", "1", "利益保護シナリオ上の最大Giveback許容幅。"),
    ]),
  }),
  Object.freeze({
    id: "recovery-control", code: "E", title: "RECOVERY CONTROL", titleJa: "回復制御",
    fields: Object.freeze([
      toggle("recoveryEnabled", "Recovery Enabled", true, "Recoveryリスクのプレビューを有効化します。再開許可は発行しません。"),
      numeric("recoveryTrigger", "Recovery Trigger", "% DD", "0.1", "50", "0.1", "2", "Recoveryシナリオへ入る想定Drawdown。"),
      numeric("recoveryRiskMultiplier", "Recovery Risk Multiplier", "x", "0.1", "1", "0.01", "0.5", "Recovery中のBase Riskに掛ける参考倍率。"),
      numeric("recoveryCompletionThreshold", "Recovery Completion Threshold", "% DD", "0", "50", "0.1", "0.5", "Recovery完了を検討する参考Drawdown。"),
      choice("reentryCondition", "Re-entry Condition", ["MANUAL_REVIEW", "LOSS_RECOVERED", "NEW_EQUITY_HIGH"], "MANUAL_REVIEW", "表示上の参考条件。Executionの再開判定には未接続です。"),
    ]),
  }),
]);

export const PROP_CONTRACT_FIELDS = Object.freeze([
  numeric("profitTarget", "Profit Target", "%", "0.1", "100", "0.1", "10", "Providerの利益目標。保存後もUSER_ENTERED_UNVERIFIEDです。"),
  numeric("dailyLossLimit", "Daily Loss Limit", "%", "0.1", "50", "0.1", "3", "契約上の日次損失上限。日次リセット方式は別途確認が必要です。"),
  numeric("maximumLossLimit", "Maximum Loss Limit", "%", "0.1", "50", "0.1", "5", "契約上の最大損失上限。Static/Trailing方式は未確認です。"),
  numeric("minimumTradingDays", "Minimum Trading Days", "days", "0", "365", "1", "5", "最低取引日数。"),
  numeric("perTradeProfitCap", "Per-Trade Profit Cap", "%", "0", "100", "0.1", "3", "1取引利益上限。0は未適用ではなく入力値0です。"),
  numeric("maximumTotalMargin", "Maximum Total Margin", "%", "1", "500", "1", "80", "契約上の総Margin上限。"),
  choice("dayBoundaryTimezone", "Day Boundary Timezone", ["UTC", "UTC-5", "UTC+1", "PROVIDER_DEFINED_UNKNOWN"], "UTC", "日次境界のTimezone。公式確認前は未検証です。"),
  choice("breachPolicy", "Breach Policy", ["HARD_BREACH", "SOFT_BREACH", "PROVIDER_DEFINED_UNKNOWN"], "PROVIDER_DEFINED_UNKNOWN", "契約違反時の扱い。未確認ならPROVIDER_DEFINED_UNKNOWNを維持します。"),
]);

const allFields = Object.freeze([
  ...PROP_SURVIVAL_GROUPS.flatMap((group) => group.fields),
  ...PROP_CONTRACT_FIELDS,
]);
const fieldByKey = new Map(allFields.map((field) => [field.key, field]));

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

export function createPropProfileKey({ provider, challenge, phase }) {
  for (const [name, value, options] of [
    ["provider", provider, PROP_PROFILE_OPTIONS.providers],
    ["challenge", challenge, PROP_PROFILE_OPTIONS.challenges],
    ["phase", phase, PROP_PROFILE_OPTIONS.phases],
  ]) {
    if (!options.includes(value)) throw new TypeError(`invalid ${name}`);
  }
  return `${provider}::${challenge}::${phase}`;
}

export function createDefaultPropConfiguration(profile) {
  const profileKey = createPropProfileKey(profile);
  const settings = {};
  const contractRules = {};
  for (const group of PROP_SURVIVAL_GROUPS) {
    for (const field of group.fields) settings[field.key] = field.defaultValue;
  }
  for (const field of PROP_CONTRACT_FIELDS) contractRules[field.key] = field.defaultValue;
  return Object.freeze({
    schemaVersion: PROP_CONFIGURATION_SCHEMA_VERSION,
    profile: Object.freeze({ ...profile }),
    profileKey,
    revision: 0,
    savedAt: null,
    configurationSource: "SYNTHETIC_PREVIEW_DEFAULT",
    runtimeApplication: "NOT_CONNECTED",
    settings: Object.freeze(settings),
    contractRules: Object.freeze(contractRules),
    contractRuleSource: "SYNTHETIC",
  });
}

function decimal(value) {
  try {
    const parsed = new Decimal(value);
    return parsed;
  } catch {
    return null;
  }
}

export function validatePropConfiguration(candidate) {
  const errors = {};
  for (const [section, fields] of [
    [candidate?.settings, PROP_SURVIVAL_GROUPS.flatMap((group) => group.fields)],
    [candidate?.contractRules, PROP_CONTRACT_FIELDS],
  ]) {
    for (const field of fields) {
      const value = section?.[field.key];
      if (field.type === "boolean") {
        if (typeof value !== "boolean") errors[field.key] = "Boolean value required";
      } else if (field.type === "select") {
        if (!field.options.includes(value)) errors[field.key] = "Select a supported value";
      } else {
        const parsed = decimal(value);
        if (!parsed) errors[field.key] = "Finite numeric value required";
        else if (parsed.lt(field.min) || parsed.gt(field.max)) errors[field.key] = `Allowed ${field.min}–${field.max} ${field.unit}`;
      }
    }
  }
  const value = (key) => decimal(candidate?.settings?.[key]);
  if (value("budgetWarningThreshold")?.gte(value("budgetProtectionThreshold"))) {
    errors.budgetProtectionThreshold = "Protection threshold must exceed warning threshold";
  }
  if (value("riskReductionStart")?.gte(value("riskReductionEnd"))) {
    errors.riskReductionEnd = "Reduction end must exceed start";
  }
  if (value("recoveryCompletionThreshold")?.gte(value("recoveryTrigger"))) {
    errors.recoveryCompletionThreshold = "Completion threshold must be below trigger";
  }
  if (value("emergencyProtectionThreshold")?.gt(value("internalMaximumDrawdown"))) {
    errors.emergencyProtectionThreshold = "Emergency threshold cannot exceed internal maximum DD";
  }
  return Object.freeze({ valid: Object.keys(errors).length === 0, errors: Object.freeze(errors) });
}

function emptyEnvelope() {
  return { schemaVersion: PROP_CONFIGURATION_SCHEMA_VERSION, profiles: {} };
}

function readEnvelope(storage, key = PROP_CONFIGURATION_STORAGE_KEY) {
  if (!storage?.getItem) return emptyEnvelope();
  try {
    const parsed = JSON.parse(storage.getItem(key) ?? "null");
    if (parsed?.schemaVersion !== PROP_CONFIGURATION_SCHEMA_VERSION || !parsed.profiles || Array.isArray(parsed.profiles)) return emptyEnvelope();
    return parsed;
  } catch {
    return emptyEnvelope();
  }
}

export function loadPropConfiguration(storage, profile) {
  const profileKey = createPropProfileKey(profile);
  const stored = readEnvelope(storage).profiles[profileKey];
  if (!stored) return createDefaultPropConfiguration(profile);
  const candidate = { ...stored, profile: { ...profile }, profileKey };
  return validatePropConfiguration(candidate).valid
    ? Object.freeze(clone(candidate))
    : createDefaultPropConfiguration(profile);
}

export function savePropConfiguration(storage, candidate, expectedRevision) {
  if (!storage?.setItem) throw Object.assign(new Error("PROP_STORAGE_UNAVAILABLE"), { code: "PROP_STORAGE_UNAVAILABLE" });
  const validation = validatePropConfiguration(candidate);
  if (!validation.valid) throw Object.assign(new Error("PROP_CONFIGURATION_INVALID"), { code: "PROP_CONFIGURATION_INVALID", errors: validation.errors });
  const profileKey = createPropProfileKey(candidate.profile);
  const envelope = readEnvelope(storage);
  const current = envelope.profiles[profileKey];
  const currentRevision = current?.revision ?? 0;
  if (expectedRevision !== currentRevision) throw Object.assign(new Error("PROP_CONFIGURATION_REVISION_CONFLICT"), { code: "PROP_CONFIGURATION_REVISION_CONFLICT", currentRevision });
  const saved = {
    schemaVersion: PROP_CONFIGURATION_SCHEMA_VERSION,
    profile: { ...candidate.profile },
    profileKey,
    revision: currentRevision + 1,
    savedAt: new Date().toISOString(),
    configurationSource: "USER_SAVED_LOCAL_PREVIEW",
    runtimeApplication: "NOT_CONNECTED",
    settings: clone(candidate.settings),
    contractRules: clone(candidate.contractRules),
    contractRuleSource: candidate.contractRuleSource ?? "USER_ENTERED_UNVERIFIED",
  };
  envelope.profiles[profileKey] = saved;
  storage.setItem(PROP_CONFIGURATION_STORAGE_KEY, JSON.stringify(envelope));
  return Object.freeze(clone(saved));
}

export function savePropDraft(storage, candidate) {
  if (!storage?.setItem) return false;
  const envelope = readEnvelope(storage, PROP_CONFIGURATION_DRAFT_KEY);
  envelope.profiles[candidate.profileKey] = clone(candidate);
  storage.setItem(PROP_CONFIGURATION_DRAFT_KEY, JSON.stringify(envelope));
  return true;
}

export function loadPropDraft(storage, profile) {
  const profileKey = createPropProfileKey(profile);
  const draft = readEnvelope(storage, PROP_CONFIGURATION_DRAFT_KEY).profiles[profileKey];
  return draft && validatePropConfiguration(draft).valid ? Object.freeze(clone(draft)) : null;
}

export function discardPropDraft(storage, profile) {
  if (!storage?.setItem) return;
  const envelope = readEnvelope(storage, PROP_CONFIGURATION_DRAFT_KEY);
  delete envelope.profiles[createPropProfileKey(profile)];
  storage.setItem(PROP_CONFIGURATION_DRAFT_KEY, JSON.stringify(envelope));
}

const text = (value, places = 2) => value === null ? "UNKNOWN" : new Decimal(value).toDecimalPlaces(places).toFixed(places);
const difference = (before, after, places = 2) => {
  const left = decimal(before); const right = decimal(after);
  if (!left || !right) return "UNKNOWN";
  const delta = right.minus(left).toDecimalPlaces(places);
  return `${delta.gte(0) ? "+" : ""}${delta.toFixed(places)}`;
};

function scalingPoints(configuration) {
  const settings = configuration.settings;
  const base = decimal(settings.maximumRiskPerTrade);
  const start = decimal(settings.riskReductionStart);
  const end = decimal(settings.riskReductionEnd);
  const minimum = decimal(settings.minimumRiskMultiplier);
  if (!base || !start || !end || !minimum || end.lte(start)) return [];
  return Array.from({ length: 9 }, (_, index) => {
    const dd = end.times(index).div(8);
    let multiplier = new Decimal(1);
    if (settings.scalingEnabled && dd.gt(start)) {
      const rawProgress = dd.minus(start).div(end.minus(start));
      const progress = rawProgress.gt(1) ? new Decimal(1) : rawProgress;
      const factor = settings.scalingCurve === "CONSERVATIVE"
        ? progress.pow(2)
        : settings.scalingCurve === "AGGRESSIVE"
          ? new Decimal(1).minus(new Decimal(1).minus(progress).pow(2))
          : progress;
      const candidate = new Decimal(1).minus(factor.times(new Decimal(1).minus(minimum)));
      multiplier = candidate.lt(minimum) ? minimum : candidate;
    }
    return Object.freeze({ drawdown: text(dd), allowedRisk: text(base.times(multiplier)), multiplier: text(multiplier, 3) });
  });
}

export function createPropRiskImpactPreview(saved, draft) {
  const savedRisk = decimal(saved?.settings?.maximumRiskPerTrade);
  const draftRisk = decimal(draft?.settings?.maximumRiskPerTrade);
  const budget = decimal(draft?.settings?.riskBudget);
  const contractLimit = decimal(draft?.contractRules?.maximumLossLimit);
  const internalLimit = decimal(draft?.settings?.internalMaximumDrawdown);
  const budgetUse = budget && draftRisk && !budget.isZero() ? draftRisk.div(budget).times(100) : null;
  const lossCapacity = budget && draftRisk && !draftRisk.isZero() ? budget.dividedToIntegerBy(draftRisk) : null;
  const protectionMargin = contractLimit && internalLimit ? contractLimit.minus(internalLimit) : null;
  const recoveryRisk = draftRisk ? draftRisk.times(draft.settings.recoveryRiskMultiplier) : null;
  const protectedProfit = decimal(draft?.settings?.profitLockStart)?.times(draft?.settings?.profitLockRatio).div(100) ?? null;
  const valid = validatePropConfiguration(draft).valid;
  return Object.freeze({
    valid,
    beforeRisk: savedRisk ? text(savedRisk) : "UNKNOWN",
    afterRisk: draftRisk ? text(draftRisk) : "UNKNOWN",
    riskDifference: difference(saved?.settings?.maximumRiskPerTrade, draft?.settings?.maximumRiskPerTrade),
    configuredBudget: budget ? text(budget) : "UNKNOWN",
    configuredPerTradeBudgetUse: budgetUse ? text(budgetUse) : "UNKNOWN",
    estimatedLossCapacity: lossCapacity ? lossCapacity.toFixed(0) : "UNKNOWN",
    estimatedMaximumLoss: draftRisk ? text(draftRisk) : "UNKNOWN",
    estimatedPositionSize: "NOT CALCULABLE",
    actualRemainingBudget: "UNKNOWN",
    actualLoss: "UNKNOWN",
    currentDrawdown: "UNKNOWN",
    contractLimit: contractLimit ? text(contractLimit) : "UNKNOWN",
    internalProtectionLimit: internalLimit ? text(internalLimit) : "UNKNOWN",
    protectionMargin: protectionMargin ? text(protectionMargin) : "UNKNOWN",
    protectionState: !protectionMargin ? "UNKNOWN" : protectionMargin.lt(0) ? "INTERNAL LIMIT EXCEEDS CONTRACT" : protectionMargin.lt(1) ? "CAUTION" : "BUFFER AVAILABLE",
    hasSavedConfiguration: Boolean(saved?.savedAt),
    savedCurve: Object.freeze(scalingPoints(saved)),
    draftCurve: Object.freeze(scalingPoints(draft)),
    recoveryAdjustedRisk: recoveryRisk ? text(recoveryRisk) : "UNKNOWN",
    recoveryTrigger: draft?.settings?.recoveryTrigger ?? "UNKNOWN",
    recoveryCompletionThreshold: draft?.settings?.recoveryCompletionThreshold ?? "UNKNOWN",
    reentryEligibility: "NOT CONNECTED",
    profitLockStart: draft?.settings?.profitLockStart ?? "UNKNOWN",
    profitGivebackLimit: draft?.settings?.profitGivebackLimit ?? "UNKNOWN",
    currentProfit: "UNKNOWN",
    protectedProfitScenario: protectedProfit ? text(protectedProfit) : "UNKNOWN",
    profitScenarioSource: "SYNTHETIC PREVIEW",
    contractRuleSource: draft?.contractRuleSource ?? "UNKNOWN",
  });
}

export function propFieldDefinition(key) {
  return fieldByKey.get(key) ?? null;
}

const FIELD_EFFECT_GUIDE = Object.freeze({
  riskBudget: Object.freeze({
    up: "総リスク予算が増え、同じ1取引リスクでも予算使用率が下がり想定損失許容回数が増えます。",
    down: "予算が絞られ、予算使用率が上がり内部保護に早く到達します。",
  }),
  maximumRiskPerTrade: Object.freeze({
    up: "1取引の最大想定損失が増え、予算使用率が上がり許容損失回数が減ります。",
    down: "1取引の損失は小さくなり、同予算で耐えられる連敗数が増えます。",
  }),
  budgetWarningThreshold: Object.freeze({
    up: "警告が出る予算使用率が上がり、警告が遅くなります。",
    down: "より低い使用率で警告が出ます。",
  }),
  budgetProtectionThreshold: Object.freeze({
    up: "内部保護判定に到達する使用率が上がり、保護が遅くなります。",
    down: "より低い使用率で保護判定に入ります。警告値より大きく保つ必要があります。",
  }),
  minimumRemainingBudget: Object.freeze({
    up: "残すべき予算が増え、実測残存予算が既知の場合に到達判定が早まります。",
    down: "予算をより使い切れる想定になります。",
  }),
  scalingEnabled: Object.freeze({
    up: "有効にするとDrawdownに応じて許容リスクが縮小するプレビューになります。",
    down: "無効にするとDrawdown中も一定リスクのプレビューになります。",
  }),
  riskReductionStart: Object.freeze({
    up: "リスク縮小の開始が遅くなります。",
    down: "より浅いDrawdownから縮小が始まります。",
  }),
  riskReductionEnd: Object.freeze({
    up: "最低倍率へ到達するDrawdownが深くなります。",
    down: "より浅いDrawdownで最低倍率へ到達します。",
  }),
  minimumRiskMultiplier: Object.freeze({
    up: "縮小後の最低リスクが高くなります。",
    down: "縮小後の最低リスクが低くなります。",
  }),
  scalingCurve: Object.freeze({
    up: "曲線形状の選択は前提であり、数値の増減ではありません。",
    down: "曲線形状の選択は前提であり、数値の増減ではありません。",
  }),
  internalMaximumDrawdown: Object.freeze({
    up: "内部防御ラインが深くなり、契約上限までの余裕が増えます。",
    down: "内部防御ラインが浅くなり、契約上限に近づきます。",
  }),
  dailyProtectionThreshold: Object.freeze({
    up: "日次内部防御の参考ラインが緩くなります。",
    down: "日次で早めに防御する想定になります。",
  }),
  weeklyProtectionThreshold: Object.freeze({
    up: "週次内部防御の参考ラインが緩くなります。",
    down: "週次で早めに防御する想定になります。",
  }),
  monthlyProtectionThreshold: Object.freeze({
    up: "月次内部防御の参考ラインが緩くなります。",
    down: "月次で早めに防御する想定になります。",
  }),
  emergencyProtectionThreshold: Object.freeze({
    up: "緊急参考ラインが内部最大DDに近づきます。",
    down: "より早い段階で緊急参考ラインに到達します。",
  }),
  profitProtectionEnabled: Object.freeze({
    up: "有効にすると利益保護シナリオを計算します。",
    down: "無効にすると利益保護シナリオを表示しません。",
  }),
  profitLockStart: Object.freeze({
    up: "利益確定の保護開始が遅くなります。",
    down: "より低い利益率から保護を検討します。",
  }),
  profitLockRatio: Object.freeze({
    up: "保護対象と仮定する利益の割合が増えます。",
    down: "保護対象の割合が減ります。",
  }),
  protectedProfitThreshold: Object.freeze({
    up: "保護済みとみなす参考ラインが高くなります。",
    down: "より低い利益で保護済みとみなします。",
  }),
  profitGivebackLimit: Object.freeze({
    up: "許容Givebackが広がります。",
    down: "利益の戻しを小さく抑える想定になります。",
  }),
  recoveryEnabled: Object.freeze({
    up: "有効にするとRecoveryシナリオを計算します。",
    down: "無効にするとRecoveryシナリオを表示しません。",
  }),
  recoveryTrigger: Object.freeze({
    up: "Recoveryシナリオに入るDrawdownが深くなります。",
    down: "より浅いDrawdownでRecoveryシナリオに入ります。",
  }),
  recoveryRiskMultiplier: Object.freeze({
    up: "Recovery中の参考リスクが高くなります。",
    down: "Recovery中の参考リスクが低くなります。",
  }),
  recoveryCompletionThreshold: Object.freeze({
    up: "Recovery完了の参考条件が緩くなります。",
    down: "より厳しい条件でRecovery完了を検討します。",
  }),
  reentryCondition: Object.freeze({
    up: "再開条件の選択は前提であり、数値の増減ではありません。",
    down: "再開条件の選択は前提であり、数値の増減ではありません。",
  }),
  profitTarget: Object.freeze({
    up: "契約上の利益目標が高くなります。",
    down: "契約上の利益目標が低くなります。",
  }),
  dailyLossLimit: Object.freeze({
    up: "契約上の日次損失上限が緩くなります。",
    down: "契約上の日次損失上限が厳しくなります。",
  }),
  maximumLossLimit: Object.freeze({
    up: "契約上の最大損失上限が緩くなり、内部防御との余裕が増えます。",
    down: "契約上限が厳しくなり、内部防御との余裕が減ります。",
  }),
  minimumTradingDays: Object.freeze({
    up: "契約上の最低取引日数が増えます。",
    down: "契約上の最低取引日数が減ります。",
  }),
  perTradeProfitCap: Object.freeze({
    up: "1取引あたりの利益上限が緩くなります。",
    down: "1取引あたりの利益上限が厳しくなります。",
  }),
  maximumTotalMargin: Object.freeze({
    up: "契約上の総Margin上限が緩くなります。",
    down: "契約上の総Margin上限が厳しくなります。",
  }),
  dayBoundaryTimezone: Object.freeze({
    up: "Timezone選択は前提であり、数値の増減ではありません。",
    down: "Timezone選択は前提であり、数値の増減ではありません。",
  }),
  breachPolicy: Object.freeze({
    up: "Breach時の扱いの選択は前提であり、数値の増減ではありません。",
    down: "Breach時の扱いの選択は前提であり、数値の増減ではありません。",
  }),
});

const DEFAULT_EFFECT_GUIDE = Object.freeze({
  up: "値を上げた場合のプレビュー再計算結果を表示します。",
  down: "値を下げた場合のプレビュー再計算結果を表示します。",
});

export function propFieldEffectGuide(key) {
  return FIELD_EFFECT_GUIDE[key] ?? DEFAULT_EFFECT_GUIDE;
}

export function isPropConfigurationDirty(saved, draft) {
  if (!saved || !draft) return false;
  return JSON.stringify({ settings: saved.settings, contractRules: saved.contractRules })
    !== JSON.stringify({ settings: draft.settings, contractRules: draft.contractRules });
}

export function clonePropConfiguration(configuration) {
  return clone(configuration);
}

const BACKEND_CONTRACT_VERIFICATION = Object.freeze({
  VERIFIED: "CONTRACT_VERIFIED",
  UNVERIFIED: "USER_ENTERED_UNVERIFIED",
  UNKNOWN: "CONTRACT_UNKNOWN",
});

export function isBackendConfigurationPersisted(configuration) {
  return Boolean(
    configuration
    && Number.isInteger(configuration.configurationRevision)
    && configuration.configurationRevision > 0
    && configuration.configurationStatus
    && configuration.configurationStatus !== "NOT_CONFIGURED",
  );
}

export function createBackendWritePayload(draft, expectedRevision, accountId = PROP_ACCOUNT_UNLINKED) {
  return Object.freeze({
    providerId: draft.profile.provider,
    challengeId: draft.profile.challenge,
    phaseId: draft.profile.phase,
    accountId: accountId || PROP_ACCOUNT_UNLINKED,
    expectedRevision: Number.isInteger(expectedRevision) ? expectedRevision : 0,
    contractRules: clone(draft.contractRules),
    userPreferences: clone(draft.settings),
  });
}

function mergeBackendContractRules(base, backendRules) {
  if (!backendRules || typeof backendRules !== "object") return { ...base };
  const merged = { ...base };
  for (const field of PROP_CONTRACT_FIELDS) {
    if (!Object.hasOwn(backendRules, field.key)) continue;
    const value = backendRules[field.key];
    if (field.type === "select") {
      if (field.options.includes(value)) {
        merged[field.key] = value;
      } else if (value === "UNKNOWN" && field.options.includes("PROVIDER_DEFINED_UNKNOWN")) {
        merged[field.key] = "PROVIDER_DEFINED_UNKNOWN";
      }
      continue;
    }
    const parsed = decimal(value);
    if (parsed && parsed.gte(field.min) && parsed.lte(field.max)) {
      merged[field.key] = String(value);
    }
  }
  return merged;
}

export function applyBackendConfiguration(profile, backendConfiguration) {
  if (!backendConfiguration || typeof backendConfiguration !== "object") {
    return createDefaultPropConfiguration(profile);
  }
  const profileKey = createPropProfileKey(profile);
  const defaults = createDefaultPropConfiguration(profile);
  const persisted = isBackendConfigurationPersisted(backendConfiguration);
  const verification = backendConfiguration?.contract?.verificationStatus ?? "UNKNOWN";
  const contractRules = mergeBackendContractRules(
    defaults.contractRules,
    backendConfiguration.contractRules,
  );
  const settings = {
    ...defaults.settings,
    ...(backendConfiguration.userPreferences ?? {}),
  };
  const candidate = {
    schemaVersion: PROP_CONFIGURATION_SCHEMA_VERSION,
    profile: { ...profile },
    profileKey,
    revision: persisted ? backendConfiguration.configurationRevision : 0,
    savedAt: persisted ? backendConfiguration.updatedAt ?? null : null,
    configurationSource: persisted ? "BACKEND_SAVED" : "SYNTHETIC_PREVIEW_DEFAULT",
    runtimeApplication: "NOT_CONNECTED",
    configurationStatus: backendConfiguration.configurationStatus ?? "NOT_CONFIGURED",
    contractVerificationStatus: verification,
    accountId: backendConfiguration.accountId ?? PROP_ACCOUNT_UNLINKED,
    contractRules,
    settings,
    contractRuleSource: BACKEND_CONTRACT_VERIFICATION[verification] ?? "CONTRACT_UNKNOWN",
  };
  return validatePropConfiguration(candidate).valid
    ? Object.freeze(clone(candidate))
    : Object.freeze(clone({ ...defaults, configurationStatus: "NOT_CONFIGURED" }));
}

export function readLegacyPropConfiguration(storage, profile) {
  const legacy = loadPropConfiguration(storage, profile);
  return legacy?.savedAt ? legacy : null;
}

export function createLegacyMigrationCandidate(legacy, profile, accountId = PROP_ACCOUNT_UNLINKED) {
  if (!legacy?.savedAt) return null;
  const sameProfile = ["provider", "challenge", "phase"].every(
    (key) => legacy.profile?.[key] === profile[key],
  );
  if (!sameProfile) return null;
  return Object.freeze({
    provider: profile.provider,
    challenge: profile.challenge,
    phase: profile.phase,
    accountId: accountId || PROP_ACCOUNT_UNLINKED,
    sourceRevision: legacy.revision,
    draft: Object.freeze(clone({
      ...legacy,
      profile: { ...profile },
      profileKey: createPropProfileKey(profile),
    })),
  });
}
