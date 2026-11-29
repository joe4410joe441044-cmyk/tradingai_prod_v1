const UNKNOWN = "未確認";

const valueOrUnknown = (value) => (
    value === null || value === undefined || value === "" ? UNKNOWN : String(value)
);

export function formatObservedAt(iso) {
    const parsed = Date.parse(iso);
    if (!Number.isFinite(parsed)) return UNKNOWN;
    return `${new Date(parsed).toISOString().replace("T", " ").replace(".000Z", "Z")}`;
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

function instrumentView(instrument) {
    return {
        symbol: valueOrUnknown(instrument?.symbol),
        contractType: valueOrUnknown(instrument?.contractType),
        venue: valueOrUnknown(instrument?.venue),
        qtyStep: valueOrUnknown(instrument?.qtyStep),
        minQty: valueOrUnknown(instrument?.minQty),
        maxQty: valueOrUnknown(instrument?.maxQty),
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

    return {
        badge: "閲覧専用 / 取得済みスナップショット",
        disclaimer: "過去に取得した公式読み取りです。現在の残高・FLAT・注文適格性として扱いません。",
        sourceLine: `出典: ${valueOrUnknown(source.observationVersion)} / evidence ${String(source.evidenceSha256 || "").slice(0, 12)}…`,
        observedAtText: formatObservedAt(model.observedAt),
        ageText: formatAge(model.ageSeconds),
        freshness: model.freshness,
        freshnessText: model.freshness === "STALE" ? "STALE（古い観測）" : "FRESH（新しい観測）",
        notLiveObservation: model.notLiveObservation === true,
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
            equityText: valueOrUnknown(account.equity),
            lossText: valueOrUnknown(account.currentLoss),
            violationText: Number.isInteger(account.violationCount) ? String(account.violationCount) : UNKNOWN,
            positionCountText: Number.isInteger(account.positionCount) ? String(account.positionCount) : UNKNOWN,
            openOrderCountText: Number.isInteger(account.openOrderCount) ? String(account.openOrderCount) : UNKNOWN,
            positionsState: COMPLETENESS_LABELS[completeness.positions] || UNKNOWN,
            openOrdersState: COMPLETENESS_LABELS[completeness.openOrders] || UNKNOWN,
            conditionalOrdersState: COMPLETENESS_LABELS[completeness.conditionalOpenOrders] || UNKNOWN,
            conditionalOrdersUnconfirmed: completeness.conditionalOpenOrders !== "COMPLETE",
            flatClaim: COMPLETENESS_LABELS[completeness.flatClaim] || UNKNOWN,
        },
        universe: {
            providerScope: universeScopeLabel(universe.providerScope),
            registeredScope: universeScopeLabel(universe.registeredScope),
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
            liveFeedText: marketData.officialReadOnlyMarketFeedConfirmed === true ? "接続済み" : "未接続",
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
            autopilotText: readiness.autopilotReady === true ? "準備完了" : "自動運転 未準備",
            liveConnectedText: readiness.liveMarketFeedConnected === true ? "接続済み" : "live市場データ 未接続",
            microEdgeMM: valueOrUnknown(readiness.microEdgeMM),
            liveEligibility: valueOrUnknown(readiness.liveEligibility),
            reason: valueOrUnknown(readiness.reason),
        },
        decisionOnly: {
            status: valueOrUnknown(decision.status),
            reason: valueOrUnknown(decision.reason),
            orderSent: decision.orderSent === true,
            signal: decision.signal === null || decision.signal === undefined ? "none" : String(decision.signal),
            sizing: decision.sizing === null || decision.sizing === undefined ? "none" : String(decision.sizing),
        },
        safety: {
            mutationCallCount: Number.isInteger(safety.mutationCallCount) ? safety.mutationCallCount : UNKNOWN,
            orderCallCount: Number.isInteger(safety.orderCallCount) ? safety.orderCallCount : UNKNOWN,
            productionImpact: valueOrUnknown(safety.productionImpact),
        },
        blockers: Array.isArray(model.blockers) ? [...model.blockers] : [],
    };
}

// Re-exported for callers that need the raw unknown sentinel without importing
// multiple modules.
export { UNKNOWN as HYRO_UNKNOWN_LABEL };
