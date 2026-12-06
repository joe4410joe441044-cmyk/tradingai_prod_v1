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

/* Phase A: financial card. The primary value is an em dash when the metric is
   unavailable (never an oversized "UNAVAILABLE" number); availability is
   expressed as a compact state badge. Presentable values are localized with
   thousands separators and two decimals without mutating the raw model. */
function PropFinancialMetricCard({ metric }) {
    const presentable = metric.value !== null && metric.value !== undefined && metric.value !== "";
    const historical = metric.availability === PROP_STATUS_AVAILABILITY.HISTORICAL;
    const value = presentable ? formatPropMetric(metric) : "—";
    const state = presentable
        ? (historical ? "HISTORICAL" : null)
        : "UNAVAILABLE";
    const stateClass = state ? `as-fin-card-state--${state.toLowerCase()}` : "";
    return (
        <div
            className={`as-fin-card as-fin-card--${metric.tone ?? "neutral"}${presentable ? "" : " as-fin-card--unavailable"}`}
            data-testid={`prop-financial-${metric.key}`}
        >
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
                </div>
                {state && (
                    <span className={`as-fin-card-state ${stateClass}`} data-testid={`prop-financial-${metric.key}-state`}>
                        {state}
                    </span>
                )}
            </div>
        </div>
    );
}

/* Phase C: challenge status as a compact responsive grid. Primary metrics are
   grouped by domain; rule violations are emphasized; identity/provenance live
   in the expandable details below (never in the primary metric grid). */
function PropChallengeStatus({ challenge }) {
    const violations = Number.isInteger(challenge.ruleViolations)
        ? String(challenge.ruleViolations)
        : "UNAVAILABLE";
    const groups = [
        {
            title: "Challenge Overview（チャレンジ概要）",
            rows: [
                ["Challenge Stage（段階）", `${challenge.challengeStage}（観測時点）`, "challenge-stage"],
                ["Challenge Status（状態）", `${challenge.challengeStatus}（観測時点）`, "challenge-status"],
                ["Initial Challenge Capital（初期チャレンジ資金）", formatPropChallengeMetric(challenge.initialChallengeCapital), "challenge-initial-capital"],
            ],
        },
        {
            title: "Profit & Trading Progress（利益・取引進捗）",
            rows: [
                ["Profit Target（利益目標）", formatPropChallengeMetric(challenge.profitTarget), "challenge-profit-target"],
                ["Profit Progress（利益進捗）", formatPropChallengeMetric(challenge.profitProgress), "challenge-profit-progress"],
                ["Trading Day Requirements（取引日要件）", formatPropChallengeMetric(challenge.tradingDayRequirements), "challenge-trading-days"],
            ],
        },
        {
            title: "Daily Loss（日次損失）",
            rows: [
                ["Daily Loss Limit（日次損失上限）", formatPropChallengeMetric(challenge.dailyLossLimit), "challenge-daily-loss-limit"],
                ["Current Daily Loss（現在の日次損失）", formatPropChallengeMetric(challenge.currentDailyLoss), "challenge-current-daily-loss"],
                ["Remaining Daily Loss（残存日次損失許容）", formatPropChallengeMetric(challenge.remainingDailyLossAllowance), "challenge-remaining-daily-loss"],
            ],
        },
        {
            title: "Maximum Drawdown（最大ドローダウン）",
            rows: [
                ["Maximum Drawdown Limit（最大DD上限）", formatPropChallengeMetric(challenge.maximumDrawdownLimit), "challenge-max-drawdown-limit"],
                ["Current Drawdown（現在DD）", formatPropChallengeMetric(challenge.currentDrawdown), "challenge-current-drawdown"],
                ["Remaining Drawdown（残存DD許容）", formatPropChallengeMetric(challenge.remainingDrawdownAllowance), "challenge-remaining-drawdown"],
            ],
        },
    ];
    return (
        <div className="prop-challenge-status" data-testid="prop-challenge-status">
            <div className="prop-rule-violations" data-testid="prop-rule-violations">
                <span className="prop-rule-violations-label">RULE VIOLATIONS（ルール違反）</span>
                <strong data-testid="challenge-rule-violations">{violations}</strong>
                <small>観測時点の履歴値 — 現在の遵守状態を示しません</small>
            </div>
            {groups.map((group) => (
                <div className="prop-challenge-group" key={group.title}>
                    <span className="prop-challenge-group-title">{group.title}</span>
                    <div className="semantic-metric-grid three-columns">
                        {group.rows.map(([label, value, testId]) => (
                            <StatusMetric key={testId} label={label} value={value} testId={testId} tone="connection" />
                        ))}
                    </div>
                </div>
            ))}
            <div className="prop-challenge-group">
                <span className="prop-challenge-group-title">Provider-Reported Loss（プロバイダー報告損失）</span>
                <div className="semantic-metric-grid three-columns">
                    <StatusMetric label="Current Loss（現在損失・観測時点）" value={formatPropChallengeMetric(challenge.currentLoss)} testId="challenge-current-loss" tone="connection" />
                    <StatusMetric label="Daily Loss Provenance（日次損失の出所）" value="NOT VERIFIED（日次損失として未検証）" testId="challenge-current-loss-provenance" tone="connection" />
                </div>
            </div>
        </div>
    );
}

