import { useCallback, useEffect, useState } from "react";

import {
    HYRO_OBSERVATION_READ_MODEL_PATH,
    readHyroObservationReadModel,
} from "../../features/prop-accounts/hyroObservationReadApi.js";
import { buildHyroObservationView } from "../../features/prop-accounts/hyroObservationViewModel.js";
import "./prop-accounts.css";

const initialState = Object.freeze({ state: "LOADING", model: null, error: null });

export default function HyroObservationSnapshotPanel() {
    const [snapshot, setSnapshot] = useState(initialState);

    const reload = useCallback(async () => {
        setSnapshot((current) => ({ ...current, state: "LOADING", error: null }));
        const result = await readHyroObservationReadModel();
        if (result.ok) {
            setSnapshot({ state: "READY", model: result.readModel, error: null });
            return;
        }
        setSnapshot({ state: "FAILED", model: null, error: result.code });
    }, []);

    useEffect(() => {
        const controller = new AbortController();
        void (async () => {
            const result = await readHyroObservationReadModel({ signal: controller.signal });
            if (controller.signal.aborted) return;
            if (result.ok) {
                setSnapshot({ state: "READY", model: result.readModel, error: null });
                return;
            }
            setSnapshot({ state: "FAILED", model: null, error: result.code });
        })();
        return () => controller.abort();
    }, []);

    const view = buildHyroObservationView(snapshot.model);
    const busy = snapshot.state === "LOADING";

    return (
        <section
            className="hyro-observation"
            data-testid="hyro-observation-panel"
            aria-label="Hyro 観測スナップショット（閲覧専用）"
        >
            <header className="hyro-observation__header">
                <div>
                    <span className="hyro-observation__badge">閲覧専用 / 取得済みスナップショット</span>
                    <h3>HyroTrader 観測スナップショット</h3>
                    <p className="hyro-observation__disclaimer">
                        過去に取得した公式読み取りです。現在の残高・FLAT・注文適格性として扱いません。
                        ここから注文・取消・決済・BOT操作・MCP再照会は行いません。
                    </p>
                </div>
                <div className="hyro-observation__actions">
                    <button
                        disabled={busy}
                        onClick={() => reload()}
                        type="button"
                    >
                        {busy ? "読込中…" : "保存済み表示を再読込"}
                    </button>
                    <small>保存済みsnapshotの再読取（MCP最新取得ではありません）</small>
                </div>
            </header>

            {snapshot.state === "FAILED" && (
                <p className="hyro-observation__error" role="alert" data-testid="hyro-observation-error">
                    保存済みスナップショットを読み取れませんでした（{snapshot.error}）。UNKNOWNを0やPASSへ置換しません。
                </p>
            )}

            {view && (
                <>
                    <div
                        className={`hyro-observation__freshness ${view.freshness === "STALE" ? "is-stale" : "is-fresh"}`}
                        data-testid="hyro-observation-freshness"
                    >
                        <strong>{view.badge}</strong>
                        <span>取得日時: {view.observedAtText}</span>
                        <span>経過: {view.ageText}</span>
                        <span>{view.freshnessText}</span>
                        <span>notLiveObservation: {view.notLiveObservation ? "true" : "false"}</span>
                        <span>{view.sourceLine}</span>
                    </div>

                    <div className="hyro-observation__grid">
                        <article className="hyro-observation__card" data-testid="hyro-observation-target">
                            <h4>対象（観測時点）</h4>
                            <dl className="hyro-trial-definition-grid">
                                <div><dt>Provider</dt><dd>{view.target.provider}</dd></div>
                                <div><dt>Execution venue</dt><dd>{view.target.executionVenue}</dd></div>
                                <div><dt>Account scope</dt><dd>{view.target.accountScope}</dd></div>
                                <div><dt>Stage</dt><dd>{view.target.stagePresent} / {view.target.stageType}</dd></div>
                                <div><dt>Identity verified</dt><dd>{view.target.identityVerified}</dd></div>
                                <div><dt>Opaque binding</dt><dd>{view.target.opaqueKey}</dd></div>
                            </dl>
                        </article>

                        <article className="hyro-observation__card" data-testid="hyro-observation-account">
                            <h4>口座（観測時点の値）</h4>
                            <div className="hyro-observation__metrics">
                                <div><span>Equity</span><strong>{view.account.equityText}</strong></div>
                                <div><span>Current loss</span><strong>{view.account.lossText}</strong></div>
                                <div><span>Violations</span><strong>{view.account.violationText}</strong></div>
                                <div><span>Positions</span><strong>{view.account.positionCountText}</strong></div>
                                <div><span>Open orders</span><strong>{view.account.openOrderCountText}</strong></div>
                            </div>
                            <dl className="hyro-trial-definition-grid">
                                <div><dt>Positions</dt><dd>{view.account.positionsState}</dd></div>
                                <div><dt>Open orders</dt><dd>{view.account.openOrdersState}</dd></div>
                                <div><dt>Conditional orders</dt><dd>{view.account.conditionalOrdersState}</dd></div>
                                <div><dt>FLAT claim</dt><dd>{view.account.flatClaim}</dd></div>
                            </dl>
                            {view.account.conditionalOrdersUnconfirmed && (
                                <p className="hyro-observation__warn">
                                    条件注文は未取得です。0件と断定しません。
                                </p>
                            )}
                        </article>

                        <article className="hyro-observation__card" data-testid="hyro-observation-universe">
                            <h4>Universe 範囲</h4>
                            <dl className="hyro-trial-definition-grid">
                                <div><dt>Provider scope</dt><dd>{view.universe.providerScope.label}</dd></div>
                                <div><dt>Provider symbols</dt><dd>{view.universe.providerScope.symbolsText}</dd></div>
                                <div><dt>Registered scope</dt><dd>{view.universe.registeredScope.label}</dd></div>
                                <div><dt>Registered symbols</dt><dd>{view.universe.registeredScope.symbolsText}</dd></div>
                                <div><dt>BTCUSDT in provider list</dt><dd>{view.universe.btcPresentInProviderList ? "あり" : "確認できず"}</dd></div>
                                <div><dt>BTCUSDT in registered list</dt><dd>{view.universe.btcPresentInRegisteredList ? "あり" : "確認できず"}</dd></div>
                            </dl>
                            <p className="hyro-observation__note">
                                {view.universe.scopeNote}
                                {view.universe.accountEligibilityIsNotListing && " / 掲載は取引適格性ではありません。"}
                            </p>
                        </article>

                        <article className="hyro-observation__card" data-testid="hyro-observation-instrument">
                            <h4>契約条件（restricted scope）</h4>
                            {view.universe.instruments.length === 0 && (
                                <p className="hyro-observation__note">取得できた契約はありません（UNKNOWN）。</p>
                            )}
                            {view.universe.instruments.map((instrument) => (
                                <dl className="hyro-trial-definition-grid" key={instrument.symbol}>
                                    <div><dt>Symbol</dt><dd>{instrument.symbol}</dd></div>
                                    <div><dt>Contract type</dt><dd>{instrument.contractType}</dd></div>
                                    <div><dt>Venue</dt><dd>{instrument.venue}</dd></div>
                                    <div><dt>Qty step</dt><dd>{instrument.qtyStep}</dd></div>
                                    <div><dt>Min / Max qty</dt><dd>{instrument.minQty} / {instrument.maxQty}</dd></div>
                                    <div><dt>Tick size</dt><dd>{instrument.tickSize}</dd></div>
                                    <div><dt>Min notional</dt><dd>{instrument.minNotional}</dd></div>
                                    <div><dt>Category</dt><dd>{instrument.category}</dd></div>
                                    <div><dt>Qty unit</dt><dd>{instrument.qtyUnit}</dd></div>
                                    <div><dt>Contract multiplier</dt><dd>{instrument.contractMultiplier}</dd></div>
                                    <div><dt>Max leverage</dt><dd>{instrument.maxLeverage}</dd></div>
                                    <div><dt>Taker fee</dt><dd>{instrument.takerFee}</dd></div>
                                </dl>
                            ))}
                        </article>

                        <article className="hyro-observation__card" data-testid="hyro-observation-market-data">
                            <h4>市場データ / FF / 自動運転</h4>
                            <dl className="hyro-trial-definition-grid">
                                <div><dt>Data venue</dt><dd>{view.marketData.dataVenue}</dd></div>
                                <div><dt>Execution venue</dt><dd>{view.marketData.executionVenue}</dd></div>
                                <div><dt>Live eligibility</dt><dd>{view.marketData.liveEligibility}</dd></div>
                                <div><dt>Live market feed</dt><dd>{view.marketData.liveFeedText}</dd></div>
                                <div><dt>Producers</dt><dd>{view.marketData.producerKinds}</dd></div>
                                <div><dt>Snapshot taken</dt><dd>{view.marketData.snapshotTaken ? "あり" : "なし"}</dd></div>
                                <div><dt>FF contract</dt><dd>{view.ffContract.label}</dd></div>
                                <div><dt>FF at observation</dt><dd>{view.ffContract.atObservation}</dd></div>
                                <div><dt>FF orderAuthority</dt><dd>false</dd></div>
                                <div><dt>Micro Edge / MM</dt><dd>{view.readiness.microEdgeMM}</dd></div>
                                <div><dt>Autopilot</dt><dd>{view.readiness.autopilotText}</dd></div>
                            </dl>
                            <p className="hyro-observation__note">{view.readiness.reason}</p>
                        </article>

                        <article className="hyro-observation__card" data-testid="hyro-observation-decision">
                            <h4>Decision-only / 阻害理由</h4>
                            <dl className="hyro-trial-definition-grid">
                                <div><dt>Status</dt><dd>{view.decisionOnly.status}</dd></div>
                                <div><dt>Reason</dt><dd>{view.decisionOnly.reason}</dd></div>
                                <div><dt>Order sent</dt><dd>{view.decisionOnly.orderSent ? "あり" : "false"}</dd></div>
                                <div><dt>Signal</dt><dd>{view.decisionOnly.signal}</dd></div>
                                <div><dt>Sizing</dt><dd>{view.decisionOnly.sizing}</dd></div>
                                <div><dt>Mutation / order</dt><dd>{view.safety.mutationCallCount} / {view.safety.orderCallCount}</dd></div>
                            </dl>
                            <ul className="hyro-observation__blockers" data-testid="hyro-observation-blockers">
                                {view.blockers.map((blocker) => <li key={blocker}>{blocker}</li>)}
                            </ul>
                        </article>
                    </div>
                </>
            )}

            {!view && snapshot.state !== "FAILED" && (
                <p className="hyro-observation__note" data-testid="hyro-observation-loading">
                    保存済みスナップショットを読み込み中…
                </p>
            )}

            <p className="hyro-observation__endpoint">読取API: {HYRO_OBSERVATION_READ_MODEL_PATH}（GET / 認証必須）</p>
        </section>
    );
}
