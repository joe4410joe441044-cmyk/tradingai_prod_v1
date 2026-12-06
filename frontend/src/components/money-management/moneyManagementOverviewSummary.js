export function displayRuntimeNumber(value) {
    if (value == null || value === "" || value === "UNKNOWN") return "未取得";
    const number = Number(value);
    return Number.isFinite(number) ? String(number) : "未取得";
}

export function latestHistoryMetric(history, viewAuthority, metric) {
    if (!history || history.authority !== viewAuthority || history.historyState !== "READY" || !Array.isArray(history.history)) {
        return "未取得";
    }
    const latest = [...history.history].sort((left, right) => (left.sequence ?? 0) - (right.sequence ?? 0)).at(-1);
    return displayRuntimeNumber(latest?.metrics?.[metric]);
}

export function overviewMetric({ fresh = false, runtimeValue, historyValue = "未取得" } = {}) {
    if (fresh) {
        const runtime = displayRuntimeNumber(runtimeValue);
        if (runtime !== "未取得") return { value: runtime, source: "RUNTIME" };
    }
    if (historyValue !== "未取得") return { value: historyValue, source: "HISTORICAL" };
    return { value: "未取得", source: "UNAVAILABLE" };
}

export function remainingLossCapacity(limit, current) {
    if (limit == null || current == null || limit === "" || current === "" || limit === "UNKNOWN" || current === "UNKNOWN") return "未取得";
    const parsedLimit = Number(limit);
    const parsedCurrent = Number(current);
    if (!Number.isFinite(parsedLimit) || !Number.isFinite(parsedCurrent)) return "未取得";
    return String(parsedLimit - parsedCurrent);
}
