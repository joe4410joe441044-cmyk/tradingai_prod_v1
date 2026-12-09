import CurrentPositionCard from "../components/runtime/CurrentPositionCard.jsx";
import LastPositionEventCard from "../components/runtime/LastPositionEventCard.jsx";
import { useState } from "react";
import usePolling from "../hooks/usePolling";
import {
    PROP_ISOLATED_DEMO_ENABLED,
    PROP_ISOLATED_DEMO_PATH,
} from "../features/prop-accounts/propIsolatedDemoFeature.js";
import HyroTrialAccountStatus from "../components/prop-accounts/HyroTrialAccountStatus.jsx";
import PropAccountStatusView from "../components/prop-accounts/PropAccountStatusView.jsx";
import InternalPaperAuthorityStrip from "../components/prop-accounts/InternalPaperAuthorityStrip.jsx";
import { HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW } from "../features/prop-accounts/hyroTrialOperatorFeature.js";
import { useHyroTrialOperator } from "../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { navigateTo } from "../utils/appNavigation.js";
import PaperCapitalControl from "../components/runtime/PaperCapitalControl";
import StatusMetric from "../components/runtime/StatusMetric";
import {
    buildAccountRuntimeProps,
    deriveAccountRuntime,
    derivePositionCards,
    deriveFinancialMetrics,
    deriveLiveContext,
    displayRuntimeValue,
    displayValue,
    fetchBotStatus,
    formatLastUpdate,
    isAvailable,
    positionState,
    resolveAccountView,
} from "../components/runtime/accountRuntimeModel";

/* =================================================
   ACCOUNT STATUS (independent page)

   Read-only account hierarchy driven by a display-only
   ACCOUNT VIEW switch:

     ACCOUNT VIEW [ PAPER ] [ REAL ]   -> display only
     <selected account header>         -> PAPER or REAL
     ACCOUNT FINANCIAL STATUS          -> one common 3x3 card
     CURRENT POSITION                  -> selected view source
     LAST POSITION EVENT               -> selected view source
     ACCOUNT RUNTIME                   -> global runtime
     LIVE CONTEXT                      -> global context
     SET PAPER CAPITAL                 -> explicit paper control

   The switch only changes which already-authoritative
   projection is rendered. It never mutates runtime mode,
   authority or orders, and it never calls a write endpoint.
   Canonical source is GET /api/bot/status.
================================================ */

const PREVIEW_ACCOUNT_STATUS = Object.freeze({
    botState: "STOPPED",
    loopState: "STOPPED",
    executionMode: "PAPER",
    runtimeMode: "PAPER",
    realOrderAllowed: false,
    executionEntryAllowed: false,
    liveOrderEntryAllowed: false,
    executionEnabled: false,
});

const fetchAccountStatus = HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW
    ? async () => ({ data: PREVIEW_ACCOUNT_STATUS, receivedAt: Date.now() })
    : fetchBotStatus;

const displaySyncState = (value) => {
    if (value === true) return "PENDING";
    if (value === false) return "NONE";
    return displayValue(value);
};

const displayBoolean = (value) => {
    if (value === true) return "YES";
    if (value === false) return "NO";
    return "--";
};

const CURRENT_CONTEXT_LABELS = {
    "PAPER MODE — LIVE ACCOUNT INACTIVE": "PAPER MODE（ペーパーモード）— LIVE ACCOUNT INACTIVE（実口座取引停止中）",
    "LIVE MODE — REAL ACCOUNT ACTIVE": "LIVE MODE（LIVE状態）— REAL ACCOUNT ACTIVE（実口座が有効です）",
    "LIVE MODE — REAL EXECUTION NOT ALLOWED": "LIVE MODE（LIVE状態）— REAL EXECUTION NOT ALLOWED（実口座での取引実行は許可されていません）",
    "RUNTIME MODE UNKNOWN": "RUNTIME MODE UNKNOWN（実行モード不明）",
};

const displayCurrentContext = (value) => (
    CURRENT_CONTEXT_LABELS[value] ?? String(value ?? "")
);

/* =================================================
   Financial metric icons — small inline SVGs, no
   external asset, no emoji, no new dependency. The
   visual language mirrors the dashboard cyan icon
   containers. PnL icons inherit the status color.
================================================ */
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

function FinancialIcon({ icon = "equity", tone = "neutral" }) {
    return (
        <span
            className={`as-fin-icon as-fin-icon--${tone}`}
            data-testid={`financial-icon-${icon}`}
        >
            <svg
                viewBox="0 0 24 24"
                width="16"
                height="16"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinecap="round"
                strokeLinejoin="round"
                aria-hidden="true"
            >
                {FINANCIAL_GLYPHS[icon]}
            </svg>
        </span>
    );
}

