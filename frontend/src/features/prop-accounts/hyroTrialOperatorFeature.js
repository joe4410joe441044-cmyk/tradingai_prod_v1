import {
    ISSUED_HYRO_TRIAL_EVIDENCE,
    accountStatusForChallenge,
    evaluateHyroCore25kReference,
} from "./hyroTrialReadModel.js";
import { refreshHyroTrialProgress } from "./hyroTrialRefreshApi.js";
import {
    getHyroAutomationStatus,
    startHyroAutomation,
    stopHyroAutomation,
} from "./hyroAutomationApi.js";
import {
    fetchHyroPretrade,
    isHyroPretradeReadyState,
    validateHyroPretrade,
} from "./hyroTrialPretradeApi.js";

export const HYRO_TRIAL_OPERATOR_FLAG = "VITE_HYRO_TRIAL_OPERATOR_ENABLED";
export const HYRO_TRIAL_OPERATOR_PREVIEW_FLAG = "VITE_HYRO_TRIAL_OPERATOR_PREVIEW_ENABLED";

export const isHyroTrialOperatorEnabled = (environment = import.meta.env || {}) => (
    environment[HYRO_TRIAL_OPERATOR_FLAG] === "true"
    || environment[HYRO_TRIAL_OPERATOR_PREVIEW_FLAG] === "true"
);

export const isHyroTrialOperatorIsolatedPreview = (environment = import.meta.env || {}) => (
    environment[HYRO_TRIAL_OPERATOR_PREVIEW_FLAG] === "true"
);

export const HYRO_TRIAL_OPERATOR_ENABLED = isHyroTrialOperatorEnabled();
export const HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW = isHyroTrialOperatorIsolatedPreview();

export const HYRO_SAMPLE_CHALLENGES = Object.freeze([
    Object.freeze({
        id: "hyro-sample-free-trial-a",
        accountName: "HyroTrader 無料トライアル Sample A",
        plan: "FREE TRIAL SAMPLE",
        stage: "PRE-ISSUANCE SIMULATION",
        period: "14日（画面検証用サンプル）",
        platform: "HYRO PLATFORM SAMPLE",
        updatedAt: "2026-11-15T00:00:00+09:00",
    }),
    Object.freeze({
        id: "hyro-sample-free-trial-b",
        accountName: "HyroTrader 無料トライアル Sample B",
        plan: "FREE TRIAL SAMPLE",
        stage: "PRE-ISSUANCE SIMULATION",
        period: "7日（口座分離確認用サンプル）",
        platform: "HYRO PLATFORM SAMPLE",
        updatedAt: "2026-11-15T00:00:00+09:00",
    }),
]);

export const HYRO_OPERATOR_CHALLENGES = Object.freeze([
    ISSUED_HYRO_TRIAL_EVIDENCE,
    ...HYRO_SAMPLE_CHALLENGES,
]);

export const EMPTY_HYRO_SETTINGS = Object.freeze({
    strategy: "",
    riskPerTradePercent: "",
    dailyLossLimitPercent: "",
    maximumLossPercent: "",
});

export const SAMPLE_ACCOUNT_STATUS = Object.freeze({
    pnl: "+120.00 USD（サンプル）",
    dailyLossHeadroom: "380.00 USD（サンプル）",
    maximumLossHeadroom: "880.00 USD（サンプル）",
    balance: "10,120.00 USD（サンプル）",
    equity: "未確認",
    positions: "未確認",
    openOrders: "未確認",
    conditionalOrders: "未確認",
    rules: "架空ルール: 日次損失5% / 最大損失10% / 利益目標8%",
});

const delay = (milliseconds) => new Promise((resolve) => {
    globalThis.setTimeout(resolve, milliseconds);
});

