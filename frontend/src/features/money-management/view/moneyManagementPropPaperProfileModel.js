/**
 * View model for the INTERNAL PROP PAPER PROFILE.
 *
 * This is the simulation-only profile. It is intentionally separate from the
 * EXTERNAL PROP CONTRACT: an unverified provider contract never blocks saving
 * this profile, and this profile never claims the external contract is
 * verified. Nothing here is assumed: an unset capital or limit stays empty and
 * is reported as NOT SET instead of being defaulted.
 */

export const PAPER_PROFILE_LIMIT_ROWS = Object.freeze([
    Object.freeze({
        id: "DAILY",
        enabledKey: "dailyLimitEnabled",
        valueKey: "dailyLossLimit",
        methodKey: "dailyLossMethod",
        label: "DAILY LOSS LIMIT",
        labelJa: "日次損失上限",
        unit: "%",
    }),
    Object.freeze({
        id: "MAXIMUM",
        enabledKey: "maximumLimitEnabled",
        valueKey: "maximumLossLimit",
        methodKey: "maximumLossMethod",
        label: "MAXIMUM LOSS LIMIT",
        labelJa: "最大損失上限",
        unit: "%",
    }),
    Object.freeze({
        id: "PER_TRADE",
        enabledKey: "perTradeLimitEnabled",
        valueKey: "maxLossPerTrade",
        methodKey: null,
        label: "MAX LOSS PER TRADE",
        labelJa: "1取引あたり最大損失",
        unit: "%",
    }),
]);

export const PAPER_PROFILE_PHASES = Object.freeze(["CHALLENGE", "PHASE_1", "PHASE_2", "FUNDED"]);

export const PAPER_PROFILE_STOP_RESTART = Object.freeze([
    Object.freeze({
        id: "OPERATOR_RESTART",
        label: "OPERATOR RESTART",
        description: "MAXIMUM / PER-TRADE stop requires revalidation and an operator restart.",
    }),
    Object.freeze({
        id: "DAILY_RESET_OR_OPERATOR_RESTART",
        label: "DAILY RESET OR OPERATOR RESTART",
        description: "DAILY stop releases at the next reset; MAXIMUM / PER-TRADE requires an operator restart.",
    }),
]);

const text = (value) => (value == null ? "" : String(value));

