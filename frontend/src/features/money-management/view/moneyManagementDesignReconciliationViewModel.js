const text = (value, fallback = "UNKNOWN") => (
  value === null || value === undefined || value === "" ? fallback : String(value)
);

const frozenRows = (rows) => Object.freeze(rows.map((row) => Object.freeze(row)));

const EFFECT_DEFINITIONS = Object.freeze([
  ["riskPerTradePercent", "Risk Per Trade", "Caps the configured risk budget used for the next entry sizing decision."],
  ["dailyBlockPercent", "Daily Loss", "Backend decision reasons can block new entries at the configured daily loss limit."],
  ["weeklyBlockPercent", "Weekly Loss", "Backend decision reasons can block new entries at the configured weekly loss limit."],
  ["monthlyBlockPercent", "Monthly Loss", "Configures the monthly entry block threshold; changing it does not clear an existing block."],
  ["maximumDrawdownPercent", "Maximum Drawdown", "Defines the configured drawdown budget for MM governance."],
  ["totalExposurePercent", "Exposure", "Caps aggregate gross notional exposure relative to equity."],
  ["maximumPositionNotional", "Position Sizing", "Provides an absolute notional ceiling alongside risk and exposure constraints."],
  ["smallAccountMinimumContractMode", "Small Account", "Enables the persisted minimum-contract profile; runtime effectiveness remains separately reported."],
  [null, "Kelly Criterion", "NOT IMPLEMENTED / NOT CALIBRATED. No Kelly allocation is applied."],
  [null, "Balsara Risk of Ruin", "NOT IMPLEMENTED / NOT CALIBRATED. No probability is presented."],
  ["maximumDrawdownPercent", "Account Survival", "Combines configured loss budgets with current runtime risk state when authoritative data exists.", "accountSurvival"],
  ["compoundingEnabled", "Advanced MM", "Compounding is persisted independently; unsupported advanced controls remain UNKNOWN."],
]);

function inactiveRules(configuration) {
  const rows = ["KELLY NOT_CONNECTED", "BALSARA NOT_CONNECTED", "PROP CONTRACT NOT_CONNECTED"];
  if (configuration?.enabled !== true) rows.push("BASIC MM OFF");
  if (configuration?.smallAccountMinimumContractMode !== true) rows.push("SMALL ACCOUNT OFF");
  if (configuration?.compoundingEnabled !== true) rows.push("COMPOUNDING OFF");
  return rows;
}

