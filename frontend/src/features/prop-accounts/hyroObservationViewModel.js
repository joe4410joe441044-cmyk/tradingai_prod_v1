const UNKNOWN = "未確認";
const DECIMAL = /^-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?$/;

const valueOrUnknown = (value) => (
    value === null || value === undefined || value === "" ? UNKNOWN : String(value)
);

const decimalText = (value) => {
    if (typeof value === "number" && Number.isFinite(value)) return String(value);
    if (typeof value !== "string") return null;
    const trimmed = value.trim();
    return DECIMAL.test(trimmed) ? trimmed : null;
};

const groupInteger = (integer) => integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");

export function formatDecimalDisplay(value, { maxFractionDigits = 6 } = {}) {
    const text = decimalText(value);
    if (text === null) return UNKNOWN;
    const negative = text.startsWith("-");
    const unsigned = negative ? text.slice(1) : text;
    const [integer, fraction = ""] = unsigned.split(".");
    const sign = negative ? "−" : "";
    const grouped = groupInteger(integer);
    if (!fraction) return `${sign}${grouped}`;
    const limit = Number.isInteger(maxFractionDigits) && maxFractionDigits >= 0
        ? maxFractionDigits
        : 6;
    let shown = fraction.slice(0, limit);
    if (/[1-9]/.test(fraction) && !/[1-9]/.test(`${integer}${shown}`)) {
        shown = fraction;
    }
    shown = shown.replace(/0+$/, "");
    return shown ? `${sign}${grouped}.${shown}` : `${sign}${grouped}`;
}

const fractionDigitsOf = (step) => {
    const text = decimalText(step);
    if (text === null) return null;
    const [, fraction = ""] = text.split(".");
    return fraction.length;
};

export function formatQuantityDisplay(value, step) {
    const digits = fractionDigitsOf(step);
    return formatDecimalDisplay(value, { maxFractionDigits: digits === null ? 18 : digits });
}

export function formatObservedAtUtc(iso) {
    const parsed = Date.parse(iso);
    if (!Number.isFinite(parsed)) return UNKNOWN;
    return new Date(parsed).toISOString().replace("T", " ").replace(".000Z", "Z");
}

export function formatObservedAtJst(iso) {
    const parsed = Date.parse(iso);
    if (!Number.isFinite(parsed)) return UNKNOWN;
    try {
        const formatted = new Intl.DateTimeFormat("ja-JP", {
            dateStyle: "medium",
            timeStyle: "medium",
            timeZone: "Asia/Tokyo",
        }).format(new Date(parsed));
        return `${formatted} JST`;
    } catch {
        return `${formatObservedAtUtc(iso)} UTC`;
    }
}

export function formatObservedAt(iso) {
    return formatObservedAtUtc(iso);
}

export function formatAge(seconds) {
    if (!Number.isFinite(seconds) || seconds < 0) return UNKNOWN;
    const total = Math.floor(seconds);
    if (total < 60) return `${total}秒前`;
    if (total < 3600) return `${Math.floor(total / 60)}分前`;
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    return `${hours}時間${minutes}分前`;
}

export const DATA_KINDS = Object.freeze({
    REAL_OBSERVATION: "保存実観測",
    SYNTHETIC: "合成検証",
    UNKNOWN: "未確認",
    REAL_PLUS_UNKNOWN: "保存実観測 + 未確認",
    REAL_PLUS_SYNTHETIC: "保存実観測 + 合成検証",
});

export const BLOCKER_LABELS = Object.freeze({
    FF_CONTRACT_ISOLATED_NOT_INTEGRATED: "FF正式契約が未統合（隔離候補のみ）",
    NO_CONFIRMED_LIVE_MARKET_FEED: "ライブ市場データが未接続",
    PROVIDER_UNIVERSE_UNKNOWN: "Provider全銘柄一覧が未取得",
    RESTRICTED_TO_REGISTERED_ALLOWLIST: "登録銘柄のみに制限",
    INSTRUMENT_CONTRACT_INCOMPLETE: "契約条件の一部が未取得",
    ACCOUNT_ELIGIBILITY_NOT_PROVEN: "口座の取引適格性が未証明",
    CONDITIONAL_ORDERS_UNCONFIRMED: "条件注文が未取得（0件と断定しない）",
    NO_MARKET_DATA_COMPATIBILITY: "市場データ互換性が未確認",
    NO_AUTHORITATIVE_CAPITAL_ELIGIBILITY: "正式な資金適格性が未確認",
    AUTOPILOT_NOT_READY: "自動運転の準備が未完了",
});

