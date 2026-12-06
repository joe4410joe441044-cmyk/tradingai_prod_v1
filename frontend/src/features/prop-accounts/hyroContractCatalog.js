/* =================================================
   WORK_DD reused asset (read-only, provenance preserved).

   Source: WORK_DD worktree `dd-mm-ui-restructuring`
   Branch: feature/dd-mm-ui-restructuring
   Commit: e241e6f367cc7b92793b418977dac61f340fdfcc
   Original path: frontend/src/features/money-management/view/hyroContractCatalog.js

   This is the OFFICIAL CONTRACT RULE authority (public HyroTrader
   program catalog). It is copied verbatim into FF02 so the ACCOUNT
   STATUS PROP view can consume the SAME contract programs, versions,
   sizes and phases used by the WORK_DD Money Management page. It is a
   pure, side-effect-free data module: no runtime, no mutation, no
   credentials. Do not edit rule values here independently of WORK_DD.
================================================= */

export const HYRO_CHECKED_AT = "2026-12-06T09:05:45Z";

const site = "https://www.hyrotrader.com";
const source = (path, type, label) => ({ url: site + path, type, label, checkedAt: HYRO_CHECKED_AT });
export const HYRO_SOURCES = {
    terms: source("/terms-and-conditions/", "TERMS", "HyroTrader GTC 1.17"),
    rules: source("/trading-rules/", "PROGRAM_RULES", "HyroTrader Trading Rules"),
    purchase: source("/start-trading/", "PURCHASE_PAGE", "HyroTrader Start Trading"),
    daily: source("/faq/rules/how-is-the-5-daily-drawdown-calculated/", "FAQ", "Daily drawdown FAQ"),
    days: source("/faq/evaluation-process/minimum-trading-days/", "FAQ", "Minimum trading days FAQ"),
    funded: source("/faq/rules/are-there-any-other-rules-for-a-funded-account/", "FAQ", "Funded account rules FAQ"),
    trade: source("/faq/rules/what-is-the-max-loss-per-trade-on-hyro-instant/", "FAQ", "Hyro Instant trade loss FAQ"),
    core: source("/faq/getting-started/what-is-hyro-core/", "FAQ", "Hyro Core FAQ"),
    instant: source("/faq/getting-started/what-is-hyro-instant/", "FAQ", "Hyro Instant FAQ"),
    distribution: source("/faq/rules/what-are-the-risk-management-conditions-at-hyrotrader/", "FAQ", "Risk management FAQ"),
    prices: source("/blog/funded-trader-programs/", "OFFICIAL_PUBLICATION", "Official November 2026 list prices"),
    legacy: source("/blog/hyrotrader-relaunch/", "OFFICIAL_PUBLICATION", "October relaunch with November addendum"),
    legacyPrices: source("/blog/how-much-does-a-funded-account-cost/", "OFFICIAL_PUBLICATION", "Historical October 2026 offer"),
    outdatedCheckout: {
        ...source("/checkout/", "PURCHASE_PAGE", "Checkout page with old program conditions"),
        status: "OUTDATED",
        notes: "Lists Zero-Step as sold and One-Step at 6% maximum loss and five minimum trading days.",
    },
    checkout: { url: "https://my.hyrotrader.com/checkout", type: "CHECKOUT", label: "HyroTrader checkout", checkedAt: HYRO_CHECKED_AT },
};

const { terms, rules, purchase, daily, days, funded, trade, core, instant, distribution, prices, legacy, legacyPrices, outdatedCheckout } = HYRO_SOURCES;

const rule = (value, unit, evidence, notes = "", calculationMethod = null, status = value === null ? "NOT_APPLICABLE" : "VERIFIED") => ({
    value, unit, evidence, notes, calculationMethod, status, verifiedAt: status === "VERIFIED" || status === "NOT_APPLICABLE" ? HYRO_CHECKED_AT : null,
});

