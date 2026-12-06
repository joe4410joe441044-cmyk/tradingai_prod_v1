import { useEffect, useMemo, useState } from "react";

import StatusMetric from "../runtime/StatusMetric.jsx";
import { fetchHyroSavedSnapshot } from "../../features/prop-accounts/hyroSavedSnapshotApi.js";
import { readHyroObservationReadModel } from "../../features/prop-accounts/hyroObservationReadApi.js";
import {
    buildPropAccountStatus,
    formatPropChallengeMetric,
    formatPropMetric,
    PROP_STATUS_AVAILABILITY,
    PROP_ACCOUNT_TYPE,
    listAccountTypes,
    normalizeChallengeSelection,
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

   The challenge selection (provider -> account type ->
   program -> contract version -> account size -> phase ->
   registered account) is DISPLAY-ONLY. It never changes the
   runtime execution account, never activates a connection,
   never starts a trading cycle, and never writes any
   configuration.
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

/* =================================================
   Challenge selection controls (display-only).

   PROVIDER -> ACCOUNT TYPE -> CHALLENGE PROGRAM ->
   CONTRACT VERSION -> ACCOUNT SIZE -> PHASE ->
   REGISTERED ACCOUNT.

   FREE TRIAL exposes one pseudo-program with no catalog
   hierarchy. PAID CHALLENGE exposes the WORK_DD public
   contract catalog programs / versions / sizes / phases.
   Selecting anything here never mutates runtime state.
================================================= */
function formatAccountSizeOption(amount) {
    if (amount === null || amount === undefined || amount === "") return "—";
    return Number(amount).toLocaleString("en-US");
}

function PropAccountTypeControl({ selection, onSelect }) {
    const accountTypes = listAccountTypes();
    return (
        <div className="as-account-view" data-testid="prop-account-type-selector">
            <span className="as-account-view-label">ACCOUNT TYPE（口座種別）</span>
            <div className="as-account-view-options">
                {accountTypes.map((type) => (
                    <button
                        key={type.id}
                        type="button"
                        className={`as-account-view-option${selection.accountType === type.id ? " as-account-view-option--selected" : ""}`}
                        aria-pressed={selection.accountType === type.id}
                        data-testid={`prop-account-type-option-${type.id.toLowerCase()}`}
                        onClick={() => onSelect("accountType", type.id)}
                    >
                        {type.label}
                    </button>
                ))}
            </div>
        </div>
    );
}

function PropSelectControl({ label, value, options, onSelect, field, testId, jpLabel }) {
    return (
        <div className="prop-select-control" data-testid={testId}>
            <span className="prop-select-control-label">
                {label}{jpLabel ? <small>{jpLabel}</small> : null}
            </span>
            <select
                className="prop-select-control-input"
                value={value ?? ""}
                onChange={(event) => onSelect(field, event.target.value)}
                data-testid={`${testId}-input`}
            >
                {options.map((option) => (
                    <option key={option.value} value={option.value}>
                        {option.label}
                    </option>
                ))}
            </select>
        </div>
    );
}

function PropChallengeSelector({ selection, status, onSelect }) {
    const view = status.selection ?? {};
    const isPaid = selection.accountType === PROP_ACCOUNT_TYPE.PAID_CHALLENGE;
    const program = view.selectedProgram ?? null;
    const programs = view.programs ?? [];

    const versionOptions = (program?.versions ?? []).map((version) => ({
        value: version.id,
        label: version.label,
    }));
    const sizeOptions = (program?.sizes ?? []).map((size) => ({
        value: String(size.amount),
        label: `${formatAccountSizeOption(size.amount)}${size.denomination ? ` ${size.denomination}` : ""}`,
    }));
    const phaseOptions = (view.phases ?? []).map((phase) => ({
        value: phase.id,
        label: phase.label,
    }));
    const accountOptions = (view.registeredAccounts ?? []).map((account) => ({
        value: account.accountId,
        label: `${account.label} (${account.phase}${account.verified ? " · VERIFIED" : ""}${account.historical ? " · HISTORICAL" : ""})`,
    }));

    const hasRegisteredAccounts = accountOptions.length > 0;

    return (
        <div className="as-account-view" data-testid="prop-challenge-selector">
            <span className="as-account-view-label">CHALLENGE / ACCOUNT（チャレンジ）</span>
            <div className="prop-challenge-selection" data-testid="prop-challenge-selection">
                <PropAccountTypeControl selection={selection} onSelect={onSelect} />

                {isPaid && program ? (
                    <>
                        <PropSelectControl
                            label="CHALLENGE PROGRAM（プログラム）"
                            value={selection.programId}
                            options={programs.map((entry) => ({ value: entry.id, label: `${entry.label}${entry.status === "DISCONTINUED" ? " · DISCONTINUED" : ""}` }))}
                            onSelect={onSelect}
                            field="programId"
                            testId="prop-program-select"
                        />
                        <PropSelectControl
                            label="CONTRACT VERSION（契約バージョン）"
                            value={selection.versionId}
                            options={versionOptions}
                            onSelect={onSelect}
                            field="versionId"
                            testId="prop-version-select"
                        />
                        <PropSelectControl
                            label="ACCOUNT SIZE（口座サイズ）"
                            value={String(selection.accountSize ?? "")}
                            options={sizeOptions}
                            onSelect={(field, value) => onSelect(field, value === "" ? "" : Number(value))}
                            field="accountSize"
                            testId="prop-size-select"
                        />
                        <PropSelectControl
                            label="PHASE（フェーズ）"
                            value={selection.phaseId}
                            options={phaseOptions}
                            onSelect={onSelect}
                            field="phaseId"
                            testId="prop-phase-select"
                        />
                    </>
                ) : (
                    <div className="prop-free-trial-note" data-testid="prop-free-trial-note">
                        公式無料トライアル。購入契約のプログラム・バージョン・サイズ・フェーズはありません。
                    </div>
                )}

                <div className="prop-account-select" data-testid="prop-account-select">
                    <span className="prop-select-control-label">
                        REGISTERED ACCOUNT（登録口座）<small>個別口座を選択（表示のみ）</small>
                    </span>
                    {hasRegisteredAccounts ? (
                        <select
                            className="prop-select-control-input"
                            value={selection.accountId ?? ""}
                            onChange={(event) => onSelect("accountId", event.target.value || null)}
                            data-testid="prop-account-select-input"
                        >
                            <option value="">— 口座を選択 —</option>
                            {accountOptions.map((option) => (
                                <option key={option.value} value={option.value}>{option.label}</option>
                            ))}
                        </select>
                    ) : (
                        <span className="prop-account-association-unavailable" data-testid="prop-account-association-unavailable">
                            {view.accountAssociation?.label ?? "口座関連付けが利用できません"}
                        </span>
                    )}
                </div>
            </div>
        </div>
    );
}

/* =================================================
   Account identity presentation (authority-separated).
================================================= */
function PropAccountIdentityPanel({ identity, selection }) {
    const association = selection?.accountAssociation ?? {};
    const binding = selection?.identityBinding ?? {};
    const shown = (value) => (value === null || value === undefined || value === "" ? "UNAVAILABLE" : String(value));
    return (
        <div className="prop-account-identity" data-testid="prop-account-identity-section">
            <div className="prop-account-identity-header">
                <span className="semantic-card-kicker">Account Identity（口座識別）</span>
                <span className="semantic-badge" data-testid="prop-account-association-status">
                    {association.status ?? "UNKNOWN"}
                </span>
            </div>
            <div className="semantic-metric-grid three-columns" data-testid="prop-account-identity-grid">
                <StatusMetric label="Provider（プロバイダー）" value={shown(identity.providerLabel)} testId="prop-identity-provider" tone="connection" />
                <StatusMetric label="Account Type（口座種別）" value={shown(identity.accountTypeLabel)} testId="prop-identity-account-type" tone="connection" />
                <StatusMetric label="Challenge（チャレンジ）" value={shown(identity.challenge)} testId="prop-identity-challenge" tone="connection" />
                <StatusMetric label="Contract Version（契約バージョン）" value={shown(identity.contractVersion)} testId="prop-identity-contract-version" tone="connection" />
                <StatusMetric label="Account Size（口座サイズ）" value={identity.accountSize === "UNAVAILABLE" ? "UNAVAILABLE" : formatAccountSizeOption(identity.accountSize)} testId="prop-identity-account-size" tone="connection" />
                <StatusMetric label="Phase（フェーズ）" value={shown(identity.phase)} testId="prop-identity-phase" tone="connection" />
                <StatusMetric label="Account ID（口座ID）" value={shown(identity.accountId)} testId="prop-identity-account-id" tone="connection" />
                <StatusMetric label="Connection Status（接続状態）" value={shown(identity.connectionStatus)} testId="prop-identity-connection-status" tone="connection" />
                <StatusMetric
                    label="Identity Binding（識別子照合）"
                    value={binding.identityMatches === true ? "MATCH" : (binding.identityMatches === false ? "MISMATCH" : "UNVERIFIED")}
                    testId="prop-identity-binding"
                    tone="execution"
                />
            </div>
            <small className="semantic-card-note" data-testid="prop-identity-selection-note">
                表示選択と検証済み口座は区別されます。実行口座はこの画面の選択では変更されません。
            </small>
        </div>
    );
}

/* =================================================
   Protection status (read-only consumer boundary).
================================================= */
function PropProtectionStatusPanel({ protection, readPath }) {
    const runtime = protection?.runtime ?? {};
    const account = protection?.accountRuntimeState ?? {};
    const userConfigured = protection?.userConfigured ?? {};
    const summary = protection?.summary ?? { status: "UNKNOWN", label: "UNKNOWN" };
    const shown = (value) => (value === null || value === undefined || value === "" ? "UNKNOWN" : String(value));
    const revision = runtime.protectionConfigRevision;
    return (
        <section className="semantic-card as-card clear" data-testid="prop-protection-section">
            <header className="semantic-card-header">
                <div>
                    <span className="semantic-card-kicker">Protection status（保護状態）</span>
                    <h2>Pre-Breach Protection（事前保護）</h2>
                </div>
                <span className="semantic-badge" data-testid="prop-protection-summary">{summary.label}</span>
            </header>
            <div className="as-authority-grid" data-testid="prop-protection-grid">
                <StatusMetric label="Protection Enabled（保護有効）" value={runtime.protectionEnabled === true ? "ENABLED" : (runtime.protectionEnabled === false ? "DISABLED" : "UNKNOWN")} testId="prop-protection-enabled" tone="execution" />
                <StatusMetric label="Runtime Application（ランタイム適用）" value={shown(runtime.runtimeApplicationStatus)} testId="prop-protection-runtime-application" tone="execution" />
                <StatusMetric label="Configuration Revision（設定リビジョン）" value={revision === null || revision === undefined ? "UNKNOWN" : String(revision)} testId="prop-protection-revision" tone="connection" />
                <StatusMetric label="Data Freshness（データ鮮度）" value={shown(protection?.freshness?.dataFreshness)} testId="prop-protection-freshness" tone="connection" />
            </div>
            <div className="semantic-metric-grid three-columns" data-testid="prop-protection-state-grid">
                <StatusMetric label="Warning Status（警告状態）" value={shown(account.warningStatus)} testId="prop-protection-warning" tone="connection" />
                <StatusMetric label="Entry Block Status（エントリー遮断）" value={shown(account.entryBlockStatus)} testId="prop-protection-entry-block" tone="connection" />
                <StatusMetric label="Position Protection（建玉保護）" value={shown(account.positionProtectionStatus)} testId="prop-protection-position" tone="connection" />
                <StatusMetric label="Stop Reason（停止理由）" value={account.stopReason === null || account.stopReason === undefined ? "NONE" : String(account.stopReason)} testId="prop-protection-stop-reason" tone="connection" />
                <StatusMetric label="Stop Triggered At（停止時刻）" value={account.stopTriggeredAt === null || account.stopTriggeredAt === undefined ? "NONE" : String(account.stopTriggeredAt)} testId="prop-protection-stop-at" tone="connection" />
                <StatusMetric label="Release Condition（解除条件）" value={account.releaseCondition === null || account.releaseCondition === undefined ? "UNKNOWN" : String(account.releaseCondition)} testId="prop-protection-release" tone="connection" />
                <StatusMetric label="Restart Eligibility（再開資格）" value={account.restartEligible === true ? "ELIGIBLE" : (account.restartEligible === false ? "NOT ELIGIBLE" : "UNKNOWN")} testId="prop-protection-restart" tone="connection" />
                <StatusMetric label="Daily Band (stop/warning)" value={userConfigured.daily?.present ? `${shown(userConfigured.daily.stop)} / ${shown(userConfigured.daily.warning)}` : "UNKNOWN"} testId="prop-protection-daily-band" tone="connection" />
                <StatusMetric label="Maximum Band (stop/warning)" value={userConfigured.maximum?.present ? `${shown(userConfigured.maximum.stop)} / ${shown(userConfigured.maximum.warning)}` : "UNKNOWN"} testId="prop-protection-max-band" tone="connection" />
            </div>
            <small className="semantic-card-note" data-testid="prop-protection-note">
                公式契約上限・ユーザー設定保護・ランタイム有効保護・口座実行状態は別々の権威です。
                {" "}この画面に保護設定の書込・STOP・解除・再開操作はありません。
                {readPath ? ` Producer contract: ${readPath}（FF02/本番には未デプロイ）` : ""}
            </small>
        </section>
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
    registeredAccounts = [],
    protectionReadModel = null,
}) {
    const [selectedProviderId, setSelectedProviderId] = useState(providerId);
    const [challengeSelection, setChallengeSelection] = useState(
        () => normalizeChallengeSelection({ providerId: providerId ?? "HYROTRADER", accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL }),
    );
    const [fetchData, setFetchData] = useState(null); // { forProviderId, models }

    const selectedIsFixture = isTestOnlyProvider(selectedProviderId);

    useEffect(() => {
        if (initialStatus || selectedIsFixture) return undefined;
        let active = true;
        Promise.all([fetchHyroSavedSnapshot(), readHyroObservationReadModel()])
            .then(([snapshotResult, observationResult]) => {
                if (!active) return;
                const savedSnapshotModel = snapshotResult?.ok ? snapshotResult.snapshot : null;
                const observationReadModel = observationResult?.ok ? observationResult.readModel : null;
                setFetchData({ forProviderId: selectedProviderId, models: { savedSnapshotModel, observationReadModel } });
            })
            .catch(() => {
                if (active) {
                    setFetchData({ forProviderId: selectedProviderId, models: { savedSnapshotModel: null, observationReadModel: null } });
                }
            });
        return () => { active = false; };
    }, [selectedProviderId, initialStatus, selectedIsFixture]);

    // Fail-closed: data is only "fetched" (and usable) when it corresponds to
    // the currently selected provider. Stale data is never shown as current.
    const fetched = fetchData?.forProviderId === selectedProviderId;
    const models = useMemo(
        () => (fetched ? fetchData.models : { savedSnapshotModel: null, observationReadModel: null }),
        [fetched, fetchData],
    );

    // The page structure is ALWAYS complete. The status is re-projected from
    // the current DISPLAY selection; changing selection never mutates runtime.
    const status = useMemo(() => {
        if (initialStatus) return initialStatus;
        return buildPropAccountStatus({
            providerId: selectedProviderId,
            savedSnapshotModel: models.savedSnapshotModel,
            observationReadModel: models.observationReadModel,
            challengeSelection,
            registeredAccounts,
            protectionReadModel,
        });
    }, [initialStatus, selectedProviderId, models, challengeSelection, registeredAccounts, protectionReadModel]);

    const loading = !initialStatus && !selectedIsFixture && !fetched;

    const providers = [
        ...Object.values(PROP_ACCOUNT_PROVIDERS),
        ...(includeTestProvider ? Object.values(TEST_ONLY_PROP_ACCOUNT_PROVIDERS) : []),
    ];

    const { provider, financial, challenge, position, freshness, provenance, authority, completeness, selection, accountIdentity, protectionStatus } = status;

    const updateSelection = (field, value) => {
        setChallengeSelection((previous) => {
            const next = { ...previous, [field]: value };
            if (field === "accountType" || field === "programId") {
                next.accountId = null;
            }
            return normalizeChallengeSelection(next);
        });
    };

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
                <PropChallengeSelector
                    selection={challengeSelection}
                    status={status}
                    onSelect={updateSelection}
                />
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

                {/* ACCOUNT IDENTITY — extended identity area */}
                <PropAccountIdentityPanel identity={accountIdentity} selection={selection} />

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

            {/* PRE-BREACH PROTECTION STATUS — always rendered */}
            <PropProtectionStatusPanel
                protection={protectionStatus}
                readPath={provider.protectionStatusReadPath ?? null}
            />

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