export const REASON_LABELS = Object.freeze({
    DATA_UNAVAILABLE: "判断に必要なデータがない",
    NO_RANKABLE_MARKET: "選定可能な市場がない",
    NO_EXECUTABLE_SYMBOL: "執行可能な銘柄がない",
    RANKED_CANDIDATES_AVAILABLE: "分析rankingあり",
    MM_ENTRY_LOCKED: "資金管理によりエントリー不可",
    PROP_AUTHORITY_UNAVAILABLE: "PROP権限が未確認",
    ACCOUNT_INSTRUMENT_ELIGIBILITY_UNKNOWN: "口座の取引適格性が未確認",
    CAPITAL_AUTHORITY_INCOMPLETE: "資金権限が不足",
    LIQUIDITY_NOT_EVALUATED: "執行候補がないため流動性は未評価",
    NO_TRADE: "取引しない",
    HOLD: "HOLD",
    LIQUIDITY_INSTABILITY: "流動性が不安定",
    NOT_SIZED: "数量未計算",
    NO_CONFIRMED_LIVE_MARKET_FEED_FOR_HYRO_UNIVERSE: "Hyro対象のライブ市場データが未接続",
    PROVIDER_UNIVERSE_NOT_CONFIRMED: "Provider全銘柄一覧が未確認",
});

export function summarizeBlocker(code) {
    return BLOCKER_LABELS[code] || valueOrUnknown(code);
}

export function summarizeReason(code) {
    return REASON_LABELS[code] || valueOrUnknown(code);
}

export function summarizeBlockers(blockers) {
    if (!Array.isArray(blockers)) return [];
    return [...new Set(blockers)].map((code) => Object.freeze({
        code,
        label: summarizeBlocker(code),
    }));
}

export const COMPLETENESS_LABELS = Object.freeze({
    COMPLETE: "完全取得",
    PARTIAL: "部分取得",
    UNCONFIRMED_NOT_CALLED: "未確認（未取得）— 0件と断定しません",
    UNKNOWN: "不明",
    FLAT_CONFIRMED: "FLAT確認済み（観測時点）",
});

export function universeScopeLabel(scope) {
    if (!scope) return { status: UNKNOWN, label: UNKNOWN, symbolsText: UNKNOWN, isUnknown: true };
    const status = String(scope.status || UNKNOWN);
    const symbols = Array.isArray(scope.symbols) ? scope.symbols : [];
    if (status === "UNKNOWN_UNIVERSE") {
        return {
            status,
            label: "UNKNOWN_UNIVERSE — 全銘柄一覧の取得に失敗（範囲不明）",
            symbolsText: "取得できず（0銘柄とは判定しません）",
            isUnknown: true,
        };
    }
    if (status === "RESTRICTED_REGISTERED_UNIVERSE") {
        return {
            status,
            label: "RESTRICTED_REGISTERED_UNIVERSE — 登録済み銘柄のみ（制限スコープ）",
            symbolsText: symbols.length ? symbols.join(", ") : "登録銘柄なし",
            isUnknown: false,
        };
    }
    return {
        status,
        label: status,
        symbolsText: symbols.length ? symbols.join(", ") : "なし",
        isUnknown: status !== "FULL_PROVIDER_SNAPSHOT",
    };
}

const microEdgeLabel = (value) => (
    value === "SYNTHETIC_ONLY_NOT_LIVE_READY"
        ? "合成検証のみ（ライブ未接続）"
        : valueOrUnknown(value)
);