const unknown = (unit, notes = "該当する公開条件は未確認です。") => rule(null, unit, [], notes, null, "UNKNOWN");
export const CURRENT_PROP_CONTRACT_VERSION = "public-current";
const current = CURRENT_PROP_CONTRACT_VERSION;
const evaluation = (profit, minimum) => ({ profit, minimum });
const balances = (pairs, evidence = prices, historical = false) => pairs.map(([amount, listPrice]) => ({
    amount,
    // "$" is the published nominal account size. Settlement currency belongs to the actual contract.
    denomination: "USD_NOMINAL",
    price: {
        currency: "USD",
        listPrice: historical ? null : listPrice,
        historicalListPrice: historical ? listPrice : null,
        promotionalPrice: null,
        checkoutPrice: null,
        actualPurchasePrice: null,
        status: historical ? "OUTDATED" : "PUBLISHED_LIST_PRICE",
        evidence,
        checkedAt: HYRO_CHECKED_AT,
    },
}));

const regularSizes = [[5000, 69], [10000, 129], [25000, 299], [50000, 499], [100000, 749], [200000, 1299]];
const phaseDefinitions = {
    challenge: "Phase 1 · Challenge",
    verification: "Phase 2 · Verification",
    funded: "Funded",
};
const payment = {
    fee: "Challenge Fee。開始前の取消・未開始での失効は返金対象。開始後は原則返金なし（規約 §8）。",
    deposit: "Refundable Challenge Deposit。開始前の取消や初回支払い達成など、規約 §8 の返還条件が適用されます。",
    instant: "Instant Fee。口座未発行で本人確認が否認された場合など、規約 §8.3(e) の条件で返金されます。",
};

function makePhase(id, versionId, settings, evaluationRules) {
    const isEvaluation = id !== "funded";
    const legacyRule = versionId !== current;
    const sourceForProgram = settings.source;
    const drawdownEvidence = [sourceForProgram, daily];
    const restrict = isEvaluation
        ? settings.legacyZero
            ? "利益目標に算入できる利益は1取引あたり目標の50%まで。"
            : "利益目標に算入できる利益は1日あたり目標の40%まで。超過分は目標への算入対象外です。"
        : "同時保有の合計証拠金は初期残高の25%まで、合計想定元本は2倍まで。各上限の初回超過は警告、再超過で失格。";
    const phaseRules = {
        dailyLoss: {
            ...rule(settings.daily, "%", drawdownEvidence, "日初Equityを起点に日中固定。含み損益・手数料込み。Equityが下限を下回ると違反。",
                "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT"),
            referenceBasis: "INITIAL_BALANCE",
            thresholdBasis: "START_OF_DAY_EQUITY",
            measurementBasis: "EQUITY",
            floatingPnlIncluded: true,
            feesIncluded: true,
            resetTime: "00:00",
            resetTimezone: "UTC",
            breachCondition: "EQUITY_BELOW_FLOOR",
        },
        maximumLoss: {
            ...rule(settings.maximum, "%", [sourceForProgram, legacy], "初期残高を基準にした固定上限。利益に追従しません。",
                "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT"),
            referenceBasis: "INITIAL_BALANCE",
            thresholdBasis: "INITIAL_BALANCE",
            measurementBasis: null,
            floatingPnlIncluded: null,
            feesIncluded: null,
            resetTime: null,
            resetTimezone: null,
            breachCondition: null,
        },
        profitTarget: rule(evaluationRules?.profit ?? null, "%", [sourceForProgram]),
        minimumDays: evaluationRules?.minimum === "CONFLICT"
            ? rule(null, "days", [days, outdatedCheckout], "FAQの購入日条件が重なり、4日と5日の両方が記載されています。", null, "CONFLICT")
            : rule(evaluationRules?.minimum ?? null, "days", [sourceForProgram, days],
                isEvaluation ? "UTC日で集計。初期残高5%以上の決済取引で、手数料前の値動きが取引額の±1%以上。" : ""),
        maximumLossPerTrade: settings.instant
            ? rule(2, "%", [terms, trade], "完全決済までの手数料込み損失。初回の超過は警告、2回目に失格。", "CLOSED_POSITION_NET_LOSS_VS_INITIAL_BALANCE")
            : settings.legacyZero ? unknown("%") : rule(null, "%", [trade], "当該プログラムには個別取引の最大損失ルールがありません。"),
        firstPayoutDays: settings.instant
            ? rule(3, "days", [terms, instant], "初回の支払い申請までの条件。申請時に利益が必要。")
            : rule(null, "days", [terms], "Hyro Instant固有の日数条件です。"),
        restrictions: legacyRule && !isEvaluation
            ? unknown("text", "既存のFunded Trader Agreementを確認してください。")
            : rule(restrict, "text", isEvaluation ? [terms, distribution] : [funded]),
    };
    return {
        id,
        label: phaseDefinitions[id],
        rules: Object.fromEntries(Object.entries(phaseRules).map(([key, record]) => [key, { ...record, contractVersion: versionId }])),
    };
}

