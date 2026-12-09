import { authenticatedControlRequest } from "../auth/operatorAuth.js";

export const HYRO_PRETRADE_PATH = "/api/prop-accounts/hyro-trial/pretrade";
export const HYRO_PRETRADE_MAX_AGE_MS = 5 * 60 * 1000;
export const HYRO_PRETRADE_READY_STATES = Object.freeze(["READY", "READY_SAMPLE"]);
export const HYRO_PRETRADE_STATES = Object.freeze(["READY", "READY_SAMPLE", "PARTIAL", "BLOCKED"]);
export const HYRO_PRETRADE_READ_STATUSES = Object.freeze(["SUCCESS", "PARTIAL", "FAILED"]);
export const HYRO_PRETRADE_EXPIRY_STATUSES = Object.freeze(["CONFIRMED", "UNCONFIRMED", "EXPIRED", "OPERATOR_INPUT"]);
export const HYRO_PRETRADE_EXPIRY_SOURCES = Object.freeze(["OFFICIAL", "OPERATOR_INPUT", "UNKNOWN"]);

const FORBIDDEN_KEY = /token|secret|credential|authorization|publicid|trialid|accountid/i;
const DIAGNOSTIC_ITEMS = new Set(["challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview"]);
const DIAGNOSTIC_STAGES = new Set([...DIAGNOSTIC_ITEMS, "inventory", "NONE"]);
const ERROR_CATEGORIES = new Set(["AUTH_SCOPE", "INVALID_ARGUMENT", "ACCOUNT_OR_STAGE", "PROVIDER_UNAVAILABLE", "RATE_LIMIT", "UNKNOWN"]);
const ERROR_CONFIDENCES = new Set(["HIGH", "MEDIUM", "LOW", "NONE"]);
const SAFE_FAILURE_CODE = /^HYRO_[A-Z0-9_]{1,64}$/;
const SAFE_EVIDENCE = /^[A-Z][A-Z0-9_]{0,63}$/;
const SAFE_TARGET_KEY = /^[a-f0-9]{16,64}$/;
const VALIDITY_BOOLEANS = ["targetMatches", "challengeActive", "stageConfirmed", "riskConfirmed", "instrumentConfirmed", "positionsComplete", "ordersComplete"];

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

const sanitizeReadDiagnostics = (value) => {
    const source = object(value);
    if (!source) return null;
    const result = {};
    if (DIAGNOSTIC_STAGES.has(source.failureStage)) result.failureStage = source.failureStage;
    if (typeof source.inventoryVerified === "boolean") result.inventoryVerified = source.inventoryVerified;
    if (Array.isArray(source.itemsObtained)) {
        result.itemsObtained = source.itemsObtained.filter((item) => typeof item === "string" && DIAGNOSTIC_ITEMS.has(item));
    }
    const codes = object(source.failureCodes);
    if (codes) {
        result.failureCodes = Object.fromEntries(
            Object.entries(codes).filter(([name, code]) => (
                DIAGNOSTIC_ITEMS.has(name) && typeof code === "string" && SAFE_FAILURE_CODE.test(code)
            )),
        );
    }
    const classifications = object(source.errorClassifications);
    if (classifications) {
        const clean = {};
        for (const [name, classification] of Object.entries(classifications)) {
            const entry = object(classification);
            if (!DIAGNOSTIC_ITEMS.has(name) || !entry) continue;
            if (!ERROR_CATEGORIES.has(entry.category) || !ERROR_CONFIDENCES.has(entry.confidence)) continue;
            if (!Array.isArray(entry.evidence) || !entry.evidence.every((item) => typeof item === "string" && SAFE_EVIDENCE.test(item))) continue;
            clean[name] = Object.freeze({
                category: entry.category,
                confidence: entry.confidence,
                evidence: Object.freeze([...entry.evidence]),
                jsonrpcCode: Number.isInteger(entry.jsonrpcCode) ? entry.jsonrpcCode : null,
                httpStatus: Number.isInteger(entry.httpStatus) ? entry.httpStatus : null,
            });
        }
        if (Object.keys(clean).length > 0) result.errorClassifications = Object.freeze(clean);
    }
    return Object.keys(result).length > 0 ? Object.freeze(result) : null;
};

const sanitizePreOrderValidity = (value) => {
    const source = object(value);
    if (!source || !["PASS", "BLOCKED"].includes(source.status)) return null;
    const result = { status: source.status };
    for (const name of VALIDITY_BOOLEANS) {
        if (typeof source[name] === "boolean") result[name] = source[name];
    }
    if (HYRO_PRETRADE_EXPIRY_STATUSES.includes(source.expiryStatus)) result.expiryStatus = source.expiryStatus;
    for (const name of ["hardReasons", "unknownReasons"]) {
        if (Array.isArray(source[name])) {
            result[name] = source[name].filter((item) => typeof item === "string" && SAFE_FAILURE_CODE.test(item));
        }
    }
    return Object.freeze(result);
};

export function isHyroPretradeReadyState(state) {
    return HYRO_PRETRADE_READY_STATES.includes(state);
}