function instrumentView(instrument) {
    return {
        symbol: valueOrUnknown(instrument?.symbol),
        contractType: valueOrUnknown(instrument?.contractType),
        venue: valueOrUnknown(instrument?.venue),
        qtyStep: valueOrUnknown(instrument?.qtyStep),
        minQty: valueOrUnknown(instrument?.minQty),
        maxQty: valueOrUnknown(instrument?.maxQty),
        minQtyText: formatQuantityDisplay(instrument?.minQty, instrument?.qtyStep),
        maxQtyText: formatQuantityDisplay(instrument?.maxQty, instrument?.qtyStep),
        tickSize: valueOrUnknown(instrument?.tickSize),
        minNotional: valueOrUnknown(instrument?.minNotional),
        category: valueOrUnknown(instrument?.category),
        qtyUnit: valueOrUnknown(instrument?.qtyUnit),
        contractMultiplier: valueOrUnknown(instrument?.contractMultiplier),
        maxLeverage: valueOrUnknown(instrument?.maxLeverage),
        takerFee: valueOrUnknown(instrument?.takerFee),
        observedAt: valueOrUnknown(instrument?.observedAt),
    };
}

export function ffContractLabel(ffContract) {
    if (ffContract?.current === "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED") {
        return "正式契約 存在（隔離候補）— 未統合 / orderAuthority=false";
    }
    return valueOrUnknown(ffContract?.current);
}

const metric = (label, value) => Object.freeze({ label, value });
const section = ({ id, title, state, dataKind, evidence, metrics, missing = [], note = null }) => Object.freeze({
    id,
    title,
    state,
    dataKind,
    evidence,
    metrics: Object.freeze(metrics.filter(Boolean)),
    missing: Object.freeze(missing.filter(Boolean)),
    note,
});

const countText = (value) => (Number.isInteger(value) ? String(value) : UNKNOWN);

function isSavedAnalysis(value) {
    return Boolean(value)
        && typeof value === "object"
        && value.notLiveObservation === true
        && value.orderAuthority === false
        && value.strategyEvaluated === false
        && typeof value.analysisStrategyEvaluated === "boolean"
        && Array.isArray(value.executionRootReasons);
}

