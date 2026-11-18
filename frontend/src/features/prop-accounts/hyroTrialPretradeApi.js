import { authenticatedControlRequest } from "../auth/operatorAuth.js";

export const HYRO_PRETRADE_PATH = "/api/prop-accounts/hyro-trial/pretrade";
export const HYRO_PRETRADE_MAX_AGE_MS = 5 * 60 * 1000;
export const HYRO_PRETRADE_READY_STATES = Object.freeze(["READY", "READY_SAMPLE"]);

const FORBIDDEN_KEY = /token|secret|credential|authorization|publicid|trialid|accountid/i;

const hasForbiddenKey = (value) => {
    if (!value || typeof value !== "object") return false;
    return Object.entries(value).some(([key, nested]) => (
        FORBIDDEN_KEY.test(key) || hasForbiddenKey(nested)
    ));
};

const text = (value) => (
    typeof value === "string" && value.trim() ? value : null
);

const object = (value) => (
    value && typeof value === "object" && !Array.isArray(value) ? value : null
);

export function isHyroPretradeReadyState(state) {
    return HYRO_PRETRADE_READY_STATES.includes(state);
}

export function hyroPretradeFreshness(value, now = Date.now()) {
    const observedAt = Date.parse(value?.observedAt);
    if (!Number.isFinite(observedAt)) return Object.freeze({ fresh: false, ageSeconds: null });
    const ageSeconds = Math.max(0, Math.floor((now - observedAt) / 1000));
    return Object.freeze({
        fresh: ageSeconds <= HYRO_PRETRADE_MAX_AGE_MS / 1000,
        ageSeconds,
    });
}

export function validateHyroPretrade(value) {
    if (!value || typeof value !== "object" || Array.isArray(value) || hasForbiddenKey(value)) return null;
    const target = object(value.target);
    const order = object(value.order);
    const containment = object(value.containment);
    const freshness = hyroPretradeFreshness(value);
    if (
        !isHyroPretradeReadyState(value.state)
        || !text(value.source)
        || !text(value.observedAt)
        || !freshness.fresh
        || !target
        || target.accountVerified !== true
        || !text(target.account)
        || !text(target.stage)
        || !text(target.expiry)
        || !order
        || order.symbol !== "BTCUSDT"
        || order.side !== "BUY"
        || order.type !== "MARKET"
        || order.leverage !== "1x"
        || !text(order.quantity)
        || !text(order.estimatedNotional)
        || order.maximumSubmissions !== 1
        || !containment
        || !text(containment.lossMonitoringThreshold)
        || !text(containment.monitoringDeadline)
        || !text(containment.cancel)
        || !text(containment.close)
        || !text(containment.fill)
        || !Array.isArray(value.blockers)
        || !value.blockers.every((item) => typeof item === "string")
        || value.mutationCalls !== 0
        || value.orderCalls !== 0
    ) return null;
    return Object.freeze({
        state: value.state,
        source: value.source,
        observedAt: value.observedAt,
        ageSeconds: freshness.ageSeconds,
        stale: false,
        target: Object.freeze({
            account: target.account,
            accountVerified: true,
            stage: target.stage,
            expiry: target.expiry,
        }),
        order: Object.freeze({
            symbol: "BTCUSDT",
            side: "BUY",
            type: "MARKET",
            leverage: "1x",
            quantity: order.quantity,
            estimatedNotional: order.estimatedNotional,
            maximumSubmissions: 1,
            referencePrice: text(order.referencePrice) || "UNKNOWN",
            initialMargin: text(order.initialMargin) || "UNKNOWN",
            allInCost: text(order.allInCost) || "UNKNOWN",
            instrumentConstraints: text(order.instrumentConstraints) || "PREFLIGHT_CONFIRMED_UNKNOWN_FIELDS",
        }),
        containment: Object.freeze({
            lossMonitoringThreshold: containment.lossMonitoringThreshold,
            monitoringDeadline: containment.monitoringDeadline,
            cancel: containment.cancel,
            close: containment.close,
            fill: containment.fill,
            stop: text(containment.stop) || "place直後に新規entryを遮断。取消・決済の代用ではない",
        }),
        blockers: Object.freeze([...value.blockers]),
        toolCalls: text(value.toolCalls) || "READ_OR_PREVIEW_ONLY",
        mutationCalls: 0,
        orderCalls: 0,
    });
}

export async function fetchHyroPretrade({ signal } = {}) {
    try {
        const response = await authenticatedControlRequest(HYRO_PRETRADE_PATH, {
            method: "GET",
            headers: { Accept: "application/json" },
            signal,
        });
        let body = null;
        try {
            body = await response.json();
        } catch {
            body = null;
        }
        const pretrade = response.ok && body?.ok === true
            ? validateHyroPretrade(body.pretrade)
            : null;
        if (pretrade) return { ok: true, status: response.status, pretrade };
        return {
            ok: false,
            status: response.status,
            code: typeof body?.error?.code === "string"
                ? body.error.code
                : "HYRO_PRETRADE_UNAVAILABLE",
        };
    } catch {
        return { ok: false, status: 0, code: "HYRO_PRETRADE_NETWORK_FAILED" };
    }
}
