import Decimal from "decimal.js-light";
import { formatProtectionRate } from "./propProtectionModel.js";

export const PROP_ACCOUNT_TYPES = { TRIAL: "FREE_TRIAL", PAID: "PAID_CHALLENGE" };

export const PROP_SCENARIOS = {
    normal: "NORMAL CONDITION",
    warning: "WARNING CONDITION",
    entry: "ENTRY BLOCK CONDITION",
    position: "POSITION PROTECTION CONDITION",
    dailyReset: "DAILY RESET",
    maximum: "MAX LOSS STOP",
    unknown: "UNKNOWN DATA",
};

const unknown = "UNKNOWN";
export const unknownPropRuntime = { status: "UNKNOWN", observed: false };

export function projectHyroHistory(model, now = Date.now()) {
    if (model?.readKind !== "SAVED_SNAPSHOT" || model.notLiveObservation !== true
        || model.source?.provider !== "HYRO_OFFICIAL_MCP_READ_ONLY"
        || model.decisionOnly?.orderSent !== false
        || model.target?.provider !== "HYRO" || model.target.executionVenue !== "HYRO_MCP"
        || model.target.stagePresent !== true
        || model.target?.accountScope !== "CURRENT_TRIAL_ONLY" || model.target.binding !== "BOUND"
        || model.target.identityVerified !== true || !Number.isFinite(Date.parse(model.observedAt)) || Date.parse(model.observedAt) > now) return null;
    return {
        observedAt: model.observedAt,
        freshness: model.stale || now - Date.parse(model.observedAt) > 900_000 ? "STALE" : "HISTORICAL",
        stage: ["evaluation", "funded"].includes(model.target.stageType) ? model.target.stageType : null,
        equity: model.account?.equity ?? null,
        reportedLoss: model.account?.currentLoss ?? null,
    };
}

export function projectPropRuntime(payload) {
    // The Task 5 API serves an isolated PAPER engine. Its active states cannot
    // be attributed to a HyroTrader account without a verified external binding.
    if (payload?.runtimeApplicationStatus !== "NOT_APPLIED") return unknownPropRuntime;
    return { status: "NOT_APPLIED", observed: true };
}

function authorityView(trial, configuration) {
    if (trial) return {
        configurationStatus: "UNVERIFIABLE · DRAFT ONLY",
        validationStatus: "UNVERIFIABLE",
        savedLocally: false,
        validated: false,
    };
    const validation = configuration?.validation ?? unknown;
    const saved = Boolean(configuration?.saved);
    const dirty = Boolean(configuration?.dirty);
    const rulesChanged = Boolean(configuration?.rulesChanged);
    let configurationStatus = "NO SAVED CONFIGURATION";
    if (saved && rulesChanged) configurationStatus = "SAVED LOCALLY · REVIEW REQUIRED";
    else if (saved && dirty) configurationStatus = "SAVED LOCALLY · UNSAVED CHANGES";
    else if (saved) configurationStatus = "SAVED LOCALLY";
    return {
        configurationStatus,
        validationStatus: validation,
        savedLocally: saved && !dirty && !rulesChanged,
        validated: saved && !dirty && !rulesChanged && (validation === "VALID" || validation === "WARNING"),
    };
}

export function createPropIntegration({ accountType, paidContract, protection, history, runtime, scenario, configuration }) {
    const trial = accountType === PROP_ACCOUNT_TYPES.TRIAL;
    const contract = trial ? null : paidContract;
    const selection = {
        providerId: "hyrotrader", accountType,
        challengeId: trial ? null : contract.program.id,
        contractVersionId: contract?.version?.id ?? null,
        accountSize: contract?.size?.amount ?? null,
        accountCurrency: contract?.size?.denomination ?? null,
        phaseId: contract?.phase.id ?? null,
        propAccountId: null,
    };
    const accountDataStatus = trial ? (history ? history.freshness : unknown) : "UNVERIFIED";
    return {
        schemaVersion: "tradingai-prop-ui-context/v1",
        connectionStatus: "NOT_CONNECTED",
        selection,
        selectedContractContext: selection,
        verifiedAccountContext: trial && history ? {
            kind: "HISTORICAL_TRIAL", observedAt: history.observedAt, freshness: history.freshness, current: false,
        } : null,
        runtimeEffectiveContext: null,
        currentAccountData: {
            balance: null, equity: null, realizedPnl: null, unrealizedPnl: null, fees: null, currency: null,
        },
        contractRuleStatus: contract ? "PUBLIC_REFERENCE · UNVERIFIED CONTRACT" : "UNVERIFIED",
        accountDataStatus,
        dataQuality: accountDataStatus,
        ...authorityView(trial, configuration),
        runtimeApplied: false,
        referenceLimits: !contract || !protection ? null : {
            authority: "PUBLIC_REFERENCE",
            appliedToAccount: false,
            dailyLoss: protection.rows?.dailyLoss?.limit ?? null,
            maximumLoss: protection.rows?.maximumLoss?.limit ?? null,
        },
        lastSuccessfulRead: trial ? history?.observedAt ?? null : null,
        runtimeApplicationStatus: runtime.status,
        warningState: unknown, entryBlockState: unknown, positionProtectionState: unknown,
        lastEvaluatedAt: null,
        history: trial ? history : null,
        scenario: simulatePropScenario(contract, trial ? null : protection, scenario),
    };
}

export function simulatePropScenario(contract, protection, scenario) {
    const id = Object.hasOwn(PROP_SCENARIOS, scenario) ? scenario : "normal";
    const result = { id, label: PROP_SCENARIOS[id], ruleId: id === "maximum" ? "maximumLoss" : "dailyLoss",
        loss: null, referenceAmount: null, warningDistance: null, stopDistance: null, warning: unknown, entry: unknown, position: unknown, note: null };
    const row = protection?.rows?.[result.ruleId];
    if (!contract?.size || !protection?.valid || !row?.usable) {
        return { ...result, note: "口座サイズと検証可能な保護値が揃うと試算できます。" };
    }
    if (id === "unknown") return {
        ...result,
        entry: Object.values(protection.rows).some(({ settings }) => settings.enabled)
            ? "SIMULATED FAIL-CLOSED" : "NO OPTIONAL BLOCK",
        note: "損益データ欠損を仮定。必須の取引安全制御は別判定です。",
    };

    const { stop, warning } = row.selected;
    const loss = id === "normal" || id === "dailyReset" ? warning - 1
        : id === "warning" ? warning : stop;
    const blocked = row.settings.enabled && loss >= stop;
    const warningActive = row.settings.warningEnabled && loss >= warning;
    const position = id === "position";
    return {
        ...result, loss: formatProtectionRate(loss),
        warningDistance: formatProtectionRate(warning - loss, "buffer"),
        stopDistance: formatProtectionRate(stop - loss, "buffer"),
        referenceAmount: new Decimal(contract.size.amount).times(loss).div(10_000).toDecimalPlaces(2, Decimal.ROUND_HALF_UP).toFixed(2),
        warning: warningActive ? "ACTIVE" : "INACTIVE",
        entry: blocked ? "BLOCKED" : "NO OPTIONAL BLOCK",
        position: position ? blocked ? "ACTION REQUIRED" : "OPEN · NO OPTIONAL ACTION" : "FLAT",
        note: id === "dailyReset" ? "00:00 UTCの新基準と再評価が確認された場合の例です。"
            : id === "maximum" ? "最大損失STOPは日次リセットの対象外です。" : null,
    };
}
