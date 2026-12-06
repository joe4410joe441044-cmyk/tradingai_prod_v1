import { useEffect, useMemo, useState } from "react";

import StatusMetric from "../runtime/StatusMetric.jsx";
import { fetchHyroSavedSnapshot } from "../../features/prop-accounts/hyroSavedSnapshotApi.js";
import { readHyroObservationReadModel } from "../../features/prop-accounts/hyroObservationReadApi.js";
import {
    buildPropAccountStatus,
    formatPropChallengeMetric,
    formatPropMetric,
    PROP_STATUS_AVAILABILITY,
} from "../../features/prop-accounts/propAccountStatusModel.js";
import {
    PROP_ACCOUNT_PROVIDERS,
    TEST_ONLY_PROP_ACCOUNT_PROVIDERS,
    isTestOnlyProvider,
} from "../../features/prop-accounts/propAccountProviders.js";
import "./prop-accounts.css";

/* =================================================
   PROP ACCOUNT STATUS (display-only).

   Mirrors the approved ACCOUNT STATUS visual design
   (nine-card financial grid, status metric grid) for the
   PROP account view. This component never mutates runtime
   state, never grants execution authority, and never issues
   order / BOT / authenticated write calls.

   CRITICAL: the full page structure is ALWAYS rendered.
   Data availability affects field values and status
   indicators, never the existence of the structure.
================================================= */

const FINANCIAL_GLYPHS = {
    equity: (
        <>
            <ellipse cx="12" cy="7" rx="6" ry="3" />
            <path d="M6 7v5c0 1.66 2.69 3 6 3s6-1.34 6-3V7" />
            <path d="M6 12v5c0 1.66 2.69 3 6 3s6-1.34 6-3v-5" />
        </>
    ),
    availableBalance: (
        <>
            <rect x="3" y="6" width="18" height="13" rx="2" />
            <path d="M3 10h18" />
            <circle cx="16" cy="14" r="1" />
        </>
    ),
    walletBalance: (
        <>
            <path d="M4 7h14a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V7z" />
            <path d="M4 7a3 3 0 0 1 3-3h9" />
            <circle cx="17" cy="13" r="1" />
        </>
    ),
    unrealizedPnl: (
        <>
            <polyline points="3 17 9 11 13 14 21 6" />
            <polyline points="15 6 21 6 21 12" />
        </>
    ),
    realizedPnlToday: (
        <>
            <line x1="5" y1="21" x2="5" y2="13" />
            <line x1="12" y1="21" x2="12" y2="8" />
            <line x1="19" y1="21" x2="19" y2="11" />
        </>
    ),
    totalPnlToday: (
        <>
            <polyline points="3 19 9 13 13 15 21 7" />
            <path d="M3 19h18" />
        </>
    ),
    marginUsed: (
        <>
            <path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z" />
            <line x1="12" y1="9" x2="12" y2="13" />
        </>
    ),
    marginAvailable: (
        <>
            <path d="M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6z" />
            <polyline points="9 12 11 14 15 10" />
        </>
    ),
    marginRatio: (
        <>
            <circle cx="12" cy="12" r="9" />
            <line x1="8.5" y1="15.5" x2="15.5" y2="8.5" />
            <circle cx="9" cy="9" r="1" />
            <circle cx="15" cy="15" r="1" />
        </>
    ),
};

function PropFinancialIcon({ icon = "equity", tone = "neutral" }) {
    return (
        <span className={`as-fin-icon as-fin-icon--${tone}`} data-testid={`prop-financial-icon-${icon}`}>
            <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
                strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
                {FINANCIAL_GLYPHS[icon]}
            </svg>
        </span>
    );
}

