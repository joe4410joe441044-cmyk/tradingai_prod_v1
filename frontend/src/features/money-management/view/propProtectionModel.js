// Calculations use integer hundredths of a percentage point.
export const PROP_PROTECTION_POLICY = { version: "protection-preview-v1", bufferRatio: 10, warningGapRatio: 10 };
export const PROTECTION_ROWS = {
    dailyLoss: ["Daily Loss Protection", "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT"],
    maximumLoss: ["Maximum Loss Protection", "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT"],
    maximumLossPerTrade: ["Max Loss per Trade Protection", "CLOSED_POSITION_NET_LOSS_VS_INITIAL_BALANCE"],
};
export const PROTECTION_FIELDS = ["stop", "warning", "buffer"];
export const PROTECTION_VALIDATION = {
    VALID: "VALID", WARNING: "WARNING", INVALID: "INVALID", UNVERIFIABLE: "UNVERIFIABLE",
};

export function protectionPoints(value) {
    if (typeof value !== "string" || !/^\d{1,3}(?:\.\d{1,2})?$/.test(value)) return null;
    return Math.round(Number(value) * 100);
}

export const formatProtectionPoints = (points) => points == null ? "UNKNOWN" : (points / 100).toFixed(2);

export const formatProtectionRate = (points, field = "stop") => points == null
    ? "UNKNOWN"
    : `${formatProtectionPoints(points)}${field === "buffer" ? " pp" : "%"}`;

export function createProtectionDraft() {
    return Object.fromEntries(Object.keys(PROTECTION_ROWS).map((id) => [id, {
        enabled: false,
        warningEnabled: false,
        stop: { mode: "AUTO", custom: "" },
        warning: { mode: "AUTO", custom: "" },
        buffer: { mode: "AUTO", custom: "" },
    }]));
}

export function protectionScope(contract) {
    if (!contract.version || !contract.size) return null;
    return JSON.stringify([contract.provider.id, contract.program.id, contract.version.id,
        contract.size.denomination, contract.size.amount, contract.phase.id]);
}

export function protectionRuleFingerprint(contract) {
    // Metadata refreshes alone should not invalidate an existing setting.
    const canonical = JSON.stringify(Object.keys(contract.rules).sort().map((id) => {
        const rule = contract.rules[id];
        return [
            id, rule.status, rule.value, rule.unit, rule.calculationMethod, rule.referenceBasis,
            rule.thresholdBasis, rule.measurementBasis, rule.floatingPnlIncluded, rule.feesIncluded,
            rule.resetTime, rule.resetTimezone, rule.breachCondition,
        ];
    }));
    // FNV-1a is a change detector. The stored settings only contain the digest.
    let fingerprint = 0xcbf29ce484222325n;
    for (const byte of new TextEncoder().encode(canonical)) {
        fingerprint = BigInt.asUintN(64, (fingerprint ^ BigInt(byte)) * 0x100000001b3n);
    }
    return `v1-${fingerprint.toString(16).padStart(16, "0")}`;
}

function selectedPoints(setting, auto) {
    return setting.mode === "AUTO" ? auto : protectionPoints(setting.custom);
}

function warningBefore(stop) {
    if (stop == null || stop <= 0) return null;
    return stop - Math.ceil(stop * PROP_PROTECTION_POLICY.warningGapRatio / 100);
}