export function hasHyroPretradeProjection(value) {
    return Boolean(
        value
        && typeof value === "object"
        && value.target
        && value.order
        && value.containment
    );
}

export const HYRO_PRETRADE_READ_ITEMS = Object.freeze([
    "challenge", "stage", "metrics", "positions", "openOrders", "instrument", "preview",
]);

// Per-item connection outcome only.  It never asserts order readiness; a
// projection may be displayed while stale without becoming order-eligible.
export function pretradeReadItemStatuses(read) {
    const source = object(read) || {};
    const present = {
        challenge: object(source.challenge) !== null && text(source.challenge?.status) !== null,
        stage: object(source.stage) !== null && text(source.stage?.type) !== null,
        metrics: object(source.metrics) !== null,
        positions: Array.isArray(source.positions),
        openOrders: Array.isArray(source.openOrders),
        instrument: object(source.instrument) !== null,
        preview: object(source.preview) !== null,
    };
    return Object.freeze(HYRO_PRETRADE_READ_ITEMS.map((name) => Object.freeze({
        name,
        status: present[name] ? "SUCCESS" : "UNAVAILABLE",
    })));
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
    const state = text(value.state);
    const readStatus = text(value.readStatus)
        || (HYRO_PRETRADE_READY_STATES.includes(state) ? "SUCCESS" : state === "PARTIAL" ? "PARTIAL" : "FAILED");
    const expiryStatus = text(target?.expiryStatus)
        || (text(target?.expiry) ? "CONFIRMED" : "UNCONFIRMED");
    const expirySource = text(target?.expirySource)
        || (text(target?.expiry) ? "OPERATOR_INPUT" : "UNKNOWN");
    const targetKey = text(target?.key);
    const targetBinding = text(target?.binding) || (targetKey ? "BOUND" : "UNBOUND");
    if (
        !HYRO_PRETRADE_STATES.includes(state)
        || !HYRO_PRETRADE_READ_STATUSES.includes(readStatus)
        || !HYRO_PRETRADE_EXPIRY_STATUSES.includes(expiryStatus)
        || !HYRO_PRETRADE_EXPIRY_SOURCES.includes(expirySource)
        || (targetKey && !SAFE_TARGET_KEY.test(targetKey))
        || !["BOUND", "UNBOUND"].includes(targetBinding)
        || !text(value.source)
        || !text(value.observedAt)
        || freshness.ageSeconds === null
        || !target
        || typeof target.accountVerified !== "boolean"
        || !text(target.account)
        || !text(target.stage)
        || !order
        || order.symbol !== "BTCUSDT"
        || order.side !== "BUY"
        || order.type !== "MARKET"
        || order.leverage !== "1x"
        || (order.quantity != null && !text(order.quantity))
        || (order.estimatedNotional != null && !text(order.estimatedNotional))
        || order.maximumSubmissions !== 1
        || !containment
        || !text(containment.lossMonitoringThreshold)
        || !text(containment.monitoringDeadline)
        || !text(containment.cancel)
        || !text(containment.close)
        || !text(containment.fill)
        || !Array.isArray(value.blockers)
        || !value.blockers.every((item) => typeof item === "string")
        || text(value.orderAuthority || "BLOCKED") !== "BLOCKED"
        || value.mutationCalls !== 0
        || value.orderCalls !== 0
    ) return null;
    return Object.freeze({
        state,
        readStatus,
        expiryStatus,
        expirySource,
        source: value.source,
        observedAt: value.observedAt,
        ageSeconds: freshness.ageSeconds,
        stale: freshness.ageSeconds > HYRO_PRETRADE_MAX_AGE_MS / 1000,
        target: Object.freeze({
            account: target.account,
            accountVerified: target.accountVerified,
            stage: target.stage,
            expiry: text(target.expiry),
            expiryStatus,
            expirySource,
            key: targetKey,
            binding: targetBinding,
        }),
        read: object(value.read) ? Object.freeze({ ...value.read }) : null,
        readDiagnostics: sanitizeReadDiagnostics(value.readDiagnostics),
        preOrderValidity: sanitizePreOrderValidity(value.preOrderValidity),
        order: Object.freeze({
            symbol: "BTCUSDT",
            side: "BUY",
            type: "MARKET",
            leverage: "1x",
            quantity: text(order.quantity),
            quantityBasis: text(order.quantityBasis) || "UNKNOWN",
            estimatedNotional: text(order.estimatedNotional),
            notionalBasis: text(order.notionalBasis) || "UNKNOWN",
            notionalCap: text(order.notionalCap) || "100 USDT (MARKET price movement not guaranteed)",
            maximumSubmissions: 1,
            referencePrice: text(order.referencePrice) || "UNKNOWN",
            priceSource: text(order.priceSource) || "UNKNOWN",
            priceObservedAt: text(order.priceObservedAt) || value.observedAt,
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
        orderAuthority: "BLOCKED",
        blockers: Object.freeze([...value.blockers]),
        individualBlockers: object(value.individualBlockers)
            ? Object.freeze({ ...value.individualBlockers })
            : null,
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
