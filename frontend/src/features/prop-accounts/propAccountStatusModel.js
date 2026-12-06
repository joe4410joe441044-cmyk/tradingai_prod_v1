/* =================================================
   Provider-neutral PROP account status projection.

   Maps provider-specific observation data (Hyro saved
   snapshot + observation read-model, or an in-memory test
   fixture) into ONE provider-neutral ACCOUNT STATUS shape.

   Hard rules (never broken here):
   - A missing / unknown value is UNAVAILABLE, never zero.
   - A historical observation is never current executable
     capital and never implies order / execution authority.
   - Unknown order completeness is never presented as "no
     orders".
   - Currency, units, timestamps, identity and provenance
     are preserved verbatim from the source contract.
================================================= */

import {
    PROP_CAPABILITY,
    PROP_ACCOUNT_VIEW,
    resolvePropAccountProvider,
} from "./propAccountProviders.js";
import { buildHyroObservationView } from "./hyroObservationViewModel.js";
import { formatSnapshotValue } from "./hyroSavedSnapshot.js";

export const PROP_STATUS_AVAILABILITY = Object.freeze({
    AVAILABLE: "AVAILABLE",
    HISTORICAL: "HISTORICAL",
    UNAVAILABLE: "UNAVAILABLE",
    UNSUPPORTED: "UNSUPPORTED",
});

export const PROP_FINANCIAL_METRICS = Object.freeze([
    { key: "equity", label: "EQUITY", jpLabel: "純資産", icon: "equity", category: "asset" },
    { key: "availableBalance", label: "AVAILABLE BALANCE", jpLabel: "利用可能額", icon: "availableBalance", category: "asset" },
    { key: "walletBalance", label: "BALANCE", jpLabel: "残高", icon: "walletBalance", category: "asset" },
    { key: "unrealizedPnl", label: "UNREALIZED PNL", jpLabel: "含み損益", icon: "unrealizedPnl", category: "pnl" },
    { key: "realizedPnlToday", label: "REALIZED PNL", jpLabel: "確定損益", icon: "realizedPnlToday", category: "pnl" },
    { key: "totalPnlToday", label: "TOTAL PNL", jpLabel: "総損益", icon: "totalPnlToday", category: "pnl" },
    { key: "marginUsed", label: "MARGIN USED", jpLabel: "使用証拠金", icon: "marginUsed", category: "margin" },
    { key: "marginAvailable", label: "MARGIN AVAILABLE", jpLabel: "利用可能証拠金", icon: "marginAvailable", category: "margin" },
    { key: "marginRatio", label: "MARGIN RATIO", jpLabel: "証拠金率", icon: "marginRatio", category: "margin", percent: true },
]);

const text = (value, fallback = null) => (
    typeof value === "string" && value.trim() ? value.trim() : fallback
);

const integerOrNull = (value) => (Number.isInteger(value) ? value : null);

const metric = (value, unit = null, currency = null, availability = PROP_STATUS_AVAILABILITY.UNAVAILABLE) => Object.freeze({
    availability,
    value,
    unit,
    currency,
    // A value is "presentable" only when the source explicitly supplied it.
    presentable: value !== null && value !== undefined && value !== "",
});

const unavailableMetric = (availability = PROP_STATUS_AVAILABILITY.UNAVAILABLE) => metric(null, null, null, availability);

/* A structured status line for every financial cell. Never fabricates a zero. */
const financialCell = (def, raw) => Object.freeze({
    ...def,
    value: raw.value,
    unit: raw.unit,
    currency: raw.currency,
    availability: raw.availability,
    state: raw.availability === PROP_STATUS_AVAILABILITY.AVAILABLE
        || raw.availability === PROP_STATUS_AVAILABILITY.HISTORICAL
        ? null
        : raw.availability,
});

