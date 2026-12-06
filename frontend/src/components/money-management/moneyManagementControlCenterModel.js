const KNOWN_MODES = new Set(["PAPER", "LIVE"]);

function knownMode(mode) {
    return KNOWN_MODES.has(mode) ? mode : "UNKNOWN";
}

export function resolveModeDisplay(runtimeMode, reportedMode) {
    const runtime = knownMode(runtimeMode);
    const reported = reportedMode == null || reportedMode === ""
        ? null
        : knownMode(reportedMode);
    if (reported == null || reported === runtime) {
        return {
            mismatch: false,
            items: [{
                label: "MODE",
                value: runtime,
                detail: "RUNTIME MODE。別経路のモードと異なるときだけ両方を表示します。",
            }],
        };
    }
    return {
        mismatch: true,
        items: [
            {
                label: "RUNTIME MODE",
                value: runtime,
                detail: "取引Runtimeのモード",
            },
            {
                label: "REPORTED MODE",
                value: reported,
                detail: "別経路のモードです。不一致は隠していません。",
            },
        ],
    };
}

export function resolveActiveRulesDisplay({
    isProp = false,
    configuration = null,
    configurationFailed = false,
} = {}) {
    if (isProp) {
        return {
            value: "未取得",
            detail: "PROPのルール数は未接続です。NORMALの件数は使いません。",
        };
    }
    if (configurationFailed) {
        return {
            value: "UNKNOWN",
            detail: "設定の取得に失敗しました。0件とは扱いません。",
        };
    }
    const rules = configuration?.authority?.effectiveRules;
    if (!configuration || !Array.isArray(rules)) {
        return {
            value: "未取得",
            detail: "effectiveRulesの取得前です。MM OFFを0件とは扱いません。",
        };
    }
    return {
        value: String(rules.length),
        detail: rules.length === 0
            ? "取得成功。有効ルールは0件です。"
            : "取得済みのeffectiveRules件数です。保存済みONとは別です。",
    };
}

export function resolveRuntimeMetric(connected, metric, unit = "") {
    if (!connected || metric == null || metric === "" || metric === "UNKNOWN") return "未取得";
    return `${metric}${unit ? ` ${unit}` : ""}`;
}
