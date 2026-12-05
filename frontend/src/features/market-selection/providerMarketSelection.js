export const ACCOUNT_MODE = Object.freeze({
    NORMAL: "KUCOIN",
    PROP: "HYRO",
});

export const PROVIDER_CONTEXT = Object.freeze({
    NORMAL: Object.freeze({
        mode: "NORMAL",
        accountMode: ACCOUNT_MODE.NORMAL,
        provider: "KUCOIN",
        providerLabel: "KuCoin",
        accountContextLabel: "NORMAL / KuCoin",
        isProp: false,
    }),
    PROP: Object.freeze({
        mode: "PROP",
        accountMode: ACCOUNT_MODE.PROP,
        provider: "HYROTRADER",
        providerLabel: "HyroTrader",
        accountContextLabel: "PROP / HyroTrader",
        isProp: true,
    }),
});

export function resolveProviderContext(accountMode) {
    return accountMode === ACCOUNT_MODE.PROP ? PROVIDER_CONTEXT.PROP : PROVIDER_CONTEXT.NORMAL;
}

const text = (value, fallback = "UNAVAILABLE") => (
    typeof value === "string" && value.trim() ? value.trim() : fallback
);

export function selectionStatusLabel(status) {
    if (!status || typeof status !== "object") return "UNAVAILABLE";
    return text(status.providerSelection?.status)
        !== "UNAVAILABLE"
        ? text(status.providerSelection?.status)
        : text(status.autoRuntime?.runtimeState);
}

export function selectedSymbolLabel(status) {
    const providerSymbol = status?.providerSelection?.selectedSymbol;
    if (typeof providerSymbol === "string" && providerSymbol.trim()) return providerSymbol.trim();
    const activeSymbol = status?.activeSymbol;
    if (typeof activeSymbol === "string" && activeSymbol.trim()) return activeSymbol.trim();
    return "NO_EXECUTABLE_SYMBOL";
}

export function executionEligibilityLabel(status) {
    const execution = status?.executionEligibility;
    if (!execution || typeof execution !== "object") return "UNAVAILABLE";
    const availability = String(execution.availability || "").toUpperCase();
    const executionStatus = String(execution.status || "").toUpperCase();
    if (executionStatus && executionStatus !== "UNAVAILABLE") return executionStatus;
    if (availability === "UNAVAILABLE") return "UNAVAILABLE";
    return "NOT_EVALUATED";
}

export function blockingReasonLabel(status) {
    if (!status || typeof status !== "object") return "NONE REPORTED";
    const currentReason = status.executionEligibility?.reasonCodes?.[0];
    if (typeof currentReason === "string" && currentReason.trim()) return currentReason.trim();
    const reason = status.reasons?.[0];
    if (typeof reason === "string" && reason.trim()) return reason.trim();
    return "NONE REPORTED";
}
