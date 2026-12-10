/**
 * PROP operational view model.
 *
 * Pure projection: no fetching, no mutation, no authority. It composes the
 * EXISTING read models (buildPropAccountStatus / prop-configuration /
 * hyro-automation / bot status) into the dashboard sections defined by the
 * PROP operational architecture. It never computes market selection, MM,
 * microstructure or trading-cycle logic — those stay owned by their engines.
 *
 * Fail-closed rules enforced here:
 *  - an absent value renders as UNAVAILABLE / UNKNOWN, never as READY or 0;
 *  - a historical observation is never promoted to a current value;
 *  - changing the DISPLAY account never changes the RUNTIME account;
 *  - MANUAL is reported unavailable unless a verified manual path exists;
 *  - Browser WebSocket is never conflated with the HyroTrader connection.
 */

export const PROP_OP_STATE = Object.freeze({
    READY: "READY",
    BLOCKED: "BLOCKED",
    UNKNOWN: "UNKNOWN",
    UNAVAILABLE: "UNAVAILABLE",
    NOT_APPLICABLE: "NOT_APPLICABLE",
    NOT_REACHED: "NOT_REACHED",
    HISTORICAL: "HISTORICAL",
});

const NA = PROP_OP_STATE.NOT_APPLICABLE;
const UNKNOWN = PROP_OP_STATE.UNKNOWN;
const UNAVAILABLE = PROP_OP_STATE.UNAVAILABLE;
const HISTORICAL = PROP_OP_STATE.HISTORICAL;

/* The eight shared BOT/MANUAL gate names are backend contract keys. The
   dashboard shows a readable label and keeps the key in the tooltip. */
export const MANUAL_CHECK_LABELS = Object.freeze({
    automationRoute: "実行経路",
    accountIdentity: "口座Identity",
    executionControl: "実行制御",
    orderProtection: "注文保護（TP/SL）",
    availableMargin: "利用可能証拠金",
    instrumentEligibility: "銘柄適格性",
    propRules: "PROP規則",
    executionJournal: "実行Journal",
});

const text = (value, fallback = UNAVAILABLE) => {
    if (value === null || value === undefined) return fallback;
    const normalized = String(value).trim();
    return normalized === "" ? fallback : normalized;
};

const isTrue = (value) => value === true;

const object = (value) => (
    value && typeof value === "object" && !Array.isArray(value) ? value : null
);

/** Metric -> display cell. Historical metrics keep an explicit suffix. */
function metricCell(metric) {
    if (!metric || metric.presentable !== true) {
        return { value: "未取得", state: metric?.availability === "HISTORICAL" ? HISTORICAL : UNAVAILABLE };
    }
    const currency = metric.currency ? ` ${metric.currency}` : "";
    const unit = metric.unit ? ` ${metric.unit}` : "";
    return {
        value: `${metric.value}${currency}${unit}`,
        state: metric.availability === "HISTORICAL" ? HISTORICAL : PROP_OP_STATE.READY,
    };
}

function progressCell(metric) {
    if (!metric || metric.presentable !== true) {
        return { value: "未取得", percent: null, state: UNAVAILABLE };
    }
    const numeric = Number(metric.value);
    const percent = Number.isFinite(numeric) ? Math.max(0, Math.min(100, numeric * (numeric <= 1 ? 100 : 1))) : null;
    return {
        value: `${metric.value}${metric.unit === "%" ? "%" : ""}`,
        percent,
        state: metric.availability === "HISTORICAL" ? HISTORICAL : PROP_OP_STATE.READY,
    };
}

/* ---------------------------------------------------------------- D1 header */