export function createMoneyManagementDesignReconciliationViewModel({
  current,
  status = null,
  configuration = null,
  draft = null,
  interaction = null,
} = {}) {
  const isProp = current?.isProp === true;
  const isCurrent = current?.decisionAuthority === "CURRENT_EVALUATION";
  const blockReasons = isCurrent && Array.isArray(status?.blockReasons) ? status.blockReasons : [];
  const warningReasons = isCurrent && Array.isArray(status?.warningReasons) ? status.warningReasons : [];
  const holdReasons = isCurrent && Array.isArray(status?.holdReasons) ? status.holdReasons : [];
  const active = Array.isArray(current?.activeRules) ? current.activeRules : [];
  const inactive = inactiveRules(configuration);
  const preview = current?.editingPreview ?? { active: false, fields: [] };

  const summary = frozenRows([
    { label: "Viewing Profile", value: current?.profileLabel ?? "UNKNOWN", tone: "profile" },
    { label: "Saved Profile", value: isProp ? "NOT_CONNECTED" : configuration ? "NORMAL TRADING" : "UNKNOWN", tone: configuration ? "safe" : "unknown" },
    { label: "Effective Runtime Profile", value: isProp ? "NOT_CONNECTED" : isCurrent ? "NORMAL TRADING" : "UNKNOWN", tone: isCurrent && !isProp ? "safe" : "unknown" },
    { label: "MM Status", value: current?.mmStatus ?? "UNKNOWN", tone: current?.statusLabel?.tone ?? "unknown" },
    { label: "Active Rules", value: String(active.length), tone: active.length ? "safe" : "unknown" },
    { label: "Inactive Rules", value: String(inactive.length), tone: "muted" },
    { label: "Configuration Revision", value: isProp ? "N/A" : text(configuration?.revision), tone: "muted" },
    { label: "Saved Status", value: isProp ? "NOT_CONNECTED" : configuration ? `${configuration.source} / REV ${configuration.revision}` : "UNKNOWN", tone: configuration ? "safe" : "unknown" },
    { label: "Effective Status", value: isProp ? "NOT_CONNECTED" : isCurrent ? "CURRENT_RUNTIME" : "UNKNOWN", tone: isCurrent && !isProp ? "safe" : "unknown" },
    { label: "Last Updated", value: isProp ? "UNKNOWN" : text(configuration?.updatedAt ?? status?.generatedAt), tone: "muted" },
    { label: "Active Blockers", value: isCurrent ? String(blockReasons.length) : "UNKNOWN", tone: blockReasons.length ? "danger" : isCurrent ? "safe" : "unknown" },
    { label: "Warnings", value: isCurrent ? String(warningReasons.length) : "UNKNOWN", tone: warningReasons.length ? "caution" : isCurrent ? "safe" : "unknown" },
  ]);

  const effects = isProp
    ? frozenRows([{
        id: "prop-contract",
        label: "PROP Contract / Account Survival",
        configured: "NOT_CONNECTED",
        preview: "NOT_CONNECTED",
        effect: "Contract rules are read-only and are not connected to MM or Execution Authority.",
        authority: "PROP_VIEW_ONLY",
      }])
    : frozenRows(EFFECT_DEFINITIONS.map(([key, label, effect, id]) => ({
        id: id ?? key ?? label.toLowerCase().replaceAll(" ", "-"),
        label,
        configured: key ? text(configuration?.[key]) : "NOT_CONNECTED",
        preview: key ? text(draft?.[key] ?? configuration?.[key]) : "NOT_CONNECTED",
        effect,
        authority: key ? "SETTING PREVIEW / BACKEND RUNTIME WINS" : "NOT_CONNECTED",
      })));

  const ruleInteraction = frozenRows([
    { label: "Active Rules", value: active.length ? active.join(" · ") : "UNKNOWN" },
    { label: "Limiting Rule", value: isProp ? "PROP AUTHORITY NOT_CONNECTED" : current?.rootBlocker !== "NONE" ? current?.rootBlocker : "NONE REPORTED BY RUNTIME" },
    { label: "Effective Risk Budget", value: isProp ? "NOT_CONNECTED" : text(status?.metrics?.riskBudgetRemaining), unit: "USDT" },
    { label: "Effective Size Limit", value: isProp ? "NOT_CONNECTED" : text(configuration?.maximumPositionNotional), unit: "USDT" },
    { label: "Block Reason", value: blockReasons[0] ?? holdReasons[0] ?? "NONE REPORTED" },
    { label: "Reduction Reason", value: warningReasons[0] ?? text(status?.recommendedAction, "NONE REPORTED") },
  ]);

  return Object.freeze({
    summary,
    activeRules: Object.freeze([...active]),
    inactiveRules: Object.freeze(inactive),
    blockers: Object.freeze([...blockReasons]),
    warnings: Object.freeze([...warningReasons]),
    holds: Object.freeze([...holdReasons]),
    effects,
    ruleInteraction,
    preview: Object.freeze({
      active: preview.active === true,
      status: interaction?.configuration?.draftStatus ?? "UNKNOWN",
      saveDisabledReason: interaction?.configuration?.saveDisabledReason ?? null,
      rows: frozenRows((preview.fields ?? []).map((row) => ({
        key: row.key,
        label: row.label,
        current: row.configured,
        preview: row.preview,
        authority: "EDITING_PREVIEW / NOT SAVED / NOT EFFECTIVE",
      }))),
    }),
    note: "UI preview never overrides Backend MM Authority. SAVED, EFFECTIVE, CURRENT and HISTORICAL remain separate.",
  });
}