function calculateRow(rule, method, settings, blocked) {
    const limit = rule.status === "VERIFIED" && rule.unit === "%" ? protectionPoints(String(rule.value)) : null;
    const usable = !blocked && limit != null && limit > 1 && method === rule.calculationMethod;
    if (!usable) {
        const selected = Object.fromEntries(PROTECTION_FIELDS.map((field) => [field, selectedPoints(settings[field], null)]));
        const errors = Object.fromEntries(PROTECTION_FIELDS.flatMap((field) => {
            const { mode, custom } = settings[field];
            return mode === "CUSTOM" && custom !== "" && (selected[field] == null || (field !== "warning" && selected[field] <= 0))
                ? [[field, "下書きには小数2桁までの有効な数値を入力してください。"]]
                : [];
        }));
        return { limit, status: rule.status, settings, auto: {}, selected, errors, remaining: null,
            usable, validation: Object.keys(errors).length ? "INVALID" : "UNVERIFIABLE" };
    }

    const autoBuffer = Math.ceil(limit * PROP_PROTECTION_POLICY.bufferRatio / 100);
    const autoStop = limit - autoBuffer;
    const buffer = selectedPoints(settings.buffer, autoBuffer);
    const effectiveAutoStop = buffer > 0 && buffer < limit ? limit - buffer : null;
    const stop = selectedPoints(settings.stop, effectiveAutoStop);
    const effectiveAutoWarning = warningBefore(stop);
    const warning = selectedPoints(settings.warning, effectiveAutoWarning);
    const remaining = stop == null ? null : limit - stop;
    const errors = {};

    if (buffer == null || buffer <= 0 || buffer >= limit) errors.buffer = "余裕幅は0より大きく、契約上限未満の数値を入力してください。";
    if (stop == null || stop <= 0 || stop >= limit) {
        errors.stop = "STOPは0より大きく、契約上限未満の数値を入力してください。";
    } else if (remaining < buffer) {
        errors.stop = "STOPと契約上限の差が、設定した余裕幅を下回っています。";
    }
    if (warning == null || warning < 0 || stop == null || warning >= stop) {
        errors.warning = "警告しきい値は0以上、STOP未満の数値を入力してください。";
    }
    const narrowBuffer = remaining > 0 && remaining < autoBuffer;
    const warningGap = warning == null || stop == null ? null : stop - warning;
    const recommendedWarningGap = stop == null ? null : Math.ceil(stop * PROP_PROTECTION_POLICY.warningGapRatio / 100);
    const narrowWarningGap = warningGap > 0 && warningGap < recommendedWarningGap;
    const validation = Object.keys(errors).length ? "INVALID" : narrowBuffer || narrowWarningGap ? "WARNING" : "VALID";

    return {
        limit, status: rule.status, settings, usable, errors, remaining, selected: { stop, warning, buffer },
        auto: { stop: autoStop, warning: warningBefore(autoStop), buffer: autoBuffer },
        autoWithSettings: { stop: effectiveAutoStop, warning: effectiveAutoWarning, buffer: autoBuffer },
        validation, narrowBuffer, warningGap, narrowWarningGap, recommendedWarningGap,
    };
}

export function buildPropProtection(contract, draft) {
    const scope = protectionScope(contract);
    let blocked = null;
    if (!contract.version) blocked = "契約バージョンを選択してください。";
    else if (Object.values(contract.rules).some(({ status }) => status === "CONFLICT")) blocked = "契約資料に矛盾があるため計算を保留しています。";
    else if (contract.scopeWarning) blocked = contract.scopeWarning;
    else if (!scope) blocked = "口座サイズを選択してください。";
    const rows = Object.fromEntries(Object.entries(PROTECTION_ROWS)
        .filter(([id]) => id !== "maximumLossPerTrade" || !["UNKNOWN", "NOT_APPLICABLE"].includes(contract.rules[id].status))
        .map(([id, [, method]]) => [id, calculateRow(contract.rules[id], method, draft[id], blocked)]));
    const outdated = Object.values(contract.rules).some((rule) =>
        rule.status === "OUTDATED" || rule.evidence?.some((source) => source.status === "OUTDATED"));
    const statuses = Object.values(rows).map((row) => row.validation);
    const validation = [PROTECTION_VALIDATION.INVALID, PROTECTION_VALIDATION.UNVERIFIABLE, PROTECTION_VALIDATION.WARNING]
        .find((status) => statuses.includes(status) || (status === "WARNING" && outdated)) ?? PROTECTION_VALIDATION.VALID;
    return {
        scope, rows, blocked, outdated, validation,
        fingerprint: protectionRuleFingerprint(contract),
        valid: validation === "VALID" || validation === "WARNING",
        draftOnly: validation === "UNVERIFIABLE",
    };
}