function buildGlobalHeader({ botStatus, automation }) {
    const wsConnected = isTrue(botStatus?.ws_connected) || isTrue(botStatus?.browserWsConnected);
    const authority = text(
        automation?.botExecutionAuthority,
        isTrue(botStatus?.executionEnabled) ? "ENABLED" : "DISABLED",
    );
    return {
        rows: [
            { key: "bot", label: "BOT STATUS", value: text(botStatus?.status, UNKNOWN), state: text(botStatus?.status) === "RUNNING" ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED },
            { key: "loop", label: "STRATEGY LOOP", value: text(botStatus?.loopState, UNKNOWN), state: text(botStatus?.loopState) === "RUNNING" ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED },
            { key: "browser", label: "BROWSER WS", value: wsConnected ? "LIVE" : "未接続", state: wsConnected ? PROP_OP_STATE.READY : UNKNOWN },
            { key: "runtimeAccount", label: "RUNTIME ACCOUNT", value: text(automation?.accountId, automation?.runtimeAccountId ?? "UNBOUND"), state: PROP_OP_STATE.UNKNOWN },
            { key: "provider", label: "EXECUTION PROVIDER", value: "HYROTRADER · Native MCP", state: PROP_OP_STATE.UNKNOWN },
            { key: "authority", label: "EXECUTION AUTHORITY", value: authority, state: authority === "ENABLED" ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED },
        ],
        // Explicit anti-conflation statement required by the architecture.
        browserWsIsHyroConnection: false,
        browserWsNote: "BROWSER WS は画面接続のみ。HyroTrader 接続状態ではありません。",
    };
}

/* --------------------------------------------------------- D2 trading account */

function buildTradingAccount({ providerId, registryAccounts, registryContext, propConfiguration, automation, selectedAccountId }) {
    const accounts = Array.isArray(registryAccounts) ? registryAccounts : [];
    const selected = accounts.find((entry) => {
        const id = entry?.accountSummary?.accountId ?? entry?.accountId ?? null;
        return id && id === selectedAccountId;
    }) ?? null;
    const summary = selected?.accountSummary ?? selected ?? null;
    const configuredRaw = propConfiguration?.accountId ?? null;
    const configured = configuredRaw && configuredRaw !== "UNLINKED" ? configuredRaw : null;
    const runtime = automation?.accountId ?? null;

    return {
        providerId: text(providerId, "HYROTRADER"),
        registeredCount: accounts.length,
        options: accounts.map((entry) => {
            const s = entry?.accountSummary ?? entry ?? {};
            const id = s.accountId ?? entry?.accountId ?? null;
            return {
                id,
                label: text(s.alias || s.label || s.externalAccountRef, id ?? "UNKNOWN"),
                accountType: text(s.accountType, UNKNOWN),
                phase: text(s.phase, UNKNOWN),
                program: text(s.program, UNKNOWN),
                verified: isTrue(entry?.verified) || text(entry?.verificationStatus) === "VERIFIED",
                historical: isTrue(entry?.historical) || text(entry?.lifecycleState) === "ARCHIVED",
            };
        }),
        display: {
            accountId: text(summary?.accountId, null),
            label: text(summary?.alias || summary?.label, null),
            accountType: text(summary?.accountType, null),
            program: text(summary?.program, null),
            phase: text(summary?.phase, null),
            platform: text(summary?.platform, null),
            environment: text(summary?.environment, null),
            lifecycleState: text(selected?.lifecycleState, null),
            verificationStatus: text(
                selected?.verificationStatus,
                isTrue(selected?.verified) ? "VERIFIED" : "UNVERIFIED",
            ),
            connectionState: text(selected?.connection?.state, "NOT_CONNECTED"),
            contextAccountId: text(registryContext?.account_id ?? registryContext?.accountId, null),
        },
        configuredAccountId: configured,
        runtimeAccountId: runtime,
        // Structural guarantees the UI must not break.
        displayChangeBindsRuntime: false,
        displayChangeGrantsAuthority: false,
        emptyState: summary === null
            ? {
                title: "PROP口座が選択されていません",
                body: "ACCOUNT STATUS で口座を登録・検証し、この画面で対象口座を選択してください。",
                actionLabel: "ACCOUNT STATUS を開く",
            }
            : null,
    };
}

/* ------------------------------------------------------- D3 challenge progress */