export function buildHyroObservationView(model) {
    if (!model) return null;
    const account = model.account || {};
    const completeness = account.completeness || {};
    const universe = model.universe || {};
    const marketData = model.marketData || {};
    const readiness = model.readiness || {};
    const safety = model.safety || {};
    const decision = model.decisionOnly || {};
    const target = model.target || {};
    const source = model.source || {};
    const registeredInstruments = Array.isArray(universe.registeredScope?.instruments)
        ? universe.registeredScope.instruments
        : [];
    const primaryInstrument = registeredInstruments.length
        ? instrumentView(registeredInstruments[0])
        : null;
    const providerScope = universeScopeLabel(universe.providerScope);
    const registeredScope = universeScopeLabel(universe.registeredScope);
    const stale = model.freshness === "STALE" || model.stale === true;
    const observedAtJstText = formatObservedAtJst(model.observedAt);
    const observedAtUtcText = formatObservedAtUtc(model.observedAt);
    const ageText = formatAge(model.ageSeconds);
    const freshnessText = stale
        ? "STALE（保存観測が古い）"
        : "FRESH（保存観測）";
    const evidenceLine = `観測: ${observedAtJstText}（${observedAtUtcText}）`;
    const conditionalUnconfirmed = completeness.conditionalOpenOrders !== "COMPLETE";
    const flatObserved = completeness.flatClaim === "FLAT_CONFIRMED";
    // One composite, unambiguous FLAT statement. The observation can confirm a
    // flat position at observation time while conditional orders (or the
    // current position) remain unconfirmed; never phrase it as if the account
    // were confirmed FLAT right now.
    const flatCompositeState = !flatObserved
        ? "FLAT未確認（観測時点でも未確認）"
        : conditionalUnconfirmed
            ? "観測時点でFLAT（ポジション0 / 通常注文0）— 条件注文・現在の状態は未確認"
            : "観測時点でFLAT（条件注文も0件で確認）— 現在の状態は未確認";
    const autopilotText = readiness.autopilotReady === true ? "準備完了" : "自動運転 未準備";
    const liveFeedText = marketData.officialReadOnlyMarketFeedConfirmed === true
        ? "接続済み"
        : "未接続";
    const microEdgeMMText = microEdgeLabel(readiness.microEdgeMM);
    const blockerSummary = summarizeBlockers(model.blockers);
    const primaryCodes = [
        "NO_CONFIRMED_LIVE_MARKET_FEED",
        "PROVIDER_UNIVERSE_UNKNOWN",
        "FF_CONTRACT_ISOLATED_NOT_INTEGRATED",
        "CONDITIONAL_ORDERS_UNCONFIRMED",
        "AUTOPILOT_NOT_READY",
    ];
    const primaryBlockers = blockerSummary.filter(({ code }) => primaryCodes.includes(code));
    const visiblePrimaryBlockers = primaryBlockers.length > 0
        ? primaryBlockers
        : blockerSummary.slice(0, 5);
    const selectionText = valueOrUnknown(decision.selectionStatus || decision.reason);
    const microEdgeConnected = readiness.liveMarketFeedConnected === true;
    const saved = isSavedAnalysis(model.savedAnalysis) ? model.savedAnalysis : null;
    const analysisEvaluated = saved?.analysisStrategyEvaluated === true;
    const rootReasonText = saved
        ? (saved.executionRootReasons.length
            ? saved.executionRootReasons.map(summarizeReason).join(" / ")
            : UNKNOWN)
        : null;

    const sections = [
        section({
            id: "account-connection",
            title: "① 口座・接続状態",
            state: `${freshnessText} / 現在接続は未確認`,
            dataKind: DATA_KINDS.REAL_OBSERVATION,
            evidence: evidenceLine,
            metrics: [
                metric("Provider", valueOrUnknown(target.provider)),
                metric("執行Venue", valueOrUnknown(target.executionVenue)),
                metric("口座スコープ", valueOrUnknown(target.accountScope)),
                metric("Identity", target.identityVerified === true ? "確認済み（観測時点）" : "未確認"),
                metric("保存観測の鮮度", freshnessText),
            ],
            missing: [
                "Hyroへの現在接続: 未確認（この画面は保存観測のGETのみ）",
                "公式取得済み・保存観測であり、現在の接続状態ではありません",
            ],
        }),
        section({
            id: "market-selection",
            title: "② Market Selection",
            state: `${valueOrUnknown(decision.status)} / ${selectionText}`,
            dataKind: DATA_KINDS.REAL_PLUS_UNKNOWN,
            evidence: evidenceLine,
            metrics: [
                metric("Provider全銘柄", providerScope.symbolsText),
                metric("登録銘柄", registeredScope.symbolsText),
                metric("BTCUSDT登録", universe.btcPresentInRegisteredList === true ? "あり" : "確認できず"),
                metric("分析ranking", saved ? summarizeReason(saved.analysisRankingStatus) : UNKNOWN),
                metric("分析先頭", saved?.analysisTopSymbol ? saved.analysisTopSymbol : UNKNOWN),
                metric("執行status", saved ? summarizeReason(saved.executionStatus) : selectionText),
                metric("選定結果", selectionText),
                metric("主な理由", rootReasonText || summarizeReason(decision.reason)),
                primaryInstrument
                    ? metric(`契約数量 ${primaryInstrument.symbol}`, `${primaryInstrument.minQtyText} / ${primaryInstrument.maxQtyText}`)
                    : metric("契約数量", UNKNOWN),
                primaryInstrument
                    ? metric("数量ステップ / Tick", `${primaryInstrument.qtyStep} / ${primaryInstrument.tickSize}`)
                    : metric("数量ステップ / Tick", UNKNOWN),
                primaryInstrument
                    ? metric("最小取引額", primaryInstrument.minNotional)
                    : metric("最小取引額", UNKNOWN),
            ],
            missing: [
                "Provider全銘柄一覧: 未取得（0銘柄とは判定しません）",
                "口座の取引適格性: 未証明（掲載は取引適格性ではありません）",
                "契約条件: 一部未取得",
                "市場データ互換性: 未確認",
            ],
            note: "保存観測時点の選定結果です。現在のMarket Selectionではありません。",
        }),
        section({
            id: "strategy-micro-edge",
            title: "③ 戦略 / Microstructure Edge",
            state: analysisEvaluated
                ? `${summarizeReason(saved.microEdgeAction)} / ${summarizeReason(saved.microEdgeDecision)}（保存時点）`
                : `${microEdgeMMText} / ライブ市場データ ${liveFeedText}`,
            dataKind: analysisEvaluated ? DATA_KINDS.REAL_OBSERVATION : DATA_KINDS.SYNTHETIC,
            evidence: analysisEvaluated
                ? evidenceLine
                : `検証根拠: FF契約 ${valueOrUnknown(model.ffContract?.contractVersion)} / 観測時点 ${valueOrUnknown(model.ffContract?.atObservation)}`,
            metrics: analysisEvaluated
                ? [
                    metric("analysisStrategyEvaluated", "true"),
                    metric("執行経路 strategyEvaluated", "false"),
                    metric("action", summarizeReason(saved.microEdgeAction)),
                    metric("decision", summarizeReason(saved.microEdgeDecision)),
                    metric("理由", summarizeReason(saved.microEdgeReason)),
                    metric("orderAuthority", "false"),
                ]
                : [
                    metric("FF契約", ffContractLabel(model.ffContract)),
                    metric("FF orderAuthority", "false"),
                    metric("Micro Edge / MM", microEdgeMMText),
                    metric("ライブ市場データ", liveFeedText),
                ],
            missing: analysisEvaluated
                ? [
                    "この結果は保存時点の分析です。現在のライブ判定ではありません",
                    "執行経路の戦略評価は未実施（strategyEvaluated=false）",
                    rootReasonText ? `執行不可: ${rootReasonText}` : null,
                ]
                : [
                    "未接続能力: FF正式契約が未統合（隔離候補のみ）",
                    "未接続能力: ライブ市場データが未接続",
                    "未確認: 執行可能な銘柄（選定不可）",
                    "未接続能力: Microstructure Edge / MM 読み取りモデル（実判定なし・注文権限なし）",
                ],
            note: analysisEvaluated
                ? "保存時点のMicro Edge結果です。取引許可でも現在のライブ状態でもありません。"
                : "Micro Edge / MM は合成検証のみです。実判定・実接続ではありません。",
        }),
        section({
            id: "money-management",
            title: "④ Money Management・PROP制約",
            state: saved
                ? `保存時点 / ${summarizeReason(saved.moneyManagementStatus)} / ${rootReasonText}`
                : "PROP権限 未確認 / MM 合成検証のみ",
            dataKind: DATA_KINDS.REAL_PLUS_UNKNOWN,
            evidence: evidenceLine,
            metrics: [
                metric("Equity（観測時点・現在値ではありません）", formatDecimalDisplay(account.equity)),
                metric("Current loss（観測時点・現在値ではありません）", formatDecimalDisplay(account.currentLoss)),
                metric("Violations（観測時点）", countText(account.violationCount)),
                metric("PROPルール", "未接続（公式ルール権限なし）"),
                metric("MM判定", saved ? summarizeReason(saved.moneyManagementStatus) : microEdgeMMText),
                saved ? metric("執行不可の根本理由", rootReasonText) : null,
            ],
            missing: saved
                ? [
                    "利用可能証拠金・口座容量・PROP規則は保存名から未確定",
                    "この理由は保存時点の執行不可です。現在の取引許可ではありません",
                ]
                : [
                    "PROPルール / リスク設定連携: 設定連携未実装（入力欄は表示しません）",
                    "正式な資金適格性: 未確認",
                    "MMライブ判定: 未接続（合成検証のみ）",
                ],
            note: "口座値は観測時点の保存実観測です。通貨単位は保存観測に含まれないため未確認と表示します。",
        }),
        section({
            id: "execution-positions",
            title: "⑤ 実行・建玉・注文",
            state: flatCompositeState,
            dataKind: DATA_KINDS.REAL_OBSERVATION,
            evidence: evidenceLine,
            metrics: [
                metric("ポジション件数（観測時点）", countText(account.positionCount)),
                metric("通常注文件数（観測時点）", countText(account.openOrderCount)),
                metric("条件注文（観測時点）", COMPLETENESS_LABELS[completeness.conditionalOpenOrders] || UNKNOWN),
                metric("現在のFLAT", "未確認（この画面は保存観測のみ）"),
                metric("執行権限", "DISABLED / 未接続"),
            ],
            missing: [
                conditionalUnconfirmed ? "条件注文: 未取得（0件と断定しません）" : null,
                "現在のFLAT: 未確認（表示は観測時点のFLATです）",
                "執行・注文経路: 未接続（この画面から実行しません）",
            ],
            note: "通常注文と条件注文は取得範囲・完全性が異なります。",
        }),
        section({
            id: "trading-cycle",
            title: "⑥ Trading Cycle・開始準備状態",
            state: autopilotText,
            dataKind: `${DATA_KINDS.UNKNOWN} / ${DATA_KINDS.SYNTHETIC}`,
            evidence: `根拠: ${summarizeReason(readiness.reason)}（観測時点）`,
            metrics: [
                metric("Autopilot", autopilotText),
                metric("ライブ市場データ", liveFeedText),
                metric("Live eligibility", valueOrUnknown(readiness.liveEligibility)),
                metric("実Hyro START", "未接続（この画面から操作不可）"),
            ],
            missing: [
                "ライブ市場データ: 未接続",
                "実行権限: DISABLED / 未接続",
                "Trading Cycle開始準備: 未完了（自動運転未準備）",
            ],
            note: "開始・停止・モード変更はこの画面の対象外です。",
        }),
    ];

    return {
        badge: "公式取得済み・保存観測（閲覧専用）",
        disclaimer: "過去に取得した公式読み取りです。現在の残高・FLAT・注文適格性・接続状態として扱いません。",
        sourceLine: `出典: ${valueOrUnknown(source.observationVersion)} / evidence ${String(source.evidenceSha256 || "").slice(0, 12)}…`,
        observedAtText: observedAtUtcText,
        observedAtJstText,
        observedAtUtcText,
        ageText,
        freshness: model.freshness,
        // Historical observation markers. These values must always be shown with
        // their observation time and account identity; they are never the
        // current balance/equity/FLAT of the selected account.
        historical: true,
        notCurrentValue: true,
        accountIdentity: target.opaqueKey
            ? `opaque:${target.opaqueKey}`
            : UNKNOWN,
        freshnessText,
        stale,
        staleNote: "STALE は「保存観測が古い」ことを示します。現在の状態ではありません。",
        notLiveObservation: model.notLiveObservation === true,
        dataKindSummary: "保存実観測 / 合成検証 / 未確認 を領域ごとに分離",
        canExecute: "保存済み観測の再読込（GET）のみ",
        orderControlsEnabled: false,
        botControlsEnabled: false,
        analysisStrategyEvaluated: analysisEvaluated,
        strategyEvaluated: false,
        target: {
            provider: valueOrUnknown(target.provider),
            executionVenue: valueOrUnknown(target.executionVenue),
            accountScope: valueOrUnknown(target.accountScope),
            challengeStatus: valueOrUnknown(target.challengeStatus),
            stagePresent: target.stagePresent === true ? "あり" : "なし",
            stageType: valueOrUnknown(target.stageType),
            identityVerified: target.identityVerified === true ? "確認済み" : "未確認",
            opaqueKey: valueOrUnknown(target.opaqueKey),
        },
        account: {
            equityText: formatDecimalDisplay(account.equity),
            lossText: formatDecimalDisplay(account.currentLoss),
            violationText: countText(account.violationCount),
            positionCountText: countText(account.positionCount),
            openOrderCountText: countText(account.openOrderCount),
            positionsState: COMPLETENESS_LABELS[completeness.positions] || UNKNOWN,
            openOrdersState: COMPLETENESS_LABELS[completeness.openOrders] || UNKNOWN,
            conditionalOrdersState: COMPLETENESS_LABELS[completeness.conditionalOpenOrders] || UNKNOWN,
            conditionalOrdersUnconfirmed: conditionalUnconfirmed,
            flatClaim: COMPLETENESS_LABELS[completeness.flatClaim] || UNKNOWN,
        },
        universe: {
            providerScope,
            registeredScope,
            btcPresentInProviderList: universe.btcPresentInProviderList === true,
            btcPresentInRegisteredList: universe.btcPresentInRegisteredList === true,
            accountEligibilityIsNotListing: universe.accountEligibilityIsNotListing === true,
            scopeNote: valueOrUnknown(universe.scopeNote),
            instruments: registeredInstruments.map(instrumentView),
        },
        marketData: {
            dataVenue: valueOrUnknown(marketData.dataVenue),
            executionVenue: valueOrUnknown(marketData.executionVenue),
            liveEligibility: valueOrUnknown(marketData.liveEligibility),
            liveFeedConnected: marketData.officialReadOnlyMarketFeedConfirmed === true,
            liveFeedText,
            producerKinds: Array.isArray(marketData.producerKindsImplemented)
                ? marketData.producerKindsImplemented.join(", ")
                : UNKNOWN,
            snapshotTaken: marketData.snapshotTaken === true,
            reason: valueOrUnknown(marketData.reason),
        },
        ffContract: {
            label: ffContractLabel(model.ffContract),
            current: valueOrUnknown(model.ffContract?.current),
            atObservation: valueOrUnknown(model.ffContract?.atObservation),
            orderAuthority: false,
            contractVersion: valueOrUnknown(model.ffContract?.contractVersion),
        },
        readiness: {
            autopilotText,
            liveConnectedText: microEdgeConnected ? "接続済み" : "live市場データ 未接続",
            microEdgeMM: valueOrUnknown(readiness.microEdgeMM),
            microEdgeMMText,
            liveEligibility: valueOrUnknown(readiness.liveEligibility),
            reason: valueOrUnknown(readiness.reason),
        },
        decisionOnly: {
            status: valueOrUnknown(decision.status),
            reason: valueOrUnknown(decision.reason),
            selectionStatus: valueOrUnknown(decision.selectionStatus),
            reasonText: summarizeReason(decision.reason),
            orderSent: decision.orderSent === true,
            signal: decision.signal === null || decision.signal === undefined ? "none" : String(decision.signal),
            sizing: decision.sizing === null || decision.sizing === undefined ? "none" : String(decision.sizing),
        },
        safety: {
            mutationCallCount: Number.isInteger(safety.mutationCallCount) ? safety.mutationCallCount : UNKNOWN,
            orderCallCount: Number.isInteger(safety.orderCallCount) ? safety.orderCallCount : UNKNOWN,
            productionImpact: valueOrUnknown(safety.productionImpact),
        },
        blockerSummary: Object.freeze(blockerSummary),
        primaryBlockers: Object.freeze(visiblePrimaryBlockers),
        blockers: Array.isArray(model.blockers) ? [...model.blockers] : [],
        sections: Object.freeze(sections),
        technical: Object.freeze({
            schemaVersion: valueOrUnknown(model.schemaVersion),
            readKind: valueOrUnknown(model.readKind),
            observedAtUtc: observedAtUtcText,
            ageSeconds: Number.isFinite(model.ageSeconds) ? String(model.ageSeconds) : UNKNOWN,
            opaqueKey: valueOrUnknown(target.opaqueKey),
            binding: valueOrUnknown(target.binding),
            observationVersion: valueOrUnknown(source.observationVersion),
            evidenceSha256: valueOrUnknown(source.evidenceSha256),
            planSha256: valueOrUnknown(source.planSha256),
            rawFreshness: valueOrUnknown(model.freshness),
            rawBlockers: Object.freeze(Array.isArray(model.blockers) ? [...model.blockers] : []),
            rawDecisionStatus: valueOrUnknown(decision.status),
            rawReason: valueOrUnknown(decision.reason),
            rawSelectionStatus: valueOrUnknown(decision.selectionStatus),
            rawEquity: valueOrUnknown(account.equity),
            rawCurrentLoss: valueOrUnknown(account.currentLoss),
            rawViolationCount: countText(account.violationCount),
            rawPositionCount: countText(account.positionCount),
            rawOpenOrderCount: countText(account.openOrderCount),
            rawConditionalOrders: valueOrUnknown(completeness.conditionalOpenOrders),
            rawFlatClaim: valueOrUnknown(completeness.flatClaim),
        }),
    };
}

export { UNKNOWN as HYRO_UNKNOWN_LABEL };