export function createPaperProfileForm(status) {
    const profile = status?.profile ?? null;
    return {
        profileName: text(profile?.profileName ?? "INTERNAL PAPER"),
        providerReference: text(profile?.providerReference),
        challengeReference: text(profile?.challengeReference),
        phase: text(profile?.phase ?? "CHALLENGE"),
        simulationCapital: text(profile?.simulationCapital),
        dailyLimitEnabled: profile?.dailyLimitEnabled === true,
        dailyLossLimit: text(profile?.dailyLossLimit),
        dailyLossMethod: text(
            profile?.dailyLossMethod ?? "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        ),
        maximumLimitEnabled: profile?.maximumLimitEnabled === true,
        maximumLossLimit: text(profile?.maximumLossLimit),
        maximumLossMethod: text(
            profile?.maximumLossMethod ?? "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT",
        ),
        perTradeLimitEnabled: profile?.perTradeLimitEnabled === true,
        maxLossPerTrade: text(profile?.maxLossPerTrade),
        dailyResetTime: text(profile?.dailyResetTime ?? "00:00"),
        timezone: text(profile?.timezone ?? "UTC"),
        protectionEnabled: profile?.protectionEnabled !== false,
        stopRestartConditions: text(profile?.stopRestartConditions ?? "OPERATOR_RESTART"),
    };
}

/** Build the exact PUT /draft payload. Empty inputs stay empty (never `0`). */
export function buildPaperProfileDraft(form) {
    const limit = (enabledKey, valueKey) => {
        const raw = text(form[valueKey]).trim();
        return {
            [enabledKey]: form[enabledKey] === true,
            [valueKey]: raw === "" ? null : raw,
        };
    };
    return {
        profileName: text(form.profileName).trim() || "INTERNAL PAPER",
        providerReference: text(form.providerReference).trim(),
        challengeReference: text(form.challengeReference).trim(),
        phase: text(form.phase).trim() || "CHALLENGE",
        simulationCapital: text(form.simulationCapital).trim() || null,
        dailyLossMethod: text(form.dailyLossMethod),
        maximumLossMethod: text(form.maximumLossMethod),
        dailyResetTime: text(form.dailyResetTime).trim(),
        timezone: text(form.timezone).trim(),
        protectionEnabled: form.protectionEnabled === true,
        stopRestartConditions: text(form.stopRestartConditions),
        ...limit("dailyLimitEnabled", "dailyLossLimit"),
        ...limit("maximumLimitEnabled", "maximumLossLimit"),
        ...limit("perTradeLimitEnabled", "maxLossPerTrade"),
    };
}

export function paperProfileFieldErrors(error) {
    const fields = error?.fields;
    return fields && typeof fields === "object" && !Array.isArray(fields) ? fields : {};
}

const runtimeOf = (status) => (status?.runtime && typeof status.runtime === "object" ? status.runtime : {});

function bandEnabled(runtime, id) {
    const bands = runtime.effectiveBands;
    if (!bands || typeof bands !== "object") return null;
    const band = bands[id];
    return band && typeof band === "object" ? band.enabled === true : null;
}

function stopState(runtime, id) {
    const stopped = Array.isArray(runtime.stopRules) && runtime.stopRules.includes(id);
    if (stopped) return "STOPPED";
    const enabled = bandEnabled(runtime, id);
    if (enabled === null) return "UNKNOWN";
    return enabled ? "ACTIVE" : "DISABLED";
}

/**
 * Project only observed state. `runtimeBindingState=BOUND` is the sole source of
 * the PROP_PAPER authority label; the UI never asserts authority by itself.
 */
export function describePaperProfile(status) {
    const runtime = runtimeOf(status);
    const configured = status?.profileConfigured === true;
    const profile = status?.profile ?? null;
    const binding = status?.runtimeBindingState ?? (configured ? profile?.runtimeBindingState : "UNBOUND") ?? "UNBOUND";
    const bound = binding === "BOUND";
    const perTrade = runtime.perTradeProtectionStatus;
    return {
        configured,
        profileStatus: configured ? (status?.profileStatus ?? profile?.profileStatus ?? "UNKNOWN") : "NOT_CONFIGURED",
        revision: status?.profileRevision ?? profile?.profileRevision ?? 0,
        validatedRevision: status?.validatedRevision ?? profile?.validatedRevision ?? null,
        confirmedRevision: status?.confirmedRevision ?? profile?.confirmedRevision ?? null,
        activatedRevision: status?.activatedRevision ?? profile?.activatedRevision ?? null,
        binding,
        bindingReason: status?.runtimeBindingReason ?? profile?.runtimeBindingReason ?? null,
        profileRuntimeMatch: status?.profileRuntimeMatch === true,
        authority: bound ? "PROP_PAPER" : "NOT ESTABLISHED",
        protection: runtime.protectionDisplayStatus ?? "NOT_APPLIED",
        entryBlockState: runtime.entryBlockState ?? "INACTIVE",
        stopReason: runtime.stopReason ?? null,
        stopRules: Array.isArray(runtime.stopRules) ? runtime.stopRules : [],
        releaseCondition: runtime.releaseCondition ?? null,
        restartEligibility: runtime.restartEligibility ?? "NOT_REQUIRED",
        dataFreshness: runtime.dataFreshness ?? "UNKNOWN",
        daily: stopState(runtime, "DAILY"),
        maximum: stopState(runtime, "MAXIMUM"),
        perTrade: perTrade ?? "NOT_APPLIED",
        dailyLossPercent: runtime.lossPercent?.DAILY ?? null,
        maximumLossPercent: runtime.lossPercent?.MAXIMUM ?? null,
        simulationCapital: profile?.simulationCapital ?? null,
        paperCapital: status?.paperAccount?.capital ?? null,
        paperAvailable: status?.paperAccount?.available === true,
        activationEligible: status?.activationEligible === true,
        externalContractStatus: status?.externalContract?.verificationStatus ?? "UNKNOWN",
    };
}

export function paperProfileStatusRows(status) {
    const view = describePaperProfile(status);
    return [
        {
            label: "PROP PAPER PROFILE",
            labelJa: "内部PAPER用プロフィール状態",
            value: view.profileStatus,
            state: view.profileStatus,
        },
        {
            label: "RUNTIME BINDING",
            labelJa: "Runtime接続状態",
            value: view.bindingReason ? `${view.binding} · ${view.bindingReason}` : view.binding,
            state: view.binding,
        },
        {
            label: "AUTHORITY",
            labelJa: "適用権限",
            value: view.authority,
            state: view.authority,
        },
        {
            label: "PROP PAPER PROTECTION",
            labelJa: "保護の適用状態",
            value: view.protection,
            state: view.protection,
        },
        {
            label: "ENTRY BLOCK",
            labelJa: "新規エントリー制限",
            value: view.stopReason ? `${view.entryBlockState} · ${view.stopReason}` : view.entryBlockState,
            state: view.entryBlockState,
        },
        {
            label: "EXTERNAL PROP CONTRACT",
            labelJa: "外部契約の検証状態（独立）",
            value: view.externalContractStatus,
            state: view.externalContractStatus,
        },
    ];
}

export function paperProfileMethodChoices(capabilities, kind) {
    const source = kind === "maximum" ? capabilities?.maximumMethods : capabilities?.dailyMethods;
    return Array.isArray(source) ? source : [];
}

/**
 * Lifecycle gates. Deliberately conservative: the UI never offers an action the
 * server contract would reject because a revision was not proven yet.
 */
export function paperProfileActions(status) {
    const view = describePaperProfile(status);
    const revision = view.revision;
    const validated = view.validatedRevision === revision && revision > 0;
    const confirmed = view.confirmedRevision === revision && revision > 0;
    const active = view.profileStatus === "ACTIVE" && view.binding === "BOUND";
    return {
        canValidate: view.configured,
        canConfirm: view.configured && validated,
        canActivate: view.configured && confirmed && !active,
        canDeactivate: view.configured && (view.binding === "BOUND" || active),
        canRestart: active && view.stopRules.length > 0,
    };
}
