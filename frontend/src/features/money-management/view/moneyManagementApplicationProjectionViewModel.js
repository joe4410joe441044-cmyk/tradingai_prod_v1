const UNKNOWN = "UNKNOWN";
const NOT_CONNECTED = "NOT_CONNECTED";

const ROW_DEFINITIONS = Object.freeze([
  Object.freeze({ key: "riskPerTradePercent", currentKey: "riskPerTrade", label: "Risk Per Trade", unit: "%" }),
  Object.freeze({ key: "dailyBlockPercent", currentKey: "dailyLoss", label: "Daily Loss", unit: "%" }),
  Object.freeze({ key: "weeklyBlockPercent", currentKey: "weeklyLoss", label: "Weekly Loss", unit: "%" }),
  Object.freeze({ key: "monthlyBlockPercent", currentKey: "monthlyLoss", label: "Monthly Loss", unit: "%" }),
  Object.freeze({ key: "maximumDrawdownPercent", currentKey: "maximumDrawdown", label: "Maximum Drawdown", unit: "%" }),
  Object.freeze({ key: "totalExposurePercent", currentKey: "exposure", label: "Exposure", unit: "%" }),
  Object.freeze({ key: "maximumLeverage", currentKey: "leverage", label: "Maximum Leverage", unit: "x" }),
  Object.freeze({ key: "maximumDrawdownPercent", currentKey: null, label: "Account Survival Budget", unit: "%", derived: true }),
]);

const PROJECTION_DEFINITIONS = Object.freeze([
  Object.freeze({ key: "riskPerTradePercent", label: "Theoretical Risk / Trade" }),
  Object.freeze({ key: "dailyBlockPercent", label: "Daily Loss Budget" }),
  Object.freeze({ key: "weeklyBlockPercent", label: "Weekly Loss Budget" }),
  Object.freeze({ key: "monthlyBlockPercent", label: "Monthly Loss Budget" }),
  Object.freeze({ key: "maximumDrawdownPercent", label: "Maximum Drawdown Budget" }),
  Object.freeze({ key: "totalExposurePercent", label: "Exposure Ceiling" }),
]);

function text(value, fallback = UNKNOWN) {
  return value === null || value === undefined || value === ""
    ? fallback
    : String(value);
}

function finiteDecimal(value) {
  if (typeof value !== "string" && typeof value !== "number") return null;
  if (String(value).trim() === "") return null;
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : null;
}

function money(value) {
  return Number.isFinite(value) ? value.toFixed(2) : UNKNOWN;
}

function decimalDifference(saved, editing, unit) {
  const before = finiteDecimal(saved);
  const after = finiteDecimal(editing);
  if (before === null || after === null) return UNKNOWN;
  const difference = after - before;
  const prefix = difference > 0 ? "+" : "";
  return `${prefix}${difference.toFixed(2)}${unit === "%" ? "pt" : unit}`;
}

function effectiveValue(current, currentKey) {
  if (!currentKey || current?.isProp === true) return UNKNOWN;
  const row = current?.fields?.find((candidate) => candidate.key === currentKey);
  return text(row?.effective);
}

function settingState(configuration, current, definition) {
  if (current?.isProp === true) return NOT_CONNECTED;
  if (!configuration) return UNKNOWN;
  if (definition.derived) return "READ ONLY";
  if (configuration.enabled === false) return "OFF";
  return configuration.enabled === true ? "ON" : UNKNOWN;
}