function PropFinancialMetricCard({ metric }) {
    const stateClass = metric.state ? `as-fin-card-state--${metric.state.toLowerCase()}` : "";
    const presentable = metric.value !== null && metric.value !== undefined && metric.value !== "";
    const value = metric.availability === PROP_STATUS_AVAILABILITY.HISTORICAL
        ? formatPropMetric({ value: metric.value, unit: metric.unit, currency: metric.currency, presentable })
        : (presentable ? String(metric.value) : "UNAVAILABLE");
    return (
        <div className={`as-fin-card as-fin-card--${metric.tone ?? "neutral"}`} data-testid={`prop-financial-${metric.key}`}>
            <div className="as-fin-card-head as-fin-card-identity">
                <PropFinancialIcon icon={metric.icon} tone={metric.tone ?? "neutral"} />
                <div className="as-fin-card-title">
                    <span className="as-fin-card-label">{metric.label}</span>
                    <span className="as-fin-card-jp">{metric.jpLabel}</span>
                </div>
            </div>
            <div className="as-fin-card-value-cluster">
                <div className="as-fin-card-value">
                    <span className="as-fin-card-number" data-testid={`prop-financial-${metric.key}-value`}>
                        {value}
                    </span>
                    {metric.unit && (
                        <span className="as-fin-card-unit" data-testid={`prop-financial-${metric.key}-unit`}>
                            {metric.unit}
                        </span>
                    )}
                </div>
                {metric.state && (
                    <span className={`as-fin-card-state ${stateClass}`} data-testid={`prop-financial-${metric.key}-state`}>
                        {metric.state}
                    </span>
                )}
            </div>
        </div>
    );
}

function PropChallengeStatus({ challenge }) {
    const rows = [
        ["Provider（プロバイダー）", challenge.provider, "challenge-provider"],
        ["Account Identity（口座識別）", challenge.accountIdentity, "challenge-account-identity"],
        ["Challenge Identity（チャレンジ識別）", challenge.challengeIdentity, "challenge-identity"],
        ["Challenge Stage（段階）", challenge.challengeStage, "challenge-stage"],
        ["Challenge Status（状態）", challenge.challengeStatus, "challenge-status"],
        ["Initial Challenge Capital（初期資金）", formatPropChallengeMetric(challenge.initialChallengeCapital), "challenge-initial-capital"],
        ["Profit Target（利益目標）", formatPropChallengeMetric(challenge.profitTarget), "challenge-profit-target"],
        ["Profit Progress（利益進捗）", formatPropChallengeMetric(challenge.profitProgress), "challenge-profit-progress"],
        ["Daily Loss Limit（日次損失上限）", formatPropChallengeMetric(challenge.dailyLossLimit), "challenge-daily-loss-limit"],
        ["Current Daily Loss（現在の日次損失）", formatPropChallengeMetric(challenge.currentDailyLoss), "challenge-current-daily-loss"],
        ["Remaining Daily Loss（残存日次損失許容）", formatPropChallengeMetric(challenge.remainingDailyLossAllowance), "challenge-remaining-daily-loss"],
        ["Maximum Drawdown Limit（最大DD上限）", formatPropChallengeMetric(challenge.maximumDrawdownLimit), "challenge-max-drawdown-limit"],
        ["Current Drawdown（現在DD）", formatPropChallengeMetric(challenge.currentDrawdown), "challenge-current-drawdown"],
        ["Remaining Drawdown（残存DD許容）", formatPropChallengeMetric(challenge.remainingDrawdownAllowance), "challenge-remaining-drawdown"],
        ["Rule Violations（ルール違反）", Number.isInteger(challenge.ruleViolations) ? String(challenge.ruleViolations) : "UNAVAILABLE", "challenge-rule-violations"],
        ["Trading Day Requirements（取引日要件）", formatPropChallengeMetric(challenge.tradingDayRequirements), "challenge-trading-days"],
    ];
    return (
        <div className="as-financial-details as-financial-details--open" data-testid="prop-challenge-status">
            {rows.map(([label, value, testId]) => (
                <StatusMetric key={testId} label={label} value={value} testId={testId} tone="connection" />
            ))}
        </div>
    );
}

/* Single-entry challenge selector. The saved snapshot only ever
   exposes one "current trial" challenge, so selection is shown as
   a disabled/unavailable single entry rather than a fabricated list. */
