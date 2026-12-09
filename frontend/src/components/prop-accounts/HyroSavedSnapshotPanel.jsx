import { navigateTo } from "../../utils/appNavigation.js";
import { useEffect, useState } from "react";

import { fetchHyroSavedSnapshot } from "../../features/prop-accounts/hyroSavedSnapshotApi.js";
import {
    buildHyroSavedSnapshotModel,
    formatSnapshotValue,
} from "../../features/prop-accounts/hyroSavedSnapshot.js";
import "./prop-accounts.css";

const shown = (value) => (value === null || value === undefined || value === "" ? "未確認" : String(value));

// The saved snapshot is a historical observation. Display the elapsed age
// from the preserved observation timestamp against the current clock, not a
// frozen capture-time age. The backend freshness classification is unchanged.
const ageLabel = (observedAtUtc, freshness) => {
    const observed = Date.parse(observedAtUtc);
    const seconds = Number.isFinite(observed)
        ? Math.max(0, Math.floor((Date.now() - observed) / 1000))
        : (Number.isInteger(freshness?.ageSeconds) ? freshness.ageSeconds : null);
    if (seconds === null) return "未確認";
    if (seconds < 60) return `${seconds}秒前の保存値`;
    if (seconds < 3600) return `${Math.floor(seconds / 60)}分前の保存値`;
    if (seconds < 86400) return `${Math.floor(seconds / 3600)}時間前の保存値`;
    return `${Math.floor(seconds / 86400)}日前の保存値`;
};

const SnapshotBadge = () => (
    <span className="hyro-snapshot-badge" data-testid="hyro-snapshot-not-live">
        SAVED_SNAPSHOT · NOT LIVE / 履歴
    </span>
);

function SnapshotDefinition({ label, value, testId }) {
    return (
        <div>
            <dt>{label}</dt>
            <dd data-testid={testId}>{shown(value)}</dd>
        </div>
    );
}