/* =================================================
   Hyro provider projection.

   Authoritative (historical) fields only:
   - equity            -> stageMetrics.equity
   - current loss      -> stageMetrics.currentLoss (challenge)
   - violations        -> stageMetrics.violations
   - positions count   -> stageMetrics.positionsCount
   - open orders count -> stageMetrics.openOrdersCount
   Everything else is UNAVAILABLE.
================================================= */
function projectHyroFinancial(snapshotModel) {
    const stage = snapshotModel?.stageMetrics ?? {};
    const equity = stage.equity && typeof stage.equity === "object" && stage.equity.value
        ? metric(stage.equity.value, null, stage.equity.currency, PROP_STATUS_AVAILABILITY.HISTORICAL)
        : unavailableMetric();

    const rawByKey = {
        equity,
        availableBalance: unavailableMetric(),
        walletBalance: unavailableMetric(),
        unrealizedPnl: unavailableMetric(),
        realizedPnlToday: unavailableMetric(),
        totalPnlToday: unavailableMetric(),
        marginUsed: unavailableMetric(),
        marginAvailable: unavailableMetric(),
        marginRatio: unavailableMetric(),
    };

    return PROP_FINANCIAL_METRICS.map((def) => {
        const raw = rawByKey[def.key] ?? unavailableMetric();
        return financialCell(def, raw);
    });
}

function projectHyroChallenge(snapshotModel, observationView) {
    const accountContext = snapshotModel?.accountContext ?? {};
    const stage = snapshotModel?.stageMetrics ?? {};
    const target = observationView?.target ?? {};

    const currentLoss = stage.currentLoss && typeof stage.currentLoss === "object"
        ? metric(stage.currentLoss.value, null, stage.currentLoss.currency, PROP_STATUS_AVAILABILITY.HISTORICAL)
        : unavailableMetric();

    return Object.freeze({
        provider: text(accountContext.propProgram, "HYROTRADER"),
        accountIdentity: text(accountContext.accountScope, "UNAVAILABLE"),
        challengeIdentity: text(target.opaqueKey, "UNAVAILABLE"),
        challengeStage: text(target.stageType, text(accountContext.stageType, "UNAVAILABLE")),
        challengeStatus: text(accountContext.challengeStatus, text(target.challengeStatus, "UNAVAILABLE")),
        initialChallengeCapital: unavailableMetric(),
        profitTarget: unavailableMetric(),
        profitProgress: unavailableMetric(),
        dailyLossLimit: unavailableMetric(),
        currentDailyLoss: currentLoss,
        remainingDailyLossAllowance: unavailableMetric(),
        maximumDrawdownLimit: unavailableMetric(),
        currentDrawdown: unavailableMetric(),
        remainingDrawdownAllowance: unavailableMetric(),
        ruleViolations: integerOrNull(stage.violations),
        tradingDayRequirements: unavailableMetric(),
    });
}

function projectHyroPosition(snapshotModel) {
    const stage = snapshotModel?.stageMetrics ?? {};
    const completeness = snapshotModel?.completeness ?? {};
    return Object.freeze({
        availability: PROP_STATUS_AVAILABILITY.HISTORICAL,
        positionsCount: integerOrNull(stage.positionsCount),
        openOrdersCount: integerOrNull(stage.openOrdersCount),
        positionsCompleteness: text(completeness.positions, "UNAVAILABLE"),
        openOrdersCompleteness: text(completeness.openOrders, "UNAVAILABLE"),
        conditionalOrdersCompleteness: text(completeness.conditionalOpenOrders, "UNAVAILABLE"),
        flatClaim: text(completeness.flatClaim, "UNAVAILABLE"),
        lastPositionEvent: unavailableMetric(PROP_STATUS_AVAILABILITY.UNAVAILABLE),
    });
}