/* Secondary identity + provenance, collapsed behind ACCOUNT / CHALLENGE
   DETAILS. Required information is never removed, only demoted. */
function PropChallengeDetails({ challenge, provenance, freshness, completeness }) {
    const [open, setOpen] = useState(false);
    return (
        <div className="prop-challenge-details" data-testid="prop-challenge-details">
            <button
                type="button"
                className="as-details-toggle"
                aria-expanded={open}
                aria-controls="prop-challenge-details-body"
                onClick={() => setOpen((value) => !value)}
                data-testid="prop-challenge-details-toggle"
            >
                ACCOUNT / CHALLENGE DETAILS {open ? "▲" : "▼"}
            </button>
            {open && (
                <div className="as-financial-details as-financial-details--open" data-testid="prop-challenge-details-body">
                    <div className="as-primary-details">
                        <StatusMetric label="Provider Identity（プロバイダー識別）" value={challenge.provider} testId="challenge-provider" tone="connection" />
                        <StatusMetric label="Account Reference（口座参照）" value={challenge.accountIdentity} testId="challenge-account-identity" tone="connection" />
                        <StatusMetric label="Challenge Reference（チャレンジ参照）" value={challenge.challengeIdentity} testId="challenge-identity" tone="connection" />
                        <StatusMetric label="Observation Scope（観測スコープ）" value={challenge.observationScope} testId="challenge-observation-scope" tone="connection" />
                        <StatusMetric label="Observed At (UTC)（観測時刻）" value={provenance.observedAtUtc} testId="challenge-observed-at" tone="connection" />
                        <StatusMetric label="Data Source（データソース）" value={provenance.source} testId="challenge-data-source" tone="connection" />
                        <StatusMetric label="Acquisition Freshness（取得時鮮度）" value={freshness.status} testId="challenge-acquisition-freshness" tone="connection" />
                        <StatusMetric label="Universe Status（ユニバース状態）" value={completeness.universeStatus} testId="challenge-universe-status" tone="connection" />
                    </div>
                    <p className="semantic-card-note">
                        Provider capability is read-only and historical; no execution authority is derived.
                        {" "}（プロバイダー能力は参照専用・履歴です。実行権限は発生しません。）
                    </p>
                </div>
            )}
        </div>
    );
}

/* Single-entry challenge selector. The saved snapshot only ever exposes one
   "current trial" challenge, so selection is shown as a single identity-bound
   entry rather than a fabricated multi-option dropdown. */
function PropChallengeSelector({ challenge }) {
    const known = challenge.challengeStatus !== "UNAVAILABLE" || challenge.challengeStage !== "UNAVAILABLE";
    const label = known
        ? `${challenge.challengeStage} / ${challenge.challengeStatus}（観測時点）`
        : "CHALLENGE UNAVAILABLE";
    return (
        <div className="as-account-view" data-testid="prop-challenge-selector">
            <span className="as-account-view-label">CHALLENGE / ACCOUNT（チャレンジ）</span>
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
            {/* Phase B: compact account selection panel (provider + challenge). */}
            <div className="prop-account-controls" data-testid="prop-account-controls">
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
                <PropChallengeSelector challenge={challenge} />
            </div>

            {/* Observation state banner — never replaces the page structure */}
            <PropObservationBanner status={status} loading={loading} />

            <article className="semantic-card as-primary-card clear" data-testid="prop-account-section">
                <header className="as-account-summary" data-testid="prop-account-header" data-view="PROP">
                    <div className="as-account-summary-identity">
                        <span className="semantic-card-kicker">PROP Account（PROP口座）</span>
                        <h2>{provider.label} / {challenge.challengeStatus}（観測時点）</h2>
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
                    <PropChallengeDetails
                        challenge={challenge}
                        provenance={provenance}
                        freshness={freshness}
                        completeness={completeness}
                    />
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
                        <StatusMetric label="Observation Class（観測種別）" value={freshness.className} testId="prop-context-freshness" tone="connection" />
                        <StatusMetric label="Not Live Observation（非ライブ観測）" value={provenance.notLiveObservation === true ? "NOT LIVE" : "LIVE"} testId="prop-context-not-live" tone="connection" />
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