function changeConsequence(key, before, after) {
  const saved = finiteDecimal(before);
  const editing = finiteDecimal(after);
  if (saved === null || editing === null || saved === editing) return null;
  const increased = editing > saved;
  const messages = {
    riskPerTradePercent: increased
      ? "1取引あたりの理論上のリスク予算が増加します。条件を満たす場合は許容サイズが増える可能性がありますが、損失額も増加する可能性があります。"
      : "1取引あたりの理論上のリスク予算が減少します。損失抑制が強まる一方、許容ポジションが小さくなる可能性があります。",
    dailyBlockPercent: increased
      ? "日次損失の許容上限が拡大します。取引継続余地は増えますが、日次損失額も増加する可能性があります。"
      : "日次損失の許容上限が小さくなり、日次取引停止条件へ早く到達する可能性があります。",
    weeklyBlockPercent: increased
      ? "週次損失予算が拡大します。週次の保護余地より取引継続を優先する設定変更です。"
      : "週次損失予算が縮小し、週単位の口座保護が早く作動する可能性があります。",
    monthlyBlockPercent: increased
      ? "月次損失予算が拡大します。保存しても既存のRuntime blockは解除されません。"
      : "月次損失予算が縮小し、月次の新規エントリー制限が早まる可能性があります。",
    maximumDrawdownPercent: increased
      ? "最大DDの許容範囲が拡大します。取引継続余地は増えますが、口座保護バッファは小さくなります。"
      : "最大DDの許容範囲が縮小し、取引停止や新規エントリー制限が早期に発生する可能性があります。",
    totalExposurePercent: increased
      ? "総エクスポージャー上限が拡大し、同時保有余地と集中リスクが増える可能性があります。"
      : "総エクスポージャー上限が縮小し、集中リスクは抑制されますが複数保有が制限される可能性があります。",
    maximumLeverage: increased
      ? "設定上の最大レバレッジが上がります。実際の適用値はRuntime・取引所・注文条件を優先します。"
      : "設定上の最大レバレッジが下がり、許容サイズが制限される可能性があります。",
  };
  return Object.freeze({
    key,
    kind: "CONFIGURATION EFFECT",
    text: messages[key] ?? "設定値が変更されています。実際の効果はBackend Runtime Authorityを優先します。",
  });
}

function projectedAmount(capital, value) {
  const percent = finiteDecimal(value);
  if (capital === null || percent === null) return UNKNOWN;
  return money(capital * percent / 100);
}