export const SYNTHETIC_PRETRADE_RESULT = Object.freeze({
    state: "READY_SAMPLE",
    readStatus: "SUCCESS",
    source: "IN_MEMORY_PREFLIGHT_FIXTURE",
    observedAt: "2026-11-18T04:00:00+09:00",
    target: Object.freeze({ account: "Hyro Terminal 無料Trial — 25,000 USDT", accountVerified: true, stage: "EVALUATION", expiry: null, expiryStatus: "UNCONFIRMED", expirySource: "UNKNOWN", key: "0123456789abcdef0123456789abcdef", binding: "BOUND" }),
    read: Object.freeze({ challenge: Object.freeze({ status: "active", stageType: "EVALUATION" }), stage: Object.freeze({ type: "EVALUATION" }), metrics: Object.freeze({ currentLoss: "0", currentDrawdown: "0", violationCount: 0 }), positions: Object.freeze([]), openOrders: Object.freeze([]), instrument: Object.freeze({ symbol: "BTCUSDT", qtyStep: "0.001", minOrderQty: "0.001", maxOrderQty: "2", maxMarketOrderQty: "1", minNotional: "5", tickSize: "0.1" }), preview: Object.freeze({ referencePrice: "50000", estimatedNotional: "50", initialMargin: "50", allInCost: "0.2" }) }),
    order: Object.freeze({ symbol: "BTCUSDT", side: "BUY", type: "MARKET", leverage: "1x", quantity: "0.001", estimatedNotional: "50 USDT", notionalBasis: "PROVIDER", maximumSubmissions: 1, referencePrice: "50,000 USDT", initialMargin: "50 USDT", allInCost: "0.2 USDT", instrumentConstraints: "qtyStep / minOrderQty / maxOrderQty / minNotional PREFLIGHT_VERIFIED" }),
    containment: Object.freeze({ lossMonitoringThreshold: "25 USDT（保証ではありません）", monitoringDeadline: "30秒", cancel: "同一orderLinkIdの未約定注文のみ最大1回", close: "preflight flat後のone-way建玉1件のみreduce-only最大1回", fill: "UNKNOWN unless independently confirmed", stop: "place直後に新規entryを遮断。取消・決済の代用ではない" }),
    preOrderValidity: Object.freeze({ status: "PASS", targetMatches: true, challengeActive: true, stageConfirmed: true, riskConfirmed: true, instrumentConfirmed: true, positionsComplete: true, ordersComplete: true, expiryStatus: "UNCONFIRMED", hardReasons: Object.freeze([]), unknownReasons: Object.freeze([]) }),
    orderAuthority: "BLOCKED",
    blockers: Object.freeze([]),
    individualBlockers: Object.freeze({}),
    toolCalls: "READ_OR_PREVIEW_ONLY_SAMPLE",
    mutationCalls: 0,
    externalNetworkCalls: 0,
    orderCalls: 0,
});

export const syntheticHyroTrialClient = Object.freeze({
    async checkConnection() {
        await delay(80);
        return Object.freeze({
            state: "CONNECTED_SAMPLE",
            readOnly: true,
            externalNetworkCalls: 0,
            orderCalls: 0,
        });
    },
    async listChallenges() {
        await delay(100);
        return Object.freeze({
            quality: "COMPLETE_SAMPLE",
            source: "IN_MEMORY_FIXTURE",
            challenges: HYRO_OPERATOR_CHALLENGES,
            externalNetworkCalls: 0,
            orderCalls: 0,
        });
    },
    async startSimulation() {
        await delay(80);
        return Object.freeze({ state: "RUNNING", orderCalls: 0 });
    },
    async stopSimulation() {
        await delay(80);
        return Object.freeze({ state: "STOPPED", orderCalls: 0 });
    },
    async runReadOnlyPretrade() {
        await delay(80);
        return SYNTHETIC_PRETRADE_RESULT;
    },
    async getAutomationStatus() {
        return Object.freeze({ ok: true, automation: Object.freeze({
            runtimeState: "STOPPED", executionVenue: "HYRO_MCP",
            executionMode: "EXTERNAL_SIMULATION", newOrderAllowed: false,
            entryAllowed: false,
            targetIdentityVerified: false, submittedOrderCount: 0,
            unresolvedOrderCount: 0, stopEpoch: 0,
            lastSafeCode: "ISOLATED_PREVIEW_NO_TRADING",
            stopPolicy: "BLOCK_NEW_ONLY_EXISTING_ORDERS_AND_POSITIONS_UNCHANGED",
            configured: false, automationEnabled: false,
            browserOrderSubmissionAllowed: false,
            fillReconciliationStatus: "UNCONFIRMED_OUTPUT_CONTRACT",
            botManagerBinding: "UNBOUND", botLifecycleState: "UNBOUND",
            botLoopState: "UNBOUND", botExecutionAuthority: "DISABLED",
            trialRulesState: "UNCONFIRMED", trialRulesCode: "ISOLATED_PREVIEW_NO_TRADING",
            core25kReferenceState: "UNCONFIRMED", core25kReferenceCode: "ISOLATED_PREVIEW_NO_TRADING",
            riskObservedAt: null, riskSourceTimestamp: null,
            riskSourceFreshness: "SOURCE_TIMESTAMP_UNCONFIRMED",
            readWriteSeparation: "SEPARATE_TOKEN_REFERENCES",
            orderLinkIdSupport: "UNCONFIRMED_MCP_SCHEMA",
            haltedReduceOnlyPolicy: "NO_AUTOMATIC_REDUCE_ONLY_UNCONFIRMED",
            blockers: ["HYRO_AUTOMATION_NOT_CONFIGURED_IN_PREVIEW"],
        }) });
    },
});