function FinancialMetricCard({ metric }) {
    const stateClass = metric.state
        ? `as-fin-card-state--${metric.state.toLowerCase()}`
        : "";
    return (
        <div
            className={`as-fin-card as-fin-card--${metric.tone}`}
            data-testid={`financial-${metric.key}`}
        >
            <div className="as-fin-card-head as-fin-card-identity">
                <FinancialIcon icon={metric.icon} tone={metric.tone} />
                <div className="as-fin-card-title">
                    <span className="as-fin-card-label">{metric.label}</span>
                    <span className="as-fin-card-jp">{metric.jpLabel}</span>
                </div>
            </div>
            <div className="as-fin-card-value-cluster">
                <div className="as-fin-card-value">
                    <span
                        className="as-fin-card-number"
                        data-testid={`financial-${metric.key}-value`}
                    >
                        {metric.value ?? "—"}
                    </span>
                    {metric.unit && (
                        <span className="as-fin-card-unit" data-testid={`financial-${metric.key}-unit`}>
                            {metric.unit}
                        </span>
                    )}
                </div>
                {metric.state && (
                    <span
                        className={`as-fin-card-state ${stateClass}`}
                        data-testid={`financial-${metric.key}-state`}
                    >
                        {metric.state}
                    </span>
                )}
            </div>
        </div>
    );
}

/* Compact segmented selector — display only. */
export function AccountViewSwitch({ accountView, onAccountViewChange }) {
    const options = [
        { value: "PAPER", label: "PAPER" },
        { value: "LIVE", label: "REAL" },
        { value: "PROP", label: "PROP" },
    ];
    return (
        <div
            className="as-account-view"
            data-testid="account-view-switch"
            role="group"
            aria-label="Account view（表示口座）"
        >
            <span className="as-account-view-label">ACCOUNT VIEW（表示口座）</span>
            <div className="as-account-view-options">
                {options.map((option) => {
                    const selected = accountView === option.value;
                    return (
                        <button
                            key={option.value}
                            type="button"
                            className={`as-account-view-option${
                                selected ? " as-account-view-option--selected" : ""
                            }`}
                            aria-pressed={selected}
                            data-testid={`account-view-option-${option.value.toLowerCase()}`}
                            onClick={() => onAccountViewChange?.(option.value)}
                        >
                            {option.label}
                        </button>
                    );
                })}
            </div>
        </div>
    );
}