/* =================================================
   Test-only fixture projection.
================================================= */
const FIXTURE_FINANCIAL = Object.freeze({
    equity: metric("25,000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    availableBalance: metric("25,000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    walletBalance: metric("25,000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    unrealizedPnl: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    realizedPnlToday: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    totalPnlToday: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    marginUsed: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    marginAvailable: metric("25,000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
    marginRatio: metric("0.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL),
});

function projectFixtureFinancial() {
    return PROP_FINANCIAL_METRICS.map((def) => financialCell(def, FIXTURE_FINANCIAL[def.key] ?? unavailableMetric()));
}

function projectFixtureChallenge() {
    return Object.freeze({
        provider: "DEMO_PROP_FIXTURE",
        accountIdentity: "FIXTURE_CHALLENGE_ONLY",
        challengeIdentity: "fixture-challenge-0001",
        challengeStage: "evaluation",
        challengeStatus: "active",
        initialChallengeCapital: metric("25,000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
        profitTarget: metric("8.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL),
        profitProgress: metric("0.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL),
        dailyLossLimit: metric("5.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL),
        currentDailyLoss: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
        remainingDailyLossAllowance: metric("1,250.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
        maximumDrawdownLimit: metric("10.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL),
        currentDrawdown: metric("0.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL),
        remainingDrawdownAllowance: metric("2,500.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL),
        ruleViolations: 0,
        tradingDayRequirements: metric("0 / 3", null, null, PROP_STATUS_AVAILABILITY.HISTORICAL),
    });
}

function projectFixturePosition() {
    return Object.freeze({
        availability: PROP_STATUS_AVAILABILITY.HISTORICAL,
        positionsCount: 0,
        openOrdersCount: 0,
        positionsCompleteness: "COMPLETE",
        openOrdersCompleteness: "COMPLETE",
        conditionalOrdersCompleteness: "COMPLETE",
        flatClaim: "FLAT_CONFIRMED",
        lastPositionEvent: unavailableMetric(PROP_STATUS_AVAILABILITY.UNAVAILABLE),
    });
}

/* =================================================
   Public entry point.

   ALWAYS returns the complete provider-neutral ACCOUNT STATUS
   shape (financial grid, challenge, position, freshness,
   provenance, authority, completeness).  Availability is a
   status indicator, never a gate that removes page structure:
   a missing observation yields a full UNAVAILABLE projection.
================================================= */
export function buildPropAccountStatus({
    providerId,
    savedSnapshotModel = null,
    observationReadModel = null,
} = {}) {
    const provider = resolvePropAccountProvider(providerId);

    if (!provider) {
        return Object.freeze({
            availability: PROP_STATUS_AVAILABILITY.UNAVAILABLE,
            reason: "PROP_PROVIDER_UNKNOWN",
            accountView: PROP_ACCOUNT_VIEW,
            provider: Object.freeze({
                id: "UNKNOWN",
                label: "UNKNOWN PROVIDER",
                jpLabel: "不明なプロバイダー",
                kind: "UNKNOWN",
                dataSource: "UNAVAILABLE",
                notLiveObservation: true,
                executionAuthority: "NONE",
                orderAuthority: false,
                fixture: false,
            }),
            financial: Object.freeze(projectHyroFinancial(null)),
            challenge: Object.freeze(projectHyroChallenge(null, null)),
            position: Object.freeze(projectHyroPosition(null)),
            freshness: Object.freeze({
                status: "UNAVAILABLE",
                stale: false,
                ageSeconds: null,
                notLiveObservation: true,
            }),
            provenance: Object.freeze({
                observedAtUtc: "UNAVAILABLE",
                snapshotSha256: "UNAVAILABLE",
                source: "UNAVAILABLE",
                observationVersion: "UNAVAILABLE",
            }),
            authority: Object.freeze({
                orderAuthority: false,
                executionAuthority: "NONE",
                mutationCallCount: 0,
                orderCallCount: 0,
                productionImpact: "NONE",
                propRuleAuthority: "UNAVAILABLE",
                runtimeAuthority: "READ_ONLY",
            }),
            completeness: Object.freeze({
                account: false,
                universe: "UNAVAILABLE",
                universeStatus: "UNAVAILABLE",
                accountInstrumentAuthority: "UNAVAILABLE",
                marketDataAuthority: "UNAVAILABLE",
            }),
        });
    }

    const isFixture = provider.kind === "TEST_ONLY";
    const observationView = observationReadModel
        ? buildHyroObservationView(observationReadModel)
        : null;

    const financial = isFixture
        ? projectFixtureFinancial()
        : projectHyroFinancial(savedSnapshotModel);

    const challenge = isFixture
        ? projectFixtureChallenge()
        : projectHyroChallenge(savedSnapshotModel, observationView);

    const position = isFixture
        ? projectFixturePosition()
        : projectHyroPosition(savedSnapshotModel);

    const snapshotFreshness = savedSnapshotModel?.freshness ?? {};
    const safety = savedSnapshotModel?.safety ?? {};

    const hasData = isFixture || Boolean(savedSnapshotModel);
    const availability = hasData
        ? PROP_STATUS_AVAILABILITY.AVAILABLE
        : PROP_STATUS_AVAILABILITY.UNAVAILABLE;

    return Object.freeze({
        availability,
        reason: hasData ? null : "PROP_OBSERVATION_UNAVAILABLE",
        accountView: PROP_ACCOUNT_VIEW,
        provider: Object.freeze({
            id: provider.id,
            label: provider.label,
            jpLabel: provider.jpLabel,
            kind: provider.kind,
            dataSource: provider.dataSource,
            notLiveObservation: provider.notLiveObservation === true,
            executionAuthority: "NONE",
            orderAuthority: false,
            fixture: Boolean(provider.fixture),
        }),
        financial: Object.freeze(financial),
        challenge: Object.freeze(challenge),
        position: Object.freeze(position),
        freshness: Object.freeze({
            status: text(snapshotFreshness.status, "UNAVAILABLE"),
            stale: snapshotFreshness.stale === true,
            ageSeconds: integerOrNull(snapshotFreshness.ageSeconds),
            notLiveObservation: true,
        }),
        provenance: Object.freeze({
            observedAtUtc: text(savedSnapshotModel?.observedAtUtc, "UNAVAILABLE"),
            snapshotSha256: text(savedSnapshotModel?.snapshotSha256, "UNAVAILABLE"),
            source: isFixture ? "IN_MEMORY_FIXTURE" : "SAVED_SNAPSHOT",
            observationVersion: text(observationReadModel?.source?.observationVersion, "UNAVAILABLE"),
        }),
        authority: Object.freeze({
            orderAuthority: false,
            executionAuthority: "NONE",
            mutationCallCount: 0,
            orderCallCount: 0,
            productionImpact: text(safety.productionImpact, "NONE"),
            propRuleAuthority: text(savedSnapshotModel?.completeness?.propRuleAuthority, "UNAVAILABLE"),
            runtimeAuthority: "READ_ONLY",
        }),
        completeness: Object.freeze({
            account: savedSnapshotModel?.completeness?.account === true,
            universe: text(savedSnapshotModel?.completeness?.universe, "UNAVAILABLE"),
            universeStatus: text(savedSnapshotModel?.completeness?.universeStatus, "UNAVAILABLE"),
            accountInstrumentAuthority: text(savedSnapshotModel?.completeness?.accountInstrumentAuthority, "UNAVAILABLE"),
            marketDataAuthority: text(savedSnapshotModel?.completeness?.marketDataAuthority, "UNAVAILABLE"),
        }),
    });
}

export function formatPropMetric(value, { historicalSuffix = false } = {}) {
    if (!value || value.presentable === false) return "—";
    const unit = value.unit && value.unit !== "UNKNOWN" ? value.unit : null;
    const currency = value.currency && value.currency !== "UNKNOWN" ? value.currency : null;
    const suffix = unit ?? currency ?? null;
    if (historicalSuffix && value.availability === PROP_STATUS_AVAILABILITY.HISTORICAL) {
        return suffix ? `${value.value} ${suffix} (履歴)` : `${value.value} (履歴)`;
    }
    return suffix ? `${value.value} ${suffix}` : String(value.value);
}

export function formatPropChallengeMetric(entry) {
    if (!entry || entry.presentable === false) return "—";
    return formatPropMetric(entry, { historicalSuffix: true });
}

export { formatSnapshotValue };
