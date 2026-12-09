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
import {
    buildChallengeSelectionView,
    PROP_ACCOUNT_TYPE,
    PROP_ACCOUNT_TYPE_LABELS,
} from "./propChallengeSelectionModel.js";
import { buildPropProtectionStatusView } from "./propProtectionStatusModel.js";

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

const metric = (
    value,
    unit = null,
    currency = null,
    availability = PROP_STATUS_AVAILABILITY.UNAVAILABLE,
    currencyAuthority = null,
) => Object.freeze({
    availability,
    value,
    unit,
    currency,
    // D3: currency provenance. A currency is appended to a value only when a
    // provider contract explicitly establishes it (currencyAuthority present
    // and not UNKNOWN). Never infer currency from venue or symbol.
    currencyAuthority,
    // A value is "presentable" only when the source explicitly supplied it.
    presentable: value !== null && value !== undefined && value !== "",
});

const unavailableMetric = (availability = PROP_STATUS_AVAILABILITY.UNAVAILABLE) => metric(null, null, null, availability);

/* A reference-only contract rule (authority A: the WORK_DD public catalog).
   It is never an account runtime value, never a purchased-contract term, and
   never derived from account-specific observations. */
const contractRuleMetric = (record) => {
    const hasValue = record && record.value != null;
    return Object.freeze({
        availability: hasValue ? PROP_STATUS_AVAILABILITY.AVAILABLE : PROP_STATUS_AVAILABILITY.UNAVAILABLE,
        value: hasValue ? String(record.value) : null,
        unit: record?.unit ?? null,
        currency: null,
        currencyAuthority: null,
        presentable: hasValue,
        ruleStatus: record?.status ?? "UNKNOWN",
        source: "WORK_DD_PUBLIC_CATALOG",
        referenceAmount: record?.referenceAmount ?? null,
        isReferenceOnly: true,
    });
};

/* Selected-contract reference rules (authority A). Independent of any account
   connection: the selected contract's public rules are always displayable even
   when no verified account is bound. FREE TRIAL has no purchased-contract
   catalog, so it yields an explicitly unavailable reference block. */
function projectContractReference(selectionView) {
    const rules = selectionView?.contractRules ?? null;
    const version = selectionView?.selectedVersion ?? null;
    if (!rules || !version) {
        return Object.freeze({
            available: false,
            contractStatus: "UNAVAILABLE",
            source: "UNAVAILABLE",
            versionLabel: "UNAVAILABLE",
            profitTarget: contractRuleMetric(null),
            dailyLossLimit: contractRuleMetric(null),
            maximumLossLimit: contractRuleMetric(null),
            minimumTradingDays: contractRuleMetric(null),
        });
    }
    return Object.freeze({
        available: true,
        contractStatus: selectionView?.contractStatus ?? "UNVERIFIED",
        source: "WORK_DD_PUBLIC_CATALOG",
        versionLabel: version?.label ?? "UNAVAILABLE",
        profitTarget: contractRuleMetric(rules.profitTarget),
        dailyLossLimit: contractRuleMetric(rules.dailyLoss),
        maximumLossLimit: contractRuleMetric(rules.maximumLoss),
        minimumTradingDays: contractRuleMetric(rules.minimumDays),
    });
}