function buildChallengeProgress({ statusModel }) {
    const challenge = statusModel?.challenge ?? null;
    if (!challenge) {
        return { available: false, rows: [], reason: "PROP_CHALLENGE_MODEL_UNAVAILABLE" };
    }
    const rows = [
        { key: "initialCapital", label: "Initial Capital", ...metricCell(challenge.initialChallengeCapital) },
        { key: "equity", label: "Current Equity", ...metricCell(statusModel?.financial?.find?.((cell) => cell.key === "equity")?.metric) },
        { key: "netProfit", label: "Net Profit", ...metricCell(challenge.profitProgress) },
        { key: "profitTarget", label: "Profit Target Progress", ...progressCell(challenge.profitTarget) },
        { key: "dailyLossCapacity", label: "Daily Loss Capacity", ...metricCell(challenge.remainingDailyLossAllowance) },
        { key: "maxLossCapacity", label: "Maximum Loss Capacity", ...metricCell(challenge.remainingDrawdownAllowance) },
        { key: "tradingDays", label: "Trading Days", ...metricCell(challenge.tradingDayRequirements) },
        { key: "violations", label: "Rule Violations", ...metricCell(challenge.ruleViolations) },
        {
            key: "status", label: "Challenge Status",
            value: text(challenge.challengeStatus, "UNKNOWN"),
            state: challenge.statusIsHistorical ? HISTORICAL : UNKNOWN,
        },
    ];
    return {
        available: true,
        rows,
        stage: text(challenge.challengeStage, UNKNOWN),
        historical: challenge.statusIsHistorical === true,
        observedAt: text(challenge.statusObservedAt, null),
        // A free trial must not inherit paid-challenge terms.
        paidRulesApplied: false,
    };
}

/* ------------------------------------------------------ D4-D6 settings/readiness */

