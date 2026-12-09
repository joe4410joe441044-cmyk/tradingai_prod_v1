import { navigateTo } from "../../utils/appNavigation.js";
import {
    blockingReasonLabel,
    executionEligibilityLabel,
    selectedSymbolLabel,
    selectionStatusLabel,
} from "../../features/market-selection/providerMarketSelection.js";

const shown = (value, fallback = "UNAVAILABLE") => (
    value === null || value === undefined || value === "" ? fallback : String(value)
);

export default function ProviderMarketSelectionSummary({
    mode = "NORMAL",
    accountContextLabel = null,
    providerLabel = null,
    status = null,
    loading = false,
    unavailable = false,
    error = null,
    historical = false,
    navigationHref = "/market-intelligence",
}) {
    const noData = unavailable && !status;
    const statusLabel = loading
        ? "LOADING"
        : noData ? "UNAVAILABLE" : selectionStatusLabel(status);
    const symbolLabel = loading || noData
        ? "UNAVAILABLE" : selectedSymbolLabel(status);
    const eligibilityLabel = loading || noData
        ? "UNAVAILABLE" : executionEligibilityLabel(status);
    const reasonLabel = loading
        ? "WAITING_FOR_READ_MODEL"
        : noData ? shown(error, "READ_MODEL_UNAVAILABLE") : blockingReasonLabel(status);
    const contextLabel = accountContextLabel
        || (mode === "PROP" ? "PROP / HyroTrader" : "NORMAL / KuCoin");

    return (
        <section className="market-selection-summary" data-testid="market-selection-summary">
            <header>
                <div>
                    <span>MARKET SELECTION / 市場選択</span>
                    <h3>{historical ? "HISTORICAL SELECTION SUMMARY / 履歴選定サマリー" : "PROVIDER-AWARE SELECTION SUMMARY"}</h3>
                </div>
                <span className="market-selection-summary__context" data-testid="market-selection-summary-context">
                    {contextLabel}
                </span>
            </header>

            {unavailable && !loading && (
                <p className="market-selection-summary__notice" role="status" data-testid="market-selection-summary-unavailable">
                    SAVED SNAPSHOT UNAVAILABLE — {shown(error, "HYRO_SNAPSHOT_UNAVAILABLE")}. No live fallback is performed.
                </p>
            )}

            <dl className="market-selection-summary__grid">
                <div><dt>PROVIDER</dt><dd data-testid="market-selection-summary-provider">{shown(providerLabel || (mode === "PROP" ? "HyroTrader" : "KuCoin"))}</dd></div>
                <div><dt>SELECTION STATUS</dt><dd data-testid="market-selection-summary-status">{statusLabel}</dd></div>
                <div><dt>SELECTED SYMBOL</dt><dd data-testid="market-selection-summary-symbol">{symbolLabel}</dd></div>
                <div><dt>EXECUTION ELIGIBILITY</dt><dd data-testid="market-selection-summary-eligibility">{eligibilityLabel}</dd></div>
                <div><dt>BLOCKING REASON</dt><dd data-testid="market-selection-summary-reason">{reasonLabel}</dd></div>
            </dl>

            <p className="market-selection-summary__note">
                {historical
                    ? "Historical saved observation only. Not current capital, not runtime readiness, and never execution authority."
                    : "Read-only provider-scoped summary. START / READINESS authority is unchanged."}
            </p>

            <a className="market-selection-summary__link" data-testid="market-selection-summary-link" href={navigationHref} onClick={(event) => {
                    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                    event.preventDefault();
                    navigateTo(navigationHref);
                }}>
                MARKET INTELLIGENCE →
            </a>
        </section>
    );
}