export function createMoneyManagementApplicationProjectionViewModel({
  current = null,
  status = null,
  configuration = null,
  draft = null,
  interaction = null,
} = {}) {
  const isProp = current?.isProp === true;
  const isCurrent = !isProp && current?.decisionAuthority === "CURRENT_EVALUATION";
  const previewRows = current?.editingPreview?.fields ?? [];
  const pendingCount = isProp ? 0 : previewRows.length;
  const source = text(configuration?.source);
  const freshness = text(current?.freshness);
  const capital = isCurrent ? finiteDecimal(status?.metrics?.equity) : null;

  const settings = ROW_DEFINITIONS.map((definition) => {
    const saved = isProp ? NOT_CONNECTED : text(configuration?.[definition.key]);
    const editing = isProp ? NOT_CONNECTED : text(draft?.[definition.key] ?? configuration?.[definition.key]);
    const changed = !isProp && saved !== editing;
    return Object.freeze({
      ...definition,
      state: settingState(configuration, current, definition),
      saved,
      effective: isProp ? NOT_CONNECTED : effectiveValue(current, definition.currentKey),
      editing,
      changed,
      difference: changed ? decimalDifference(saved, editing, definition.unit) : "—",
      source: isProp ? "PROP_CONTRACT_AUTHORITY" : source,
      freshness,
    });
  });

  const projections = isProp
    ? [Object.freeze({
        key: "prop-not-connected",
        label: "PROP Projection",
        saved: NOT_CONNECTED,
        editing: NOT_CONNECTED,
        difference: NOT_CONNECTED,
        unit: null,
        authority: "NOT_CONNECTED",
      })]
    : PROJECTION_DEFINITIONS.map((definition) => {
        const saved = projectedAmount(capital, configuration?.[definition.key]);
        const editing = projectedAmount(capital, draft?.[definition.key] ?? configuration?.[definition.key]);
        const before = finiteDecimal(saved);
        const after = finiteDecimal(editing);
        return Object.freeze({
          ...definition,
          saved,
          editing,
          difference: before === null || after === null
            ? UNKNOWN
            : `${after - before >= 0 ? "+" : ""}${money(after - before)}`,
          unit: "USDT",
          authority: capital === null ? "CAPITAL UNKNOWN / PROJECTED USDT VALUE UNAVAILABLE" : "THEORETICAL PROJECTION / NOT RUNTIME EFFECT",
        });
      });

  if (!isProp) {
    const savedDrawdown = projectedAmount(capital, configuration?.maximumDrawdownPercent);
    const editingDrawdown = projectedAmount(capital, draft?.maximumDrawdownPercent ?? configuration?.maximumDrawdownPercent);
    const savedBuffer = capital === null || finiteDecimal(savedDrawdown) === null
      ? UNKNOWN
      : money(capital - finiteDecimal(savedDrawdown));
    const editingBuffer = capital === null || finiteDecimal(editingDrawdown) === null
      ? UNKNOWN
      : money(capital - finiteDecimal(editingDrawdown));
    projections.push(Object.freeze({
      key: "survivalBuffer",
      label: "Theoretical Survival Buffer",
      saved: savedBuffer,
      editing: editingBuffer,
      difference: finiteDecimal(savedBuffer) === null || finiteDecimal(editingBuffer) === null
        ? UNKNOWN
        : `${finiteDecimal(editingBuffer) - finiteDecimal(savedBuffer) >= 0 ? "+" : ""}${money(finiteDecimal(editingBuffer) - finiteDecimal(savedBuffer))}`,
      unit: "USDT",
      authority: capital === null ? "CAPITAL UNKNOWN / PROJECTED USDT VALUE UNAVAILABLE" : "THEORETICAL PROJECTION / EQUITY LESS MAXIMUM DD BUDGET",
    }));
    projections.push(Object.freeze({
      key: "runtimeRiskBudgetRemaining",
      label: "Remaining Risk Budget (Runtime)",
      saved: isCurrent ? text(status?.metrics?.riskBudgetRemaining) : UNKNOWN,
      editing: "NOT PROJECTED",
      difference: "NOT PROJECTED",
      unit: "USDT",
      authority: "RUNTIME EFFECT / EDITING PREVIEW DOES NOT OVERRIDE",
    }));
  }

  const consequences = isProp
    ? [Object.freeze({ kind: "NOT_CONNECTED", text: "PROP Contract Authorityは未接続です。表示プロファイルの切替はRuntimeや注文Authorityを変更しません。" })]
    : ROW_DEFINITIONS
        .filter((definition) => !definition.derived)
        .map((definition) => changeConsequence(
          definition.key,
          configuration?.[definition.key],
          draft?.[definition.key] ?? configuration?.[definition.key],
        ))
        .filter(Boolean);

  if (!consequences.length) {
    consequences.push(Object.freeze({
      kind: "CONFIGURATION EFFECT",
      text: "未保存の変更はありません。現在の保存値を基準に数学的Previewを表示しています。",
    }));
  }

  const fieldErrors = interaction?.configuration?.fieldErrors ?? {};
  const errorCount = Object.values(fieldErrors).filter(Boolean).length;
  return Object.freeze({
    title: "MM CONFIGURATION APPLICATION & EFFECT PROJECTION",
    titleJa: "MM設定適用状況・変更後の予測効果",
    application: Object.freeze({
      profile: current?.profileLabel ?? UNKNOWN,
      saved: isProp ? NOT_CONNECTED : configuration ? `YES / REVISION ${text(configuration.revision)}` : UNKNOWN,
      savedRevision: isProp ? "N/A" : text(configuration?.revision),
      effectiveProfile: isProp ? NOT_CONNECTED : isCurrent ? "NORMAL TRADING" : UNKNOWN,
      effectiveStatus: isProp ? NOT_CONNECTED : isCurrent ? "CURRENT_RUNTIME" : UNKNOWN,
      pendingChanges: isProp ? NOT_CONNECTED : `${pendingCount} UNSAVED CHANGE${pendingCount === 1 ? "" : "S"}`,
      lastSaved: isProp ? UNKNOWN : text(configuration?.updatedAt),
      lastRuntimeConfirmation: isCurrent ? text(status?.generatedAt) : UNKNOWN,
    }),
    settings: Object.freeze(settings),
    preview: Object.freeze({ active: pendingCount > 0, count: pendingCount }),
    projection: Object.freeze({
      capital: capital === null ? UNKNOWN : money(capital),
      capitalSource: capital === null ? "CAPITAL UNKNOWN" : "MM_RUNTIME metrics.equity",
      rows: Object.freeze(projections),
    }),
    consequences: Object.freeze(consequences),
    validation: Object.freeze({
      valid: !isProp && Boolean(configuration) && errorCount === 0,
      errorCount,
      status: isProp ? NOT_CONNECTED : errorCount ? `${errorCount} INVALID FIELD${errorCount === 1 ? "" : "S"}` : configuration ? "VALID DRAFT" : UNKNOWN,
    }),
    authority: Object.freeze([
      isProp ? "PROP_CONTRACT_AUTHORITY / NOT_CONNECTED" : `CONFIGURATION SOURCE ${source}`,
      `FRESHNESS ${freshness}`,
      "SAVED ≠ EFFECTIVE ≠ EDITING PREVIEW",
      "Backend Runtime Authority wins",
    ]),
  });
}
