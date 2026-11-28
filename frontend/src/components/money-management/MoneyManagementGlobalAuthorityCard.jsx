import {
  MONEY_MANAGEMENT_EFFECTIVE_RULES,
  MONEY_MANAGEMENT_QUARANTINED_RULES,
} from "../../features/money-management/contracts/moneyManagementContracts.js";

const RULE_LABEL = Object.freeze({
  dailyLoss: "Daily Loss Limit",
  weeklyLoss: "Weekly Loss Limit",
  monthlyLoss: "Monthly Loss Limit",
  maximumDrawdown: "Maximum Drawdown",
  riskPerTrade: "Maximum Loss Per Trade / Risk Per Trade",
  totalExposure: "Total Exposure Limit",
  singleSymbolExposure: "Single Symbol Exposure",
  maximumPositionNotional: "Maximum Position Notional",
  maximumLeverage: "Maximum Leverage",
  compounding: "Compounding",
  smallAccount: "Small Account Minimum Contract",
});

const QUARANTINED_LABEL = Object.freeze({
  profitLock: "Profit Lock",
  cooldowns: "Cooldowns",
  recoveryMultipliers: "Recovery Multipliers",
  multiBot: "Multi Bot",
});

function SavedState({ state }) {
  if (!state) return <span data-state="UNKNOWN">UNKNOWN</span>;
  return <span data-state={state}>{state}</span>;
}

export default function MoneyManagementGlobalAuthorityCard({
  configuration,
  draft,
  moneyManagement,
}) {
  const authority = configuration?.authority ?? null;
  const rules = draft?.rules ?? authority?.rules ?? null;
  const globalEnabled = typeof draft?.enabled === "boolean"
    ? draft.enabled
    : configuration?.enabled === true;
  const needsReconfirmation = authority?.needsReconfirmation === true;
  const savedLabel = needsReconfirmation
    ? "UNKNOWN"
    : globalEnabled
      ? "ON"
      : "OFF";
  const readOnly = moneyManagement.isReadOnlyPreview === true;
  const disabled = readOnly || !moneyManagement.updateConfigurationDraft;

  const setGlobal = (enabled) => {
    if (disabled) return;
    // Always send the saved rule switches together with the global switch so
    // the backend records an explicit authority decision and never invents
    // per-rule ON/OFF choices.
    moneyManagement.updateConfigurationDraft({
      enabled,
      ...(rules ? { rules: { ...rules } } : {}),
    });
  };
  const setRule = (key) => {
    if (disabled || !rules) return;
    moneyManagement.updateConfigurationDraft({
      rules: { ...rules, [key]: rules[key] !== true },
    });
  };

  return (
    <section
      aria-label="Global Money Management authority"
      className="mm-global-authority"
      data-mm-global-authority={globalEnabled ? "ON" : "OFF"}
    >
      <div className="mm-global-authority__header">
        <div>
          <span className="mm-global-authority__eyebrow">GLOBAL MONEY MANAGEMENT</span>
          <h2>{needsReconfirmation ? "UNKNOWN — RECONFIRM REQUIRED" : globalEnabled ? "ENABLED" : "DISABLED"}</h2>
        </div>
        <div className="mm-global-authority__switch" role="group" aria-label="Global Money Management switch">
          <button
            aria-pressed={globalEnabled === false}
            disabled={disabled}
            onClick={() => setGlobal(false)}
            type="button"
          >OFF</button>
          <button
            aria-pressed={globalEnabled === true}
            disabled={disabled}
            onClick={() => setGlobal(true)}
            type="button"
          >ON</button>
        </div>
      </div>

      <div className="mm-global-authority__provenance">
        <div>
          <span>SAVED STATUS</span>
          <strong data-state={savedLabel}>{savedLabel}</strong>
        </div>
        <div>
          <span>RUNTIME EFFECTIVE</span>
          <strong data-state="UNKNOWN">{authority?.runtimeEffective ?? "UNKNOWN"}</strong>
        </div>
        <div>
          <span>AUTHORITY SOURCE</span>
          <strong>{authority?.source ?? "UNKNOWN"}</strong>
        </div>
        <div>
          <span>ACTIVE RULES</span>
          <strong>{authority?.effectiveRules?.length ?? 0}</strong>
        </div>
      </div>

      {needsReconfirmation && (
        <div className="mm-operation-notice mm-operation-notice--danger" role="alert">
          <strong>RECONFIRMATION REQUIRED（再確認が必要）</strong>
          <p>
            Saved thresholds exist but no explicit ON/OFF choice was recorded.
            They are not treated as an explicit ENABLE or DISABLE. Choose the
            global switch and each rule deliberately.
          </p>
        </div>
      )}

      {!globalEnabled && (
        <div className="mm-operation-notice mm-operation-notice--danger" role="alert">
          <strong>MONEY MANAGEMENT DISABLED</strong>
          <p>
            MMによる損失制限・資金管理は適用されません。MM以外の取引条件を満たす場合、
            取引できます。損失管理はユーザー自身の判断となります。
          </p>
          <p>
            Stop Loss / Take Profit / Trailing Stop / Manual Close /
            Emergency Stop は無効化されません。
          </p>
        </div>
      )}

      <div className="mm-global-authority__rules">
        <h3>ACTIVE RULES（個別ルール）</h3>
        {(rules ? MONEY_MANAGEMENT_EFFECTIVE_RULES : []).map((key) => {
          const saved = rules[key] === true;
          const state = authority?.ruleStates?.[key] ?? "UNKNOWN";
          return (
            <label className="mm-global-authority__rule" key={key}>
              <span>{RULE_LABEL[key] ?? key}</span>
              <span className="mm-global-authority__rule-meta">
                SAVED <SavedState state={saved ? "ON" : "OFF"} />
                {" "}STATE <SavedState state={state} />
              </span>
              <button
                aria-pressed={saved}
                disabled={disabled || !globalEnabled}
                onClick={() => setRule(key)}
                type="button"
              >{saved ? "ON" : "OFF"}</button>
            </label>
          );
        })}
        {!rules && (
          <p className="mm-current-field__note">
            Rule-level authority is unavailable in this response. No rule is
            presented as active.
          </p>
        )}
      </div>

      <details className="mm-global-authority__quarantine">
        <summary>SAVED BUT NOT EFFECTIVE（未接続設定）</summary>
        <p>
          これらの設定は保存対象ですが、現在のRuntimeで適用されません。
          EFFECTIVEとして表示しません。
        </p>
        <ul>
          {MONEY_MANAGEMENT_QUARANTINED_RULES.map((key) => (
            <li key={key}>
              {QUARANTINED_LABEL[key] ?? key}
              {" "}
              <SavedState
                state={rules?.[key] === true ? "SAVED_ON_NOT_EFFECTIVE" : "OFF"}
              />
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}