export const authenticatedHyroTrialClient = Object.freeze({
    ...syntheticHyroTrialClient,
    refreshIssuedProgress: refreshHyroTrialProgress,
    getAutomationStatus: getHyroAutomationStatus,
    startAutomation: startHyroAutomation,
    stopAutomation: stopHyroAutomation,
    async runReadOnlyPretrade() {
        const result = await fetchHyroPretrade();
        if (!result.ok) {
            return Object.freeze({
                state: "BLOCKED",
                blockers: Object.freeze([result.code]),
                externalNetworkCalls: 0,
                orderCalls: 0,
            });
        }
        return Object.freeze({
            ...result.pretrade,
            externalNetworkCalls: 0,
            orderCalls: 0,
        });
    },
});

export const DEFAULT_HYRO_TRIAL_CLIENT = HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW
    ? syntheticHyroTrialClient
    : authenticatedHyroTrialClient;


export function deriveHyroTrialAccountStatus(challenge) {
    return accountStatusForChallenge(challenge) ?? SAMPLE_ACCOUNT_STATUS;
}

export function deriveHyroCoreReference(challenge) {
    return challenge?.readKind === "ISSUED_READ_ONLY"
        ? evaluateHyroCore25kReference(challenge.metrics)
        : null;
}

export { isHyroPretradeReadyState, validateHyroPretrade };

export function validateHyroTrialSettings(settings) {
    const errors = [];
    if (!String(settings?.strategy || "").trim()) errors.push("戦略を選択してください");
    for (const [key, label, maximum] of [
        ["riskPerTradePercent", "1取引リスク", 5],
        ["dailyLossLimitPercent", "日次損失上限", 20],
        ["maximumLossPercent", "最大損失上限", 30],
    ]) {
        const value = Number(settings?.[key]);
        if (!Number.isFinite(value) || value <= 0 || value > maximum) {
            errors.push(`${label}を0より大きく${maximum}以下で入力してください`);
        }
    }
    return Object.freeze({ valid: errors.length === 0, errors: Object.freeze(errors) });
}

export function deriveHyroSettingsRevision(settings) {
    if (!settings) return null;
    const source = JSON.stringify([
        settings.strategy,
        settings.riskPerTradePercent,
        settings.dailyLossLimitPercent,
        settings.maximumLossPercent,
    ]);
    let hash = 0;
    for (let index = 0; index < source.length; index += 1) {
        hash = ((hash << 5) - hash + source.charCodeAt(index)) >>> 0;
    }
    return `rev-${hash.toString(16).padStart(8, "0")}`;
}

export function deriveHyroTrialReadiness({ selectedChallenge, savedSettings, simulation }) {
    const reasons = [];
    if (!selectedChallenge) reasons.push("チャレンジ未選択");
    if (selectedChallenge?.readKind === "ISSUED_READ_ONLY") reasons.push("発行済みTrialは読み取り専用です。シミュレーションSTARTはサンプル口座でのみ利用できます");
    const validation = validateHyroTrialSettings(savedSettings);
    if (!savedSettings) reasons.push("戦略・リスク設定未保存");
    else if (!validation.valid) reasons.push(...validation.errors);
    if (simulation?.state === "RUNNING") reasons.push("シミュレーションは既に稼働中です");
    if (["STARTING", "STOPPING"].includes(simulation?.state)) reasons.push("状態変更処理中です");
    return Object.freeze({
        state: reasons.length === 0 ? "READY" : "BLOCKED",
        reasons: Object.freeze(reasons),
        executionMode: "SIMULATION_ONLY_NO_ORDERS",
        realHyroStartEnabled: false,
        realHyroStartReason: "実Hyroの読み取り・発注・停止権限が未確認のため無効",
    });
}