function PropChallengeSelector({ challenge }) {
    const known = challenge.challengeStatus !== "UNAVAILABLE" || challenge.challengeStage !== "UNAVAILABLE";
    const label = known
        ? `${challenge.challengeStage} / ${challenge.challengeStatus}`
        : "CHALLENGE UNAVAILABLE";
    return (
        <div className="as-account-view" data-testid="prop-challenge-selector">
            <span className="as-account-view-label">CHALLENGE（チャレンジ）</span>
            <div className="as-account-view-options">
                <button
                    type="button"
                    className="as-account-view-option as-account-view-option--selected"
                    aria-pressed={known}
                    disabled={!known}
                    data-testid="prop-challenge-option"
                >
                    {label}
                </button>
            </div>
        </div>
    );
}

function PropObservationBanner({ status, loading }) {
    if (loading) {
        return (
            <div className="hyro-trial-warning" role="status" data-testid="prop-observation-banner-loading">
                PROP口座の保存済み観測を読み込み中…（ページ構造は表示したままです）
            </div>
        );
    }
    if (status.availability === PROP_STATUS_AVAILABILITY.UNAVAILABLE) {
        return (
            <div className="hyro-trial-warning" role="status" data-testid="prop-observation-banner-unavailable">
                PROP ACCOUNT STATUS UNAVAILABLE — {status.reason || "PROP_OBSERVATION_UNAVAILABLE"}
                {" "}（保存済みの読み取り専用プロジェクションが必要です。ライブ照会・注文・実行権限はありません。）
            </div>
        );
    }
    if (status.freshness.stale) {
        return (
            <div className="hyro-trial-warning" role="status" data-testid="prop-observation-banner-stale">
                STALE OBSERVATION（古い観測） — 現在の実行可能資金として扱いません。
            </div>
        );
    }
    return (
        <div className="hyro-trial-warning" role="status" data-testid="prop-observation-banner-historical">
            SAVED SNAPSHOT · NOT LIVE（履歴スナップショット） — 現在の実行可能資金の権威ではありません。
        </div>
    );
}