export default function HyroSavedSnapshotPanel({ client = fetchHyroSavedSnapshot, initialSnapshot = null }) {
    const [state, setState] = useState(() => {
        if (initialSnapshot) {
            const model = buildHyroSavedSnapshotModel(initialSnapshot);
            return model.availability === "AVAILABLE"
                ? { status: "READY", snapshot: model, error: null }
                : { status: "UNAVAILABLE", snapshot: null, error: model.reason };
        }
        return { status: "LOADING", snapshot: null, error: null };
    });

    useEffect(() => {
        if (initialSnapshot) return undefined;
        let active = true;
        const controller = typeof AbortController === "function" ? new AbortController() : null;
        Promise.resolve()
            .then(() => client({ signal: controller?.signal }))
            .then((result) => {
                if (!active) return;
                if (result?.ok && result.snapshot) {
                    setState({ status: "READY", snapshot: result.snapshot, error: null });
                } else {
                    setState({
                        status: "UNAVAILABLE",
                        snapshot: null,
                        error: result?.code || "HYRO_SNAPSHOT_UNAVAILABLE",
                    });
                }
            })
            .catch(() => {
                if (active) setState({ status: "UNAVAILABLE", snapshot: null, error: "HYRO_SNAPSHOT_UNAVAILABLE" });
            });
        return () => {
            active = false;
            controller?.abort();
        };
    }, [client, initialSnapshot]);

    if (state.status === "LOADING") {
        return (
            <section className="hyro-trial-section hyro-saved-snapshot" data-testid="hyro-saved-snapshot">
                <header><span>S</span><h3>SAVED SNAPSHOT / 保存済みスナップショット</h3></header>
                <p className="hyro-trial-warning">読み込み中…</p>
            </section>
        );
    }

    if (state.status !== "READY") {
        return (
            <section className="hyro-trial-section hyro-saved-snapshot" data-testid="hyro-saved-snapshot">
                <header><span>S</span><h3>SAVED SNAPSHOT / 保存済みスナップショット</h3></header>
                <p className="hyro-trial-warning" role="status" data-testid="hyro-snapshot-unavailable">
                    SAVED SNAPSHOT UNAVAILABLE — {shown(state.error)}
                </p>
                <small>認証済みオペレーター向けの読み取り専用プロジェクションが必要です。ライブHyro照会へ自動代替しません。</small>
            </section>
        );
    }

    const snapshot = state.snapshot;
    const selection = snapshot.marketSelection;

    return (
        <section className="hyro-trial-section hyro-saved-snapshot" data-testid="hyro-saved-snapshot">
            <header>
                <span>S</span>
                <h3>SAVED SNAPSHOT / 保存済みスナップショット</h3>
                <SnapshotBadge />
            </header>
            <p className="hyro-trial-warning">
                保存済みの読み取り専用観測です。現在のライブ口座状態ではありません。注文権限・実行権限はありません。
            </p>

            <dl className="hyro-trial-definition-grid" data-testid="hyro-snapshot-provenance">
                <SnapshotDefinition label="DATA SOURCE" value={snapshot.dataSource} testId="hyro-snapshot-data-source" />
                <SnapshotDefinition label="PROVIDER" value={snapshot.providerLabel} testId="hyro-snapshot-provider" />
                <SnapshotDefinition label="OBSERVED AT (UTC)" value={snapshot.observedAtUtc} testId="hyro-snapshot-observed-at" />
                <SnapshotDefinition label="FRESHNESS" value={`${snapshot.freshness.status} / ${ageLabel(snapshot.observedAtUtc, snapshot.freshness)}`} testId="hyro-snapshot-freshness" />
                <SnapshotDefinition label="ACCOUNT TYPE" value={snapshot.accountContext.accountType} testId="hyro-snapshot-account-type" />
                <SnapshotDefinition label="ACCOUNT SCOPE" value={snapshot.accountContext.accountScope} />
                <SnapshotDefinition label="PROP PROGRAM" value={snapshot.accountContext.propProgram} />
                <SnapshotDefinition label="PROP PHASE" value={snapshot.accountContext.propPhase} />
                <SnapshotDefinition label="CHALLENGE STATUS" value={snapshot.accountContext.challengeStatus} />
                <SnapshotDefinition label="STAGE TYPE" value={snapshot.accountContext.stageType} />
                <SnapshotDefinition label="EXECUTION VENUE" value={snapshot.accountContext.executionVenue} />
                <SnapshotDefinition label="IDENTITY VERIFIED" value={snapshot.accountContext.identityVerified ? "YES" : "NO"} />
            </dl>
            <small className="hyro-snapshot-age-note" data-testid="hyro-snapshot-age-source">
                経過時間は観測時刻（OBSERVED AT）から算出しています。バックエンドの鮮度区分は変更しません。
            </small>

            <div className="hyro-trial-status-grid" data-testid="hyro-snapshot-metrics">
                <div><span>EQUITY（保存値）</span><strong data-testid="hyro-snapshot-equity">{formatSnapshotValue(snapshot.stageMetrics.equity)}</strong></div>
                <div><span>CURRENT LOSS（保存値）</span><strong data-testid="hyro-snapshot-current-loss">{formatSnapshotValue(snapshot.stageMetrics.currentLoss)}</strong></div>
                <div><span>VIOLATIONS</span><strong>{shown(snapshot.stageMetrics.violations)}</strong></div>
                <div><span>POSITIONS</span><strong>{shown(snapshot.stageMetrics.positionsCount)}</strong></div>
                <div><span>NORMAL OPEN ORDERS</span><strong>{shown(snapshot.stageMetrics.openOrdersCount)}</strong></div>
                <div><span>CONDITIONAL OPEN ORDERS</span><strong data-testid="hyro-snapshot-conditional-orders">{snapshot.completeness.conditionalOpenOrders}</strong></div>
            </div>
            <small>保存されたEquity・損失額は実行可能資金の権威ではありません。通貨・単位は取得元定義（{snapshot.stageMetrics.equity.currencyAuthority}）に従います。</small>

            {/* Compact historical selection summary — the only selection detail kept visible. */}
            <section className="hyro-trial-rules" data-testid="hyro-snapshot-market-selection-summary">
                <h3>MARKET SELECTION SUMMARY / 市場選択サマリー（履歴）</h3>
                <dl className="hyro-trial-definition-grid">
                    <div><dt>PROVIDER</dt><dd data-testid="hyro-snapshot-selection-provider">{snapshot.providerLabel}</dd></div>
                    <div><dt>SELECTION STATUS</dt><dd data-testid="hyro-snapshot-selection-status">{selection.status}</dd></div>
                    <div><dt>SELECTED SYMBOL</dt><dd data-testid="hyro-snapshot-selection-symbol">NO_EXECUTABLE_SYMBOL</dd></div>
                    <div><dt>EXECUTION ELIGIBILITY</dt><dd data-testid="hyro-snapshot-selection-eligibility">{selection.executionAuthority === "NONE" ? "NOT_EXECUTABLE" : selection.executionAuthority}</dd></div>
                    <div><dt>EXECUTION AUTHORITY</dt><dd>NONE</dd></div>
                    <div><dt>BLOCKING REASON</dt><dd data-testid="hyro-snapshot-selection-reason">{selection.reasons[0] || "NONE REPORTED"}</dd></div>
                </dl>
                <p>
                    履歴スナップショットの選定証跡です。現在の資金・実行権限ではありません。
                    共通のProvider-Aware市場選択は MARKET INTELLIGENCE で確認してください。
                </p>
                <a className="operation-prep-link" data-testid="hyro-snapshot-market-intelligence-link" href="/market-intelligence" onClick={(event) => {
                    if (event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
                    event.preventDefault();
                    navigateTo("/market-intelligence");
                }}>
                    MARKET INTELLIGENCE →
                </a>
            </section>

            {/* Critical safety information stays visible even when evidence is collapsed. */}
            <div className="hyro-trial-runtime" data-testid="hyro-snapshot-safety">
                <strong>ORDER AUTHORITY {selection.orderAuthority ? "PRESENT" : "NONE"}</strong>
                <span>EXECUTION AUTHORITY: {selection.executionAuthority}</span>
                <span>SELECTED SYMBOL: {selection.selectedSymbol === null ? "NO_EXECUTABLE_SYMBOL" : selection.selectedSymbol}</span>
                <span>MM ENTRY: {selection.mmEntryLocked ? "LOCKED" : "UNKNOWN"}</span>
                <span>REQUIRES EXECUTION-TIME REVALIDATION</span>
            </div>

            <details className="hyro-details" data-testid="hyro-snapshot-completeness-details">
                <summary>COMPLETENESS &amp; EVIDENCE / 取得完全性・証跡</summary>
                <section className="hyro-trial-rules" data-testid="hyro-snapshot-completeness">
                    <dl className="hyro-trial-definition-grid">
                        <div><dt>POSITIONS</dt><dd>{snapshot.completeness.positions}</dd></div>
                        <div><dt>OPEN ORDERS</dt><dd>{snapshot.completeness.openOrders}</dd></div>
                        <div><dt>CONDITIONAL OPEN ORDERS</dt><dd>{snapshot.completeness.conditionalOpenOrders}</dd></div>
                        <div><dt>UNIVERSE</dt><dd>{snapshot.completeness.universe}</dd></div>
                        <div><dt>ACCOUNT INSTRUMENT AUTHORITY</dt><dd>{snapshot.completeness.accountInstrumentAuthority}</dd></div>
                        <div><dt>PROP RULE AUTHORITY</dt><dd>{snapshot.completeness.propRuleAuthority}</dd></div>
                        <div><dt>MARKET DATA AUTHORITY</dt><dd>{snapshot.completeness.marketDataAuthority}</dd></div>
                        <div><dt>INSTRUMENT METADATA AUTHORITY</dt><dd>{snapshot.completeness.instrumentMetadataAuthority}</dd></div>
                        <div><dt>SNAPSHOT SHA256</dt><dd data-testid="hyro-snapshot-sha256">{shown(snapshot.snapshotSha256)}</dd></div>
                    </dl>
                    {snapshot.unavailableFields.length > 0 && (
                        <p data-testid="hyro-snapshot-unavailable-fields">
                            未確認・未取得: {snapshot.unavailableFields.join(" · ")}
                        </p>
                    )}
                </section>
            </details>

            <details className="hyro-details" data-testid="hyro-snapshot-codes-details">
                <summary>SELECTION REASON CODES / 選定理由コード</summary>
                <ul className="hyro-trial-block-reasons" data-testid="hyro-snapshot-selection-codes">
                    <li>UNIVERSE_COMPLETENESS={selection.universeCompleteness}</li>
                    <li>ACCOUNT_INSTRUMENT_AUTHORITY_{selection.accountInstrumentAuthority}</li>
                    <li>PROP_RULE_AUTHORITY_{selection.propRuleAuthority}</li>
                    <li>MARKET_DATA_SOURCE_{selection.marketDataAvailable ? "AVAILABLE" : "UNAVAILABLE"}</li>
                    <li>LIQUIDITY_{selection.liquidityStatus}</li>
                    <li>{selection.mmEntryLocked ? "MM_ENTRY_LOCKED" : "MM_ENTRY_STATE_UNKNOWN"}</li>
                    <li>{selection.status}</li>
                </ul>
            </details>
        </section>
    );
}