export function AccountStatusView({
    botStatus = {},
    onPaperCapitalApplied,
    detailsExpanded = false,
    onDetailsToggle = () => {},
    accountView,
    onAccountViewChange,
    propDemoEnabled = false,
    onPropDemoOpen = () => {},
}) {
    const props = buildAccountRuntimeProps(botStatus);
    const derived = deriveAccountRuntime(props);
    const liveContext = deriveLiveContext(props, derived);
    const resolvedView = resolveAccountView(derived.normalizedSelectedMode, accountView);
    const isPaperView = resolvedView === "PAPER";
    const financialMetrics = deriveFinancialMetrics(derived, resolvedView);
    const { currentPosition, lastPositionEvent } = derivePositionCards(
        props.accountRuntime,
        resolvedView,
    );

    const {
        realConnected,
        realLoading,
        realStale,
        realSyncStatus,
        resolvedExchangeAuth,
        resolvedExchangeConnection,
        resolvedApiKeyStatus,
        resolvedPermission,
        resolvedAccountType,
        authVerified,
        accountLastSync,
        paperBalance,
        normalizedSelectedMode,
        realAvailableRaw,
        realPositionSummary,
        selectedExchange,
    } = derived;

    const accountIdentity = isPaperView
        ? {
            kicker: "Simulation Account（シミュレーション口座）",
            title: "PAPER ACCOUNT / ペーパー口座",
        }
        : {
            kicker: "Production Account（本番口座）",
            title: "REAL / LIVE ACCOUNT / 実口座",
        };

    const selectedPositionState = positionState(currentPosition);
    const selectedPositionValue = selectedPositionState === "OPEN"
        ? (["LONG", "SHORT"].includes(currentPosition.side) ? `${currentPosition.side} / OPEN` : "OPEN")
        : selectedPositionState;
    const selectedAuthority = isPaperView
        ? "READ ONLY"
        : displayValue(resolvedPermission);

    const runtimeState = {
        runtimeMode: normalizedSelectedMode,
        botState: displayValue(botStatus?.botState),
        positionState: displayRuntimeValue(
            realPositionSummary,
            {
                formatter: (value) => String(value),
                loading: realLoading,
                stale: realStale,
                emptyLabel: "NOT FETCHED",
            },
        ),
        pendingOrder: displaySyncState(
            botStatus?.pendingOrderState?.state
                ?? botStatus?.pendingOrder,
        ),
        realOrders: botStatus?.realOrderAllowed === true ? "ENABLED" : "DISABLED",
        realOrderAllowed: displayBoolean(botStatus?.realOrderAllowed),
        executionEntryAllowed: displayBoolean(botStatus?.executionEntryAllowed),
        liveOrderEntryAllowed: displayBoolean(botStatus?.liveOrderEntryAllowed),
        executionEnabled: displayBoolean(botStatus?.executionEnabled),
        executionMode: displayValue(botStatus?.executionMode),
    };

    const accountAccess = liveContext.accountAccess
        && isAvailable(liveContext.accountAccess)
        ? liveContext.accountAccess
        : resolvedExchangeConnection;
    const realExchange = derived.realAccount?.exchange ?? selectedExchange;

    return (
        <section
            className="account-status-page account-runtime-overview"
            data-testid="account-status-page"
        >
            <header className="as-page-header">
                <div>
                    <span className="as-page-kicker">Read-only account hierarchy（参照専用）</span>
                    <h1>Account Status（アカウント状況）</h1>
                </div>
                <span className="as-page-badge">READ ONLY</span>
            </header>

            <InternalPaperAuthorityStrip botStatus={botStatus} />

            {propDemoEnabled && (
                <aside className="semantic-card as-card clear" data-testid="prop-isolated-demo-link">
                    <strong>PROP隔離デモ（架空データ専用）</strong>
                    <p className="semantic-card-note">通常口座の表示切替には追加されません。runtime・注文・実口座から独立しています。</p>
                    <button onClick={onPropDemoOpen} type="button">隔離デモを開く</button>
                </aside>
            )}

            {/* =================================================
               ACCOUNT VIEW — display-only selector
            ================================================= */}
            <AccountViewSwitch
                accountView={resolvedView}
                onAccountViewChange={onAccountViewChange}
            />

            {/* =================================================
               SELECTED ACCOUNT — header + common financial card
            ================================================= */}
            <article className="semantic-card as-primary-card clear" data-testid="account-view-section">
                <header
                    className="as-account-summary"
                    data-testid="account-view-header"
                    data-view={resolvedView}
                >
                    <div className="as-account-summary-identity">
                        <span className="semantic-card-kicker">{accountIdentity.kicker}</span>
                        <h2>{accountIdentity.title}</h2>
                    </div>
                    <p
                        className="as-account-summary-context"
                        data-testid="account-view-context"
                    >
                        {displayCurrentContext(liveContext.currentContext)}
                    </p>
                    <div className="as-account-summary-position">
                        <span>POSITION（ポジション）</span>
                        <strong data-testid="selected-account-position">{selectedPositionValue}</strong>
                    </div>
                    <span className="as-account-summary-authority" data-testid="selected-account-authority">
                        {selectedAuthority}
                    </span>
                </header>

                {/*
                   ACCOUNT FINANCIAL STATUS — 5px SILVER raised metallic frame.
                   ONE common card driven by accountView. Authoritative fields
                   only. Missing or ambiguous metrics surface as UNAVAILABLE
                   (never a fake zero).
                */}
                <section
                    className="as-financial-frame"
                    data-testid="account-financial-status"
                    data-view={resolvedView}
                >
                    <header className="as-financial-frame-header">
                        <div className="as-financial-frame-title">
                            <span className="as-financial-kicker">Account Financial Status</span>
                        </div>
                        {!isPaperView && (
                            <button
                                type="button"
                                className="as-details-toggle"
                                data-testid="account-details-toggle"
                                aria-expanded={detailsExpanded}
                                aria-controls="account-financial-details"
                                onClick={onDetailsToggle}
                            >
                                DETAILS {detailsExpanded ? "▲" : "▼"}
                            </button>
                        )}
                    </header>

                    <div className="as-financial-grid" data-testid="financial-metric-grid">
                        {financialMetrics.map((metric) => (
                            <FinancialMetricCard key={metric.key} metric={metric} />
                        ))}
                    </div>

                    {!isPaperView && (
                        <div
                            id="account-financial-details"
                            className={`as-financial-details${
                                detailsExpanded ? " as-financial-details--open" : ""
                            }`}
                            data-testid="account-financial-details"
                        >
                            <div className="as-primary-details" data-testid="real-account-details">
                                <StatusMetric
                                    label="Exchange（取引所）"
                                    value={displayValue(realExchange)}
                                    testId="real-exchange"
                                    tone="connection"
                                />
                                <StatusMetric
                                    label="Connection（接続）"
                                    value={displayValue(resolvedExchangeConnection)}
                                    testId="real-connection"
                                    tone={realConnected ? "safe" : "connection"}
                                />
                                <StatusMetric
                                    label="Authentication（取引所認証）"
                                    value={displayValue(resolvedExchangeAuth)}
                                    testId="real-auth"
                                    tone={authVerified ? "safe" : "connection"}
                                />
                                <StatusMetric
                                    label="API Key（APIキー）"
                                    value={displayValue(resolvedApiKeyStatus)}
                                    testId="real-api-key"
                                    tone={authVerified ? "safe" : "connection"}
                                />
                                <StatusMetric
                                    label="Permission（権限）"
                                    value={displayValue(resolvedPermission)}
                                    testId="real-permission"
                                    tone={realConnected ? "safe" : "connection"}
                                />
                                <StatusMetric
                                    label="Account Type（口座種別）"
                                    value={displayValue(resolvedAccountType)}
                                    testId="real-account-type"
                                    tone="connection"
                                />
                                <StatusMetric
                                    label="Sync Status（同期状態）"
                                    value={realSyncStatus}
                                    testId="real-sync-status"
                                    tone={realConnected ? "safe" : "warning"}
                                />
                                <StatusMetric
                                    label="Last Sync（最終同期）"
                                    value={realConnected
                                        ? displayValue(accountLastSync, formatLastUpdate)
                                        : "--"
                                    }
                                    testId="real-last-sync"
                                    tone="connection"
                                />
                            </div>
                        </div>
                    )}
                </section>
            </article>

            <CurrentPositionCard position={currentPosition} />
            <LastPositionEventCard position={lastPositionEvent} />

            {/* ACCOUNT RUNTIME + LIVE CONTEXT — global, never switch with view */}

            <div className="as-secondary-grid">
                <article className="semantic-card as-card clear" data-testid="account-runtime-section">
                    <header className="semantic-card-header">
                        <div>
                            <span className="semantic-card-kicker">Runtime state（実行状態）</span>
                            <h2>Account Runtime（アカウント実行状態）</h2>
                        </div>
                        <span className="semantic-badge">RUNTIME</span>
                    </header>

                    <div className="semantic-metric-grid three-columns" data-testid="runtime-state-grid">
                        <StatusMetric
                            label="Runtime Mode（実行モード）"
                            value={runtimeState.runtimeMode}
                            testId="runtime-mode"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Bot State（ボット状態）"
                            value={runtimeState.botState}
                            testId="runtime-bot-state"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Position State（ポジション状態）"
                            value={runtimeState.positionState}
                            testId="runtime-position-state"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Pending Order（保留注文）"
                            value={runtimeState.pendingOrder}
                            testId="runtime-pending-order"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Real Orders（実注文）"
                            value={runtimeState.realOrders}
                            testId="runtime-real-orders"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Execution Mode（実行方式）"
                            value={runtimeState.executionMode}
                            testId="runtime-execution-mode"
                            tone="execution"
                        />
                    </div>

                    <div className="as-authority-grid" data-testid="execution-authority-grid">
                        <StatusMetric
                            label="Real Order Allowed（実注文許可）"
                            value={runtimeState.realOrderAllowed}
                            testId="authority-real-order-allowed"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Execution Entry（注文実行許可）"
                            value={runtimeState.executionEntryAllowed}
                            testId="authority-execution-entry"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Live Order Entry（LIVE注文許可）"
                            value={runtimeState.liveOrderEntryAllowed}
                            testId="authority-live-order-entry"
                            tone="execution"
                        />
                        <StatusMetric
                            label="Execution Enabled（実行有効状態）"
                            value={runtimeState.executionEnabled}
                            testId="authority-execution-enabled"
                            tone="execution"
                        />
                    </div>

                    <p className="semantic-card-note">
                        Execution authority is read-only. This page does not operate the trading system.
                        {" "}（実行権限は参照専用です。この画面から取引システムを操作することはありません。）
                    </p>
                </article>

                <article className="semantic-card as-card clear" data-testid="live-context-section">
                    <header className="semantic-card-header">
                        <div>
                            <span className="semantic-card-kicker">Current relationship（現在の関係）</span>
                            <h2>Live Context（LIVE状態）</h2>
                        </div>
                        <span className="semantic-badge">CONTEXT</span>
                    </header>

                    <div className="semantic-metric-grid three-columns" data-testid="live-context-grid">
                        <StatusMetric
                            label="Current Mode（現在モード）"
                            value={liveContext.currentMode}
                            testId="live-context-mode"
                            tone="connection"
                        />
                        <StatusMetric
                            label="Account Access（口座アクセス）"
                            value={displayValue(accountAccess)}
                            testId="live-context-access"
                            tone="connection"
                        />
                        <StatusMetric
                            label="LIVE Execution（LIVE実行）"
                            value={liveContext.liveExecution}
                            testId="live-context-execution"
                            tone="connection"
                        />
                        <StatusMetric
                            label="Data Freshness（データ鮮度）"
                            value={liveContext.dataFreshness}
                            testId="live-context-freshness"
                            tone="connection"
                        />
                        <StatusMetric
                            label="Current Context（現在状況）"
                            value={displayCurrentContext(liveContext.currentContext)}
                            testId="live-context-message"
                            tone="connection"
                        />
                    </div>

                    <p className="semantic-card-note">
                        Freshness sourced from the Real Account canonical state (stale / sync / connection).
                        {" "}（データ鮮度は実口座のCanonical状態［stale / sync / connection］を参照しています。）
                    </p>
                </article>
            </div>

            {/* =================================================
               PAPER CAPITAL SETTINGS — explicit paper control,
               available regardless of ACCOUNT VIEW.
            ================================================= */}
            <article className="semantic-card as-card clear" data-testid="paper-capital-section">
                <header className="semantic-card-header">
                    <div>
                        <span className="semantic-card-kicker">Paper configuration（ペーパー設定）</span>
                        <h2>SET PAPER CAPITAL / ペーパー資金設定</h2>
                    </div>
                    <span className="semantic-badge">PAPER_CAPITAL</span>
                </header>

                <PaperCapitalControl
                    paperBalance={paperBalance}
                    realAvailableRaw={realAvailableRaw}
                    realConnected={realConnected}
                    realLoading={realLoading}
                    realStale={realStale}
                    onPaperCapitalApplied={onPaperCapitalApplied}
                />

                <p className="semantic-card-note">
                    Separate PAPER configuration control. It resets simulation capital only and never
                    affects the Real Account.
                    {" "}（ペーパー専用の設定です。模擬資金のみをリセットし、実口座には影響しません。）
                </p>
            </article>
        </section>
    );
}