/* A structured status line for every financial cell. Never fabricates a zero. */
const financialCell = (def, raw) => Object.freeze({
    ...def,
    value: raw.value,
    unit: raw.unit,
    currency: raw.currency,
    currencyAuthority: raw.currencyAuthority ?? null,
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
function projectHyroFinancial(snapshotModel, observationAccepted = true) {
    const stage = snapshotModel?.stageMetrics ?? {};
    // Account-specific equity is shown only when the observation identity is
    // accepted for the selected account. A mismatched / unbound account shows
    // UNAVAILABLE, never another account's equity.
    const equity = observationAccepted && stage.equity && typeof stage.equity === "object" && stage.equity.value
        ? metric(
            stage.equity.value,
            null,
            stage.equity.currency,
            PROP_STATUS_AVAILABILITY.HISTORICAL,
            text(stage.equity.currencyAuthority, null),
        )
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

function projectHyroChallenge(snapshotModel, observationView, { observationAccepted = true, selectionView = null } = {}) {
    const accountContext = snapshotModel?.accountContext ?? {};
    const stage = snapshotModel?.stageMetrics ?? {};
    const target = observationView?.target ?? {};
    const contractRules = selectionView?.contractRules ?? null;

    // D4: the provider contract reports a generic "current loss" (challenge
    // equity deviation), NOT a "daily loss". It is mapped to the
    // provider-reported CURRENT LOSS metric; CURRENT DAILY LOSS stays
    // unavailable because no verified daily-loss semantics exist.
    // Account-specific values (loss, violations, stage/status, identity) are
    // shown only when the observation identity is accepted for the selected
    // account. Otherwise they fail closed to UNAVAILABLE.
    const currentLoss = observationAccepted
        && stage.currentLoss && typeof stage.currentLoss === "object" && stage.currentLoss.value
        ? metric(
            stage.currentLoss.value,
            null,
            stage.currentLoss.currency,
            PROP_STATUS_AVAILABILITY.HISTORICAL,
            text(stage.currentLoss.currencyAuthority, null),
        )
        : unavailableMetric();

    return Object.freeze({
        provider: text(accountContext.propProgram, "HYROTRADER"),
        // D5: the saved snapshot carries observation SCOPE, not an immutable
        // sanitized account reference. Account identity is UNAVAILABLE unless
        // a future verified contract supplies a sanitized account reference.
        accountIdentity: "UNAVAILABLE",
        observationScope: text(accountContext.accountScope, "UNAVAILABLE"),
        challengeIdentity: observationAccepted ? text(target.opaqueKey, "UNAVAILABLE") : "UNAVAILABLE",
        challengeStage: observationAccepted
            ? text(target.stageType, text(accountContext.stageType, "UNAVAILABLE"))
            : "UNAVAILABLE",
        challengeStatus: observationAccepted
            ? text(accountContext.challengeStatus, text(target.challengeStatus, "UNAVAILABLE"))
            : "UNAVAILABLE",
        // D6: these are status values captured at observation time, never a
        // claim about the trial's current live status.
        statusIsHistorical: true,
        statusObservedAt: observationAccepted
            ? text(snapshotModel?.observedAtUtc, "UNAVAILABLE")
            : "UNAVAILABLE",
        initialChallengeCapital: unavailableMetric(),
        // Reference-only contract rules (authority A) — independent of account
        // connection, sourced from the WORK_DD public catalog.
        profitTarget: contractRuleMetric(contractRules?.profitTarget),
        profitProgress: unavailableMetric(),
        dailyLossLimit: contractRuleMetric(contractRules?.dailyLoss),
        currentDailyLoss: unavailableMetric(),
        remainingDailyLossAllowance: unavailableMetric(),
        maximumDrawdownLimit: contractRuleMetric(contractRules?.maximumLoss),
        currentDrawdown: unavailableMetric(),
        remainingDrawdownAllowance: unavailableMetric(),
        currentLoss,
        ruleViolations: observationAccepted ? integerOrNull(stage.violations) : null,
        tradingDayRequirements: contractRuleMetric(contractRules?.minimumDays),
    });
}

function projectHyroPosition(snapshotModel, observationAccepted = true) {
    const stage = snapshotModel?.stageMetrics ?? {};
    const completeness = snapshotModel?.completeness ?? {};
    return Object.freeze({
        availability: observationAccepted
            ? PROP_STATUS_AVAILABILITY.HISTORICAL
            : PROP_STATUS_AVAILABILITY.UNAVAILABLE,
        positionsCount: observationAccepted ? integerOrNull(stage.positionsCount) : null,
        openOrdersCount: observationAccepted ? integerOrNull(stage.openOrdersCount) : null,
        positionsCompleteness: observationAccepted ? text(completeness.positions, "UNAVAILABLE") : "UNAVAILABLE",
        openOrdersCompleteness: observationAccepted ? text(completeness.openOrders, "UNAVAILABLE") : "UNAVAILABLE",
        conditionalOrdersCompleteness: observationAccepted ? text(completeness.conditionalOpenOrders, "UNAVAILABLE") : "UNAVAILABLE",
        flatClaim: observationAccepted ? text(completeness.flatClaim, "UNAVAILABLE") : "UNAVAILABLE",
        lastPositionEvent: unavailableMetric(PROP_STATUS_AVAILABILITY.UNAVAILABLE),
    });
}

/* =================================================
   Test-only fixture projection.
================================================= */
const FIXTURE_FINANCIAL = Object.freeze({
    equity: metric("25000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    availableBalance: metric("25000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    walletBalance: metric("25000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    unrealizedPnl: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    realizedPnlToday: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    totalPnlToday: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    marginUsed: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    marginAvailable: metric("25000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
    marginRatio: metric("0.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
});

function projectFixtureFinancial() {
    return PROP_FINANCIAL_METRICS.map((def) => financialCell(def, FIXTURE_FINANCIAL[def.key] ?? unavailableMetric()));
}

function projectFixtureChallenge() {
    return Object.freeze({
        provider: "DEMO_PROP_FIXTURE",
        accountIdentity: "FIXTURE_CHALLENGE_ONLY",
        observationScope: "FIXTURE_SCOPE_ONLY",
        challengeIdentity: "fixture-challenge-0001",
        challengeStage: "evaluation",
        challengeStatus: "active",
        statusIsHistorical: true,
        statusObservedAt: "UNAVAILABLE",
        initialChallengeCapital: metric("25000.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        profitTarget: metric("8.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        profitProgress: metric("0.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        dailyLossLimit: metric("5.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        currentDailyLoss: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        remainingDailyLossAllowance: metric("1250.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        maximumDrawdownLimit: metric("10.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        currentDrawdown: metric("0.00", "%", null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        remainingDrawdownAllowance: metric("2500.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        currentLoss: metric("0.00", null, "USDT", PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
        ruleViolations: 0,
        tradingDayRequirements: metric("0 / 3", null, null, PROP_STATUS_AVAILABILITY.HISTORICAL, "FIXTURE"),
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
   Account identity presentation (authority-separated).

   PROVIDER / ACCOUNT TYPE / CHALLENGE / CONTRACT VERSION /
   ACCOUNT SIZE / PHASE come from the selection view (catalog +
   account type). ACCOUNT ID is UNAVAILABLE unless an actual
   registered account is present (never invented). CONNECTION
   STATUS reflects the observation/saved-snapshot read model,
   never a live connection claim.
================================================= */
function projectAccountIdentity(selectionView, savedSnapshotModel) {
    const accountContext = savedSnapshotModel?.accountContext ?? {};
    const binding = selectionView?.identityBinding ?? {};
    const selectedAccount = selectionView?.selectedAccount ?? null;
    const accountId = binding.selectedAccountId ?? (selectedAccount?.accountId ?? "UNAVAILABLE");
    const connectionStatus = selectionView?.accountAssociation?.status === "VERIFIED"
        ? "CONNECTED_READ_ONLY"
        : "NOT_CONNECTED";
    return Object.freeze({
        provider: text(selectionView?.provider?.id, text(accountContext.propProgram, "HYROTRADER")),
        providerLabel: text(selectionView?.provider?.label, "HyroTrader"),
        accountType: selectionView?.accountType ?? PROP_ACCOUNT_TYPE.FREE_TRIAL,
        accountTypeLabel: selectionView?.accountTypeLabel
            ?? PROP_ACCOUNT_TYPE_LABELS[PROP_ACCOUNT_TYPE.FREE_TRIAL],
        challenge: text(selectionView?.selectedProgram?.label, "UNAVAILABLE"),
        contractVersion: text(selectionView?.selectedVersion?.label, "UNAVAILABLE"),
        accountSize: selectionView?.selectedSize?.amount ?? "UNAVAILABLE",
        phase: text(selectionView?.selectedPhase?.label, "UNAVAILABLE"),
        accountId,
        // Selected vs verified are kept distinct, never collapsed.
        selectedAccountId: binding.selectedAccountId ?? null,
        verifiedAccountId: binding.verifiedAccountId ?? null,
        identityMatches: binding.identityMatches ?? null,
        connectionStatus,
        verified: Boolean(selectedAccount?.verified),
        historical: Boolean(selectedAccount?.historical),
        // The runtime execution account is never derived from display selection.
        runtimeExecutionAccount: "UNCHANGED_BY_DISPLAY_SELECTION",
    });
}

/* =================================================
   Protection status projection (read-only consumer).
   Separates OFFICIAL CONTRACT RULE / USER CONFIGURED /
   RUNTIME EFFECTIVE / ACCOUNT RUNTIME STATE.
================================================= */
function projectProtectionStatus(protectionReadModel, observationAccepted = true) {
    // The protection read model is account-specific. When the observation
    // identity is not accepted for the selected account, the protection state
    // fails closed to NOT_APPLIED / UNKNOWN (never another account's state).
    if (!observationAccepted) return buildPropProtectionStatusView(null);
    return buildPropProtectionStatusView(protectionReadModel);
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
    challengeSelection = null,
    registeredAccounts = [],
    protectionReadModel = null,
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
                protectionStatusReadPath: null,
            }),
            financial: Object.freeze(projectHyroFinancial(null)),
            challenge: Object.freeze(projectHyroChallenge(null, null)),
            position: Object.freeze(projectHyroPosition(null)),
            selection: buildChallengeSelectionView(null, { accounts: [], verifiedIdentity: null }),
            accountIdentity: Object.freeze(projectAccountIdentity(null, null)),
            protectionStatus: Object.freeze(projectProtectionStatus(null)),
            contractReference: Object.freeze(projectContractReference(null)),
            dataGating: Object.freeze({
                observationAccepted: false,
                accountSpecificDataShown: false,
                status: "OBSERVATION_REJECTED_FAIL_CLOSED",
            }),
            freshness: Object.freeze({
                className: "HISTORICAL_SNAPSHOT",
                status: "UNAVAILABLE",
                stale: false,
                ageSeconds: null,
                maximumAgeSeconds: null,
                notLiveObservation: true,
            }),
            provenance: Object.freeze({
                observedAtUtc: "UNAVAILABLE",
                snapshotSha256: "UNAVAILABLE",
                source: "UNAVAILABLE",
                observationVersion: "UNAVAILABLE",
                notLiveObservation: true,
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

    const accountContext = savedSnapshotModel?.accountContext ?? {};
    // Verified identity derived strictly from the read-model contracts. The
    // immutable acc_ account id is NOT exposed by the current observation /
    // saved-snapshot read models, so accountId stays null; identityVerified /
    // propPhase / accountScope are preserved verbatim when present.
    const verifiedIdentity = Object.freeze({
        accountId: text(accountContext.accountId, null),
        identityVerified: accountContext.identityVerified === true
            || observationView?.target?.identityVerified === true,
        propPhase: text(accountContext.propPhase, null),
        accountScope: text(accountContext.accountScope, null),
    });

    const selectionView = buildChallengeSelectionView(
        challengeSelection,
        { accounts: registeredAccounts, verifiedIdentity },
    );

    const accountIdentity = projectAccountIdentity(selectionView, savedSnapshotModel);

    // Fail-closed account-data gating: account-specific financial / challenge /
    // position / protection data is shown only when the selected account is
    // formally associated with the verified runtime account identity.
    const observationAccepted = selectionView?.identityBinding?.observationAccepted === true;
    const protectionStatus = projectProtectionStatus(protectionReadModel, observationAccepted);

    const financial = isFixture
        ? projectFixtureFinancial()
        : projectHyroFinancial(savedSnapshotModel, observationAccepted);

    const challenge = isFixture
        ? projectFixtureChallenge()
        : projectHyroChallenge(savedSnapshotModel, observationView, { observationAccepted, selectionView });

    const position = isFixture
        ? projectFixturePosition()
        : projectHyroPosition(savedSnapshotModel, observationAccepted);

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
            protectionStatusReadPath: text(provider.protectionStatusReadPath, null),
        }),
        financial: Object.freeze(financial),
        challenge: Object.freeze(challenge),
        position: Object.freeze(position),
        selection: selectionView,
        accountIdentity: Object.freeze(accountIdentity),
        protectionStatus: Object.freeze(protectionStatus),
        contractReference: Object.freeze(projectContractReference(selectionView)),
        dataGating: Object.freeze({
            observationAccepted,
            accountSpecificDataShown: observationAccepted,
            status: observationAccepted
                ? "OBSERVATION_ACCEPTED"
                : "OBSERVATION_REJECTED_FAIL_CLOSED",
        }),
        freshness: Object.freeze({
            // D2: distinguish the snapshot class (always historical) from the
            // acquisition-time freshness. "HISTORICAL_FRESH" only means the
            // observation was fresh when it was captured, not that it is fresh now.
            className: text(snapshotFreshness.className, "HISTORICAL_SNAPSHOT"),
            status: text(snapshotFreshness.status, "UNAVAILABLE"),
            stale: snapshotFreshness.stale === true,
            ageSeconds: integerOrNull(snapshotFreshness.ageSeconds),
            maximumAgeSeconds: integerOrNull(snapshotFreshness.maximumAgeSeconds),
            notLiveObservation: true,
        }),
        provenance: Object.freeze({
            observedAtUtc: text(savedSnapshotModel?.observedAtUtc, "UNAVAILABLE"),
            snapshotSha256: text(savedSnapshotModel?.snapshotSha256, "UNAVAILABLE"),
            source: isFixture ? "IN_MEMORY_FIXTURE" : "SAVED_SNAPSHOT",
            observationVersion: text(observationReadModel?.source?.observationVersion, "UNAVAILABLE"),
            // D1: a saved snapshot is by definition not a live observation.
            notLiveObservation: true,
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

/* Display-only number formatting. The underlying model keeps the raw string
   (full precision) unchanged; only the rendered text is localized with
   thousands separators and two decimal places. Negative values keep their
   sign, zero stays zero, and non-numeric strings (e.g. "0 / 3") are returned
   verbatim. */
const formatNumericDisplay = (raw) => {
    const trimmed = String(raw).trim();
    const candidate = trimmed.replace(/,/g, "");
    const numeric = Number(candidate);
    if (candidate !== "" && Number.isFinite(numeric)) {
        return numeric.toLocaleString("en-US", {
            minimumFractionDigits: 2,
            maximumFractionDigits: 2,
        });
    }
    return trimmed;
};

export function formatPropMetric(value, { historicalSuffix = false } = {}) {
    if (!value || value.presentable === false) return "—";
    const number = formatNumericDisplay(value.value);
    const unit = value.unit && value.unit !== "UNKNOWN" ? value.unit : null;
    const currency = value.currency && value.currency !== "UNKNOWN" ? value.currency : null;
    // D3: currency is appended only when the provider contract establishes it.
    const currencyVerified = typeof value.currencyAuthority === "string"
        && value.currencyAuthority !== "UNKNOWN"
        && value.currencyAuthority !== "";

    let text = number;
    if (currency && currencyVerified) {
        text = `${number} ${currency}`;
    } else if (unit) {
        text = `${number} ${unit}`;
    } else if (currency && !currencyVerified) {
        text = `${number} (CURRENCY UNVERIFIED)`;
    }
    if (historicalSuffix && value.availability === PROP_STATUS_AVAILABILITY.HISTORICAL) {
        text = `${text} (履歴)`;
    }
    return text;
}

export function formatPropChallengeMetric(entry) {
    if (!entry || entry.presentable === false) return "—";
    return formatPropMetric(entry, { historicalSuffix: true });
}

export { formatSnapshotValue };

/* Re-export the display-only challenge selection primitives so the ACCOUNT
   STATUS view can drive the selection dropdown through the single,
   provider-neutral status model (never through a second authority). */
export {
    normalizeChallengeSelection,
    listAccountTypes,
    buildChallengeSelectionView,
    PROP_ACCOUNT_TYPE,
    PROP_ACCOUNT_TYPE_LABELS,
} from "./propChallengeSelectionModel.js";