function buildTradeSettings({ propConfiguration, propStatus, statusModel, automation }) {
    const rules = propConfiguration?.contractRules ?? null;
    const contract = propConfiguration?.contract ?? null;
    const groups = [
        {
            id: "account", label: "① TRADING ACCOUNT",
            items: [
                { label: "対象口座", value: text(propConfiguration?.accountId, "UNLINKED"), state: propConfiguration?.accountId && propConfiguration.accountId !== "UNLINKED" ? PROP_OP_STATE.READY : UNAVAILABLE },
                { label: "実行Provider", value: "HYROTRADER (Native MCP)", state: PROP_OP_STATE.UNKNOWN },
                { label: "PROP実行区分", value: text(automation?.executionMode ?? propConfiguration?.phaseId, UNKNOWN), state: PROP_OP_STATE.UNKNOWN },
            ],
        },
        {
            id: "market", label: "② MARKET SELECTION",
            items: [
                { label: "選択方式", value: text(propConfiguration?.userPreferences?.selectionMode, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Provider適格銘柄", value: text(statusModel?.completeness?.universeStatus, "UNAVAILABLE"), state: PROP_OP_STATE.UNKNOWN },
                { label: "共通市場分析", value: "KuCoin 共通基盤を再利用（注文執行はHyro）", state: PROP_OP_STATE.UNKNOWN },
            ],
        },
        {
            id: "mm", label: "③ MONEY MANAGEMENT",
            items: [
                { label: "MM MASTER", value: "共通MMエンジン（重複実装なし）", state: PROP_OP_STATE.UNKNOWN },
                { label: "口座別MM設定", value: text(propConfiguration?.userPreferences?.mmProfile, "UNLINKED"), state: PROP_OP_STATE.UNKNOWN },
                { label: "Capital Safety", value: text(statusModel?.authority?.runtimeAuthority, "READ_ONLY"), state: PROP_OP_STATE.UNKNOWN },
            ],
        },
        {
            id: "trade", label: "④ TRADE / EXECUTION",
            items: [
                { label: "Requested / Effective Leverage", value: text(rules?.leverage, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Position Size", value: text(propConfiguration?.userPreferences?.positionSize, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Stop Loss", value: text(rules?.stopLoss ?? propConfiguration?.userPreferences?.stopLossPercent, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Take Profit", value: text(rules?.takeProfit ?? propConfiguration?.userPreferences?.takeProfitPercent, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Timeframe", value: text(propConfiguration?.userPreferences?.timeframe, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Execution Venue", value: "HYRO_MCP", state: PROP_OP_STATE.UNKNOWN },
                { label: "Capability Status", value: text(automation?.fillReconciliationStatus, "UNCONFIRMED"), state: PROP_OP_STATE.BLOCKED },
            ],
        },
        {
            id: "automation", label: "⑤ AUTOMATION",
            items: [
                { label: "Loop on Start", value: text(propConfiguration?.userPreferences?.loopOnStart, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Auto Trade on Start", value: text(propConfiguration?.userPreferences?.autoTradeOnStart, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
                { label: "Auto Selection Start", value: text(propConfiguration?.userPreferences?.autoSelectionStart, UNAVAILABLE), state: PROP_OP_STATE.UNKNOWN },
            ],
        },
        {
            id: "contract", label: "⑥ PROP CONTRACT",
            items: [
                { label: "Provider", value: text(propConfiguration?.providerId ?? propStatus?.providers?.[0], "HYROTRADER"), state: PROP_OP_STATE.UNKNOWN },
                { label: "Program / Stage", value: `${text(propConfiguration?.challengeId, UNAVAILABLE)} / ${text(propConfiguration?.phaseId, UNAVAILABLE)}`, state: PROP_OP_STATE.UNKNOWN },
                { label: "契約Verification", value: text(contract?.verificationStatus ?? propStatus?.contractVerificationDefault, "UNVERIFIED"), state: PROP_OP_STATE.BLOCKED },
                { label: "Mandatory Rules", value: rules ? "参照のみ（変更不可項目を含む）" : "未取得", state: rules ? PROP_OP_STATE.HISTORICAL : UNAVAILABLE },
                { label: "Pre-Breach Protection", value: text(statusModel?.protectionStatus?.state, "UNCONFIRMED"), state: PROP_OP_STATE.BLOCKED },
            ],
        },
    ];
    return {
        groups,
        // Settings save is an explicit, account-scoped contract. When the store
        // is not writable, the UI must not fake success.
        saveContract: {
            available: Boolean(propConfiguration),
            requiresAccountBinding: true,
            authority: "PROP_CONFIGURATION_STORE",
        },
        readOnlyRules: true,
    };
}

function buildFinalPreparation({ statusModel, automation, botStatus, propConfiguration }) {
    return {
        rows: [
            { label: "TRADING ACCOUNT", configured: text(propConfiguration?.accountId, "UNLINKED"), effective: text(automation?.accountId, "UNBOUND"), runtime: text(automation?.accountId, "UNBOUND") },
            { label: "MARKET SELECTION", configured: text(propConfiguration?.userPreferences?.selectionMode, UNAVAILABLE), effective: text(statusModel?.completeness?.marketDataAuthority, UNAVAILABLE), runtime: text(botStatus?.selectionMode, UNKNOWN) },
            { label: "MONEY MANAGEMENT", configured: text(propConfiguration?.userPreferences?.mmProfile, UNAVAILABLE), effective: text(statusModel?.authority?.runtimeAuthority, "READ_ONLY"), runtime: text(botStatus?.risk_block_reason ?? "NOT_APPLIED", "NOT_APPLIED") },
            { label: "TRADE / EXECUTION", configured: text(propConfiguration?.userPreferences?.positionSize, UNAVAILABLE), effective: text(botStatus?.executionMode, UNKNOWN), runtime: text(automation?.runtimeState, "STOPPED") },
            { label: "PROP COMPLIANCE", configured: text(propConfiguration?.contract?.verificationStatus, "UNVERIFIED"), effective: text(statusModel?.protectionStatus?.state, "UNCONFIRMED"), runtime: "ENFORCED_SERVER_SIDE" },
            { label: "AUTOMATION", configured: text(propConfiguration?.userPreferences?.loopOnStart, UNAVAILABLE), effective: text(botStatus?.loopState, UNKNOWN), runtime: text(automation?.botLoopState, "UNBOUND") },
        ],
        separationNotice: "Configured / Effective / Runtime は別の値です。Effectiveは保存済み設定、Runtimeは現在の実行状態です。",
    };
}

function buildReadiness({ statusModel, automation, botStatus }) {
    const blockers = [];
    const botState = text(botStatus?.status, UNKNOWN);
    const runtimeState = text(automation?.runtimeState, "STOPPED");

    if (!statusModel) blockers.push({ code: "PROP_ACCOUNT_MODEL_UNAVAILABLE", label: "PROP口座の読み取りモデルが未取得" });
    if (text(automation?.botManagerBinding) === "UNBOUND" || automation?.botManagerBinding === undefined) {
        blockers.push({ code: "PROP_BOT_MANAGER_UNBOUND", label: "BOTの監視基盤が未起動" });
    }
    if (text(automation?.fillReconciliationStatus) !== "CONFIRMED") {
        blockers.push({ code: "FILL_RECONCILIATION_UNCONFIRMED", label: "約定照合の出力契約が未確認" });
    }
    blockers.push({ code: "HYRO_PROVIDER_CAPABILITY_UNVERIFIED", label: "Provider実行能力が未検証" });
    blockers.push({ code: "PROP_CONTRACT_UNVERIFIED", label: "公式契約が未検証" });

    const entryReady = isTrue(botStatus?.executionEntryAllowed) && isTrue(botStatus?.realOrderAllowed);
    return {
        rows: [
            { key: "account", label: "ACCOUNT READINESS", state: statusModel ? PROP_OP_STATE.UNKNOWN : UNAVAILABLE },
            { key: "start", label: "START READINESS", state: botState === "RUNNING" ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED },
            { key: "entry", label: "ENTRY READINESS", state: entryReady ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED },
            { key: "authority", label: "EXECUTION AUTHORITY", state: text(automation?.botExecutionAuthority) === "ENABLED" ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED },
        ],
        rootBlocker: blockers.length > 0 ? blockers[0].code : "NONE",
        rootBlockerLabel: blockers.length > 0 ? blockers[0].label : "なし",
        blockers,
        // An unknown state must never be converted into READY.
        ready: entryReady && blockers.length === 0,
        runtimeState,
    };
}

/* ------------------------------------------------------- D7 execution control */

function buildExecutionControl({ automation, botStatus, capabilityConfirmed = false }) {
    const running = text(botStatus?.loopState) === "RUNNING";
    const bound = text(automation?.botManagerBinding) === "BOUND";
    // The backend owns MANUAL eligibility. The UI only mirrors it and never
    // treats an absent projection as available.
    const manualEntry = object(automation?.manualEntry) || {};
    const manualChecks = Array.isArray(manualEntry.checks)
        ? manualEntry.checks.map((check) => ({
            name: text(check?.name, UNKNOWN),
            label: MANUAL_CHECK_LABELS[text(check?.name, "")] || text(check?.name, UNKNOWN),
            state: text(check?.state, UNKNOWN),
            code: text(check?.code, null),
        }))
        : [];
    const manualBlockers = Array.isArray(manualEntry.blockers)
        ? manualEntry.blockers.map((code) => text(code, null)).filter(Boolean)
        : ["PROP_MANUAL_READINESS_UNAVAILABLE"];
    const manualRequiredChecks = [
        "automationRoute",
        "accountIdentity",
        "executionControl",
        "orderProtection",
        "availableMargin",
        "instrumentEligibility",
        "propRules",
        "executionJournal",
    ];
    const manualCheckStates = new Map(
        manualChecks.map((check) => [check.name, check.state]),
    );
    const manualChecksPassed = manualRequiredChecks.every(
        (name) => manualCheckStates.get(name) === "READY",
    );
    const manualAvailable = manualEntry.available === true
        && manualChecksPassed
        && manualBlockers.length === 0
        && manualEntry.grantsAuthority === false
        && capabilityConfirmed === true;
    const manualReadyCount = manualRequiredChecks.filter(
        (name) => manualCheckStates.get(name) === "READY",
    ).length;
    const manualChecksSummary = manualChecks.length
        ? `共通安全ゲート ${manualReadyCount}/${manualRequiredChecks.length} 項目READY — 未確認項目が残るためMANUALは無効`
        : "共通安全ゲート: 未確認";
    return {
        bot: {
            running,
            canStart: !running && bound && capabilityConfirmed,
            canStop: running || bound,
            stateText: running ? "PROP BOT RUNNING" : "PROP BOT STOPPED",
            startBlocker: !bound
                ? "BOTの監視基盤が未起動のため開始できません"
                : capabilityConfirmed
                    ? null
                    : "Provider実行能力と約定照合が未確認のため無効です",
        },
        manual: {
            // MANUAL reuses the same money-management, contract, protection
            // and journal gates as BOT. It stays disabled until the backend
            // reports every check satisfied; a manual action can never bypass
            // a gate that BOT has to pass.
            available: manualAvailable,
            stateText: manualAvailable ? "PROP MANUAL READY" : "PROP MANUAL BLOCKED",
            reason: manualAvailable
                ? null
                : "PROP MANUAL注文経路は共通安全ゲートの未確認項目があるため無効（資金管理・契約制約・保護・実行Journalを迂回させない）",
            blockers: manualBlockers,
            checks: manualChecks,
            checksSummary: manualChecksSummary,
            grantsAuthority: false,
            actions: ["BUY / LONG", "SELL / SHORT", "POSITION SIZE", "ORDER CONFIRM", "CLOSE", "CANCEL"],
        },
        common: {
            emergencyStopAvailable: true,
            controlAuthority: text(botStatus?.controlAuthority, "BOT"),
            executionLock: text(botStatus?.emergencyLocked) === "true" || isTrue(botStatus?.emergencyLocked) ? "LOCKED" : "UNLOCKED",
            runtimeAccount: text(automation?.accountId, "UNBOUND"),
        },
        // Authority is only ever granted by the backend.
        grantsAuthority: false,
    };
}

/* ----------------------------------------------------- D8 position / orders */

function buildPositionOrders({ statusModel, botStatus }) {
    const challenge = statusModel?.challenge ?? null;
    const position = statusModel?.position ?? null;
    const conditional = text(challenge?.conditionalOrdersCompleteness, "UNAVAILABLE");
    const flatClaimRaw = text(challenge?.flatClaim, "UNAVAILABLE");
    const flatIsAbsolute = conditional === "COMPLETE";
    // Never render a FLAT claim as established while conditional orders (or the
    // order read) are unconfirmed.
    const flatDisplay = flatClaimRaw !== "FLAT_CONFIRMED"
        ? "FLAT未確認"
        : flatIsAbsolute
            ? "FLAT確認済み（観測時点・条件注文も取得済み）"
            : "FLAT主張あり（条件注文未確認のため断定しません）";
    return {
        positionState: text(position?.state ?? position?.positionState, UNKNOWN),
        quantity: text(position?.quantity ?? position?.qty, UNAVAILABLE),
        entryPrice: text(position?.entryPrice, UNAVAILABLE),
        unrealizedPnl: text(position?.unrealizedPnl, UNAVAILABLE),
        openOrdersCount: text(challenge?.openOrdersCount?.value, UNAVAILABLE),
        positionsCount: text(challenge?.positionsCount?.value, UNAVAILABLE),
        openOrdersCompleteness: text(challenge?.openOrdersCompleteness, "UNAVAILABLE"),
        conditionalOrdersCompleteness: conditional,
        flatClaim: flatDisplay,
        flatClaimRaw,
        // A FLAT claim is only absolute when conditional orders were confirmed.
        flatIsAbsolute,
        note: conditional === "COMPLETE"
            ? "通常注文・条件注文ともに取得済み。"
            : "条件注文が未確認のため、完全なFLATとは断定しません。",
        pendingOrder: text(botStatus?.pendingOrderState ?? botStatus?.pending_order_state, "NONE"),
    };
}

/* -------------------------------------------------------- D9 trading cycle */

function buildTradingCycle({ botStatus }) {
    const decision = botStatus?.tradingDecision ?? null;
    const diagnostics = botStatus?.tradingCycleDiagnostics ?? null;
    const stage = diagnostics?.stage ?? diagnostics?.currentStage ?? null;
    if (!botStatus || text(botStatus?.status) !== "RUNNING") {
        return {
            state: PROP_OP_STATE.NOT_REACHED,
            stage: PROP_OP_STATE.NOT_REACHED,
            cycleId: null,
            rootBlocker: "BOT_NOT_RUNNING",
            note: "PROP BOT は停止中です。Trading Cycle は NOT REACHED です。",
        };
    }
    return {
        state: text(decision?.tradingAiStatus, UNKNOWN),
        stage: text(stage, UNKNOWN),
        cycleId: text(decision?.cycleId, null),
        rootBlocker: text(diagnostics?.rootBlocker, "NONE"),
        note: null,
    };
}

/* --------------------------------------------------- D10 technical details */

function buildTechnicalDetails({ statusModel }) {
    return {
        observation: {
            observedAt: text(statusModel?.challenge?.statusObservedAt, null),
            challengeIdentity: text(statusModel?.challenge?.challengeIdentity, null),
            observationScope: text(statusModel?.challenge?.observationScope, null),
            statusIsHistorical: statusModel?.challenge?.statusIsHistorical === true,
        },
        provenance: statusModel?.provenance ?? null,
        freshness: statusModel?.freshness ?? null,
        authority: statusModel?.authority ?? null,
        dataGating: statusModel?.dataGating ?? null,
        collapsedByDefault: true,
        // Safety-critical warnings are never hidden behind the disclosure.
        mustRemainVisible: [
            "PROP口座は保存観測のみ（現在値ではありません）",
            "実注文・BOT STARTは未実行",
        ],
    };
}

/* ----------------------------------------------------------------- composer */

export function buildPropOperationalView({
    providerId = "HYROTRADER",
    registryAccounts = [],
    registryContext = null,
    selectedAccountId = null,
    statusModel = null,
    propStatus = null,
    propConfiguration = null,
    automation = null,
    botStatus = null,
    capabilityConfirmed = false,
} = {}) {
    const tradingAccount = buildTradingAccount({
        providerId, registryAccounts, registryContext, propConfiguration, automation, selectedAccountId,
    });
    const executionControl = buildExecutionControl({ automation, botStatus, capabilityConfirmed });
    return Object.freeze({
        providerId,
        emptyState: tradingAccount.emptyState,
        globalHeader: buildGlobalHeader({ botStatus, automation }),
        tradingAccount,
        challengeProgress: buildChallengeProgress({ statusModel }),
        tradeSettings: buildTradeSettings({ propConfiguration, propStatus, statusModel, automation }),
        finalPreparation: buildFinalPreparation({ statusModel, automation, botStatus, propConfiguration }),
        readiness: buildReadiness({ statusModel, automation, botStatus }),
        executionControl,
        positionOrders: buildPositionOrders({ statusModel, botStatus }),
        tradingCycle: buildTradingCycle({ botStatus }),
        technicalDetails: buildTechnicalDetails({ statusModel }),
        accountContext: Object.freeze({
            displayAccountId: tradingAccount.display.accountId,
            configuredAccountId: tradingAccount.configuredAccountId,
            runtimeAccountId: tradingAccount.runtimeAccountId,
            sameDisplayAndRuntime: Boolean(
                tradingAccount.display.accountId
                && tradingAccount.display.accountId === tradingAccount.runtimeAccountId,
            ),
            bindsExecution: false,
        }),
    });
}