function version(id, label, settings, evaluations, scope) {
    const phases = Object.entries(evaluations).map(([phase, spec]) => makePhase(phase, id, settings, spec));
    phases.push(makePhase("funded", id, settings));
    return { id, label, scope, phases, ...(id === current ? { termsVersion: "1.17", termsEffectiveDate: "2026-11-04" } : {}) };
}

const currentVersion = (settings, evaluations) => version(current, "Current public rules", settings, evaluations,
    "公開ルールの参照。GTC 1.17の発効日は2026-11-04ですが、各ルールの切替日や口座への適用日は個別の契約で確認してください。");

const two = { daily: 5, maximum: 10, source: purchase };
const one = { daily: 4, maximum: 8, source: rules };

function program(id, label, status, sizes, versions, paymentTerms) {
    return {
        id, label, status, sizes, versions, paymentTerms, legalSource: terms,
        evaluationPhaseCount: versions[0].phases.filter((phase) => phase.id !== "funded").length,
    };
}

export const PROP_CONTRACT_PROVIDERS = [{
    id: "hyrotrader",
    label: "HyroTrader",
    programs: [
        program("core", "Hyro Core", "CURRENT",
            balances([[2500, 9], [5000, 19], [10000, 39], [25000, 99], [50000, 189], [100000, 349]]),
            [currentVersion({ daily: 3, maximum: 5, source: core }, { challenge: evaluation(10, 4) })], payment.fee),
        program("one-step", "One-Step", "CURRENT", balances(regularSizes), [
            currentVersion(one, { challenge: evaluation(10, 3) }),
            version("one-nov04", "Purchased 2026-11-04 · Legacy reference", { ...one, maximum: 6, source: legacy },
                { challenge: evaluation(10, 4) }, "公式FAQの文面では11月4日購入に6%・4日の条件が該当します。実契約の適用日は要確認。"),
            version("one-october", "October 2026 · Legacy reference", { ...one, maximum: 6, source: legacy },
                { challenge: evaluation(10, "CONFLICT") }, "10月公開の旧条件。11月4日より前の購入向けFAQには最低日数の矛盾があります。"),
        ], payment.deposit),
        program("two-step", "Two-Step", "CURRENT", balances([[5000, 59], [10000, 119], [25000, 249], [50000, 379], [100000, 579], [200000, 969]]), [
            currentVersion(two, { challenge: evaluation(10, 4), verification: evaluation(5, 4) }),
            version("two-october", "October 2026 · Legacy reference", { ...two, source: legacy },
                { challenge: evaluation(10, 5), verification: evaluation(5, 5) }, "10月公開の旧条件。公式FAQは11月4日より前の購入に各フェーズ5日を案内しています。"),
        ], payment.deposit),
        program("instant", "Hyro Instant", "CURRENT",
            balances([[5000, 169], [10000, 319], [25000, 699], [50000, 1399], [100000, 2799]]),
            [currentVersion({ daily: 3, maximum: 5, source: instant, instant: true }, {})], payment.instant),
        program("zero-step", "Zero-Step", "DISCONTINUED",
            balances([[5000, 89], [10000, 169], [25000, 379], [50000, 629], [100000, 949]], legacyPrices, true),
            [version("zero-october", "October 2026 · Legacy reference", { daily: 3, maximum: 5, source: legacy, legacyZero: true },
                { challenge: evaluation(10, 1) }, "2026-11-04に新規販売終了。購入時の条件が適用されます（GTC §6.1C・§6.3）。")], payment.fee),
    ],
}];