export default function AccountStatusPage() {
    const hyroTrial = useHyroTrialOperator();
    const { data } = usePolling(fetchAccountStatus, 5000);
    const botStatus = data?.data;
    const [detailsExpanded, setDetailsExpanded] = useState(false);
    const [manualAccountView, setManualAccountView] = useState(null);

    // ACCOUNT STATUS is the canonical PROP account registry / management centre.
    // The isolated sample surface is retained only in the development preview.
    const propRegistryMode = manualAccountView === "PROP"
        || (hyroTrial.enabled && hyroTrial.accountMode === "HYRO");

    if (propRegistryMode) {
        const preview = HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW;
        return (
            <section className="account-status-page account-runtime-overview" data-testid="account-status-page">
                <header className="as-page-header">
                    <div>
                        <span className="as-page-kicker">
                            {preview ? "SAMPLE / SIMULATION" : "ACCOUNT REGISTRY · 正式口座管理"}
                        </span>
                        <h1>Account Status（アカウント状況）</h1>
                    </div>
                    <span className="as-page-badge">{preview ? "SAMPLE" : "READ ONLY VIEW"}</span>
                </header>
                {preview ? (
                    <HyroTrialAccountStatus />
                ) : (
                    <>
                        <AccountViewSwitch accountView="PROP" onAccountViewChange={setManualAccountView} />
                        <PropAccountStatusView
                            accountManagement={{ isolatedPreview: false }}
                        />
                    </>
                )}
            </section>
        );
    }

    const refreshBotStatus = async () => {
        const snapshot = await fetchAccountStatus();
        return snapshot.data;
    };

    return (
        <AccountStatusView
            botStatus={botStatus}
            onPaperCapitalApplied={refreshBotStatus}
            detailsExpanded={detailsExpanded}
            onDetailsToggle={() => setDetailsExpanded((expanded) => !expanded)}
            accountView={manualAccountView}
            onAccountViewChange={setManualAccountView}
            propDemoEnabled={PROP_ISOLATED_DEMO_ENABLED}
            onPropDemoOpen={() => navigateTo(PROP_ISOLATED_DEMO_PATH)}
        />
    );
}