export default function PropAccountStatusView({
    providerId = "HYROTRADER",
    onProviderChange = () => {},
    initialStatus = null,
    includeTestProvider = false,
}) {
    const [selectedProviderId, setSelectedProviderId] = useState(providerId);
    const [fetchedStatus, setFetchedStatus] = useState(initialStatus);

    const selectedIsFixture = isTestOnlyProvider(selectedProviderId);
    const fixtureStatus = useMemo(
        () => (selectedIsFixture ? buildPropAccountStatus({ providerId: selectedProviderId }) : null),
        [selectedIsFixture, selectedProviderId],
    );

    useEffect(() => {
        if (initialStatus || selectedIsFixture) return undefined;
        let active = true;
        Promise.all([fetchHyroSavedSnapshot(), readHyroObservationReadModel()])
            .then(([snapshotResult, observationResult]) => {
                if (!active) return;
                const savedSnapshotModel = snapshotResult?.ok ? snapshotResult.snapshot : null;
                const observationReadModel = observationResult?.ok ? observationResult.readModel : null;
                setFetchedStatus(buildPropAccountStatus({ providerId: selectedProviderId, savedSnapshotModel, observationReadModel }));
            })
            .catch(() => {
                if (active) setFetchedStatus(buildPropAccountStatus({ providerId: selectedProviderId }));
            });
        return () => { active = false; };
    }, [selectedProviderId, initialStatus, selectedIsFixture]);

    // The page structure is ALWAYS complete. When no observation has
    // arrived yet, we fall back to a full UNAVAILABLE projection.
    const status = initialStatus ?? fixtureStatus ?? fetchedStatus
        ?? buildPropAccountStatus({ providerId: selectedProviderId });
    // Loading is derived: true only while a real fetch is outstanding.
    const loading = !initialStatus && !selectedIsFixture && !fetchedStatus;

    const providers = [
        ...Object.values(PROP_ACCOUNT_PROVIDERS),
        ...(includeTestProvider ? Object.values(TEST_ONLY_PROP_ACCOUNT_PROVIDERS) : []),
    ];

    const { provider, financial, challenge, position, freshness, provenance, authority, completeness } = status;

    return (
        <section className="account-status-page account-runtime-overview" data-testid="prop-account-status">
            {/* PROP PROVIDER selector — display only, always visible */}
            <div className="as-account-view" data-testid="prop-provider-selector">
                <span className="as-account-view-label">PROP PROVIDER（PROPプロバイダー）</span>
                <div className="as-account-view-options">
                    {providers.map((entry) => (
                        <button
                            key={entry.id}
                            type="button"
                            className={`as-account-view-option${provider.id === entry.id ? " as-account-view-option--selected" : ""}`}
                            aria-pressed={provider.id === entry.id}
                            data-testid={`prop-provider-option-${entry.id.toLowerCase()}`}
                            onClick={() => { setSelectedProviderId(entry.id); onProviderChange?.(entry.id); }}
                        >
                            {entry.label}
                        </button>
                    ))}
                </div>
            </div>

            {/* CHALLENGE selector — single current-trial entry, disabled when unknown */}
            <PropChallengeSelector challenge={challenge} />

            {/* Observation state banner — never replaces the page structure */}
            <PropObservationBanner status={status} loading={loading} />

            <article className="semantic-card as-primary-card clear" data-testid="prop-account-section">
                <header className="as-account-summary" data-testid="prop-account-header" data-view="PROP">
                    <div className="as-account-summary-identity">
                        <span className="semantic-card-kicker">PROP Account（PROP口座）</span>
                        <h2>{provider.label} / {challenge.challengeStatus}</h2>
                    </div>
                    <p className="as-account-summary-context" data-testid="prop-account-context">
                        {provider.dataSource} · NOT LIVE / 履歴スナップショット
                    </p>
                    <div className="as-account-summary-position">
                        <span>CHALLENGE（チャレンジ）</span>
                        <strong data-testid="prop-account-challenge-stage">{challenge.challengeStage}</strong>
                    </div>
                    <span className="as-account-summary-authority" data-testid="prop-account-authority">READ ONLY</span>
                </header>

                {/* ACCOUNT FINANCIAL STATUS — nine-card grid, always rendered */}
                <section className="as-financial-frame" data-testid="prop-financial-status" data-view="PROP">
                    <header className="as-financial-frame-header">
                        <div className="as-financial-frame-title">
                            <span className="as-financial-kicker">Account Financial Status</span>
                        </div>
                    </header>
                    <div className="as-financial-grid" data-testid="prop-financial-grid">
                        {financial.map((cell) => <PropFinancialMetricCard key={cell.key} metric={cell} />)}
                    </div>
                    <small className="semantic-card-note" data-testid="prop-financial-not-executable">
                        Equity・残高は保存済み観測です。現在の実行可能資金の権威ではありません。
                    </small>
                </section>

                {/* PROP CHALLENGE STATUS — always rendered */}
                <section className="semantic-card as-card clear" data-testid="prop-challenge-section">
                    <header className="semantic-card-header">
                        <div>
                            <span className="semantic-card-kicker">Challenge rules（チャレンジ規則）</span>
                            <h2>PROP Challenge Status（PROPチャレンジ状態）</h2>
                        </div>
                        <span className="semantic-badge">CHALLENGE</span>
                    </header>
                    <PropChallengeStatus challenge={challenge} />
                </section>
            </article>

            {/* CURRENT POSITION / LAST POSITION EVENT — always rendered */}
            <div className="as-secondary-grid">
                <article className="semantic-card as-card clear" data-testid="prop-position-section">
                    <header className="semantic-card-header">
                        <div><span className="semantic-card-kicker">Observation（観測時点）</span><h2>Current Position（現在ポジション）</h2></div>
                        <span className="semantic-badge">HISTORICAL</span>
                    </header>
                    <div className="semantic-metric-grid three-columns" data-testid="prop-position-grid">
                        <StatusMetric label="Positions（ポジション件数）" value={Number.isInteger(position.positionsCount) ? String(position.positionsCount) : "UNAVAILABLE"} testId="prop-position-count" tone="connection" />
                        <StatusMetric label="Positions Completeness（完全性）" value={position.positionsCompleteness} testId="prop-position-completeness" tone="connection" />
                        <StatusMetric label="Open Orders Completeness（通常注文完全性）" value={position.openOrdersCompleteness} testId="prop-open-orders-completeness" tone="connection" />
                        <StatusMetric label="Conditional Orders（条件注文）" value={position.conditionalOrdersCompleteness} testId="prop-conditional-orders" tone="connection" />
                        <StatusMetric label="FLAT Claim（FLAT主張）" value={position.flatClaim} testId="prop-flat-claim" tone="connection" />
                    </div>
                    <small className="semantic-card-note">
                        未確認の注文完全性を「0件」として表示しません。
                    </small>
                </article>

                <article className="semantic-card as-card clear" data-testid="prop-last-position-event-section">
                    <header className="semantic-card-header">
                        <div><span className="semantic-card-kicker">Historical（履歴）</span><h2>Last Position Event（最終ポジションイベント）</h2></div>
                        <span className="semantic-badge">UNAVAILABLE</span>
                    </header>
                    <p className="semantic-card-note" data-testid="prop-last-position-event">
                        {position.lastPositionEvent.presentable ? formatPropMetric(position.lastPositionEvent) : "UNAVAILABLE — 履歴スナップショットに最終ポジションイベントは含まれません。"}
                    </p>
                </article>
            </div>

            {/* ACCOUNT RUNTIME + PROP CONTEXT — always rendered */}
            <div className="as-secondary-grid">
                <article className="semantic-card as-card clear" data-testid="prop-runtime-section">
                    <header className="semantic-card-header">
                        <div><span className="semantic-card-kicker">Runtime authority（実行権限）</span><h2>Account Runtime（アカウント実行状態）</h2></div>
                        <span className="semantic-badge">READ ONLY</span>
                    </header>
                    <div className="as-authority-grid" data-testid="prop-runtime-authority-grid">
                        <StatusMetric label="Runtime Authority（実行権限）" value={authority.runtimeAuthority} testId="prop-runtime-authority" tone="execution" />
                        <StatusMetric label="Order Authority（注文権限）" value={authority.orderAuthority ? "PRESENT" : "NONE"} testId="prop-order-authority" tone="execution" />
                        <StatusMetric label="Execution Authority（実行権限）" value={authority.executionAuthority} testId="prop-execution-authority" tone="execution" />
                        <StatusMetric label="PROP Rule Authority（規則権威）" value={authority.propRuleAuthority} testId="prop-rule-authority" tone="execution" />
                    </div>
                    <p className="semantic-card-note">この画面から取引システムを操作することはありません。実行・注文権限はありません。</p>
                </article>

                <article className="semantic-card as-card clear" data-testid="prop-context-section">
                    <header className="semantic-card-header">
                        <div><span className="semantic-card-kicker">Provenance（出所）</span><h2>PROP Context（PROP状態）</h2></div>
                        <span className="semantic-badge">CONTEXT</span>
                    </header>
                    <div className="semantic-metric-grid three-columns" data-testid="prop-context-grid">
                        <StatusMetric label="Data Source（データソース）" value={provenance.source} testId="prop-context-source" tone="connection" />
                        <StatusMetric label="Observed At (UTC)（観測時刻）" value={provenance.observedAtUtc} testId="prop-context-observed-at" tone="connection" />
                        <StatusMetric label="Freshness（鮮度）" value={`${freshness.status}${freshness.stale ? " / STALE" : ""}`} testId="prop-context-freshness" tone="connection" />
                        <StatusMetric label="Not Live Observation（非ライブ観測）" value={provenance.notLiveObservation ? "true" : "false"} testId="prop-context-not-live" tone="connection" />
                        <StatusMetric label="Universe Status（ユニバース状態）" value={completeness.universeStatus} testId="prop-context-universe" tone="connection" />
                        <StatusMetric label="Account Instrument Authority" value={completeness.accountInstrumentAuthority} testId="prop-context-instrument-authority" tone="connection" />
                    </div>
                    <small className="semantic-card-note" data-testid="prop-context-sha256">
                        Snapshot SHA256: {provenance.snapshotSha256}
                    </small>
                </article>
            </div>
        </section>
    );
}
