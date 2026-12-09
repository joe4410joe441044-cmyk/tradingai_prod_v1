import { useCallback, useEffect, useState } from "react";

import {
    HYRO_OBSERVATION_READ_MODEL_PATH,
    readHyroObservationReadModel,
} from "../../features/prop-accounts/hyroObservationReadApi.js";
import { buildHyroObservationView } from "../../features/prop-accounts/hyroObservationViewModel.js";
import "./prop-accounts.css";

const initialState = Object.freeze({ state: "LOADING", model: null, error: null });

const isUnauthorized = (code) => /UNAUTHORIZED|401/i.test(String(code || ""));

function ObservabilitySection({ section }) {
    return (
        <section
            className="hyro-readonly-section"
            data-testid={`hyro-section-${section.id}`}
            aria-label={section.title}
        >
            <header className="hyro-readonly-section__header">
                <h4>{section.title}</h4>
                <strong className="hyro-readonly-section__state">{section.state}</strong>
            </header>
            <dl className="hyro-readonly-section__meta">
                <div><dt>データ種別</dt><dd>{section.dataKind}</dd></div>
                <div><dt>観測時刻 / 根拠</dt><dd>{section.evidence}</dd></div>
            </dl>
            <div className="hyro-readonly-section__metrics">
                {section.metrics.map((entry) => (
                    <div key={`${section.id}:${entry.label}`}>
                        <span>{entry.label}</span>
                        <strong>{entry.value}</strong>
                    </div>
                ))}
            </div>
            {section.missing.length > 0 && (
                <ul className="hyro-readonly-section__missing">
                    {section.missing.map((item) => <li key={`${section.id}:${item}`}>{item}</li>)}
                </ul>
            )}
            {section.note && <p className="hyro-observation__note">{section.note}</p>}
        </section>
    );
}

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
            aria-label="Hyro 公式取得済み・保存観測（閲覧専用）"
        >
            <header className="hyro-observation__header">
                <div>
                    <span className="hyro-observation__badge">
                        公式取得済み・保存観測（閲覧専用）
                    </span>
                    <h3>観測サマリー</h3>
                    <p className="hyro-observation__disclaimer">
                        過去に取得した公式読み取りです。現在の残高・FLAT・注文適格性・接続状態として扱いません。
                        注文・取消・決済・BOT操作・MCP再照会は行いません。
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
                <div className="hyro-observation__error" role="alert" data-testid="hyro-observation-error">
                    <p>
                        {isUnauthorized(snapshot.error)
                            ? "Operatorセッションが必要です。認証後に保存済み観測を再読込してください。"
                            : "保存済み観測を読み取れませんでした。UNKNOWNを0やPASSへ置換しません。"}
                    </p>
                    <small>取得コード: <code>{snapshot.error}</code></small>
                </div>
            )}

            {view && (
                <>
                    <div
                        className="hyro-observation__historical"
                        data-testid="hyro-observation-historical-banner"
                        role="note"
                    >
                        <strong>これは過去に取得した保存観測です（現在の口座状態ではありません）</strong>
                        <span>観測日時（JST）: {view.observedAtJstText} / 経過: {view.ageText}</span>
                        <span>口座ID: {view.accountIdentity}</span>
                        <span>残高・Equity・現在損失・FLATは「観測時点」の値です。現在値を取得できない場合は「未取得」と表示し、過去値を現在値へ置換しません。</span>
                    </div>
                    <div
                        className={`hyro-observation__freshness ${view.stale ? "is-stale" : "is-fresh"}`}
                        data-testid="hyro-observation-freshness"
                    >
                        <strong>{view.freshnessText}</strong>
                        <span>取得日時（JST）: {view.observedAtJstText}</span>
                        <span>経過: {view.ageText}</span>
                        <span>データ種別: {view.dataKindSummary}</span>
                        <span>notLiveObservation: {view.notLiveObservation ? "true" : "false"}</span>
                    </div>

                    <section
                        className="hyro-observation__summary"
                        data-testid="hyro-observation-warning-summary"
                        aria-label="状態サマリーと主な阻害理由"
                    >
                        <h4>状態サマリー</h4>
                        <ul>
                            {view.stale && (
                                <li>保存観測が古い（STALE）。{view.staleNote}</li>
                            )}
                            {view.primaryBlockers.map((blocker) => (
                                <li key={blocker.code}>{blocker.label}</li>
                            ))}
                            <li>この画面で実行できる操作: {view.canExecute}。</li>
                        </ul>
                    </section>

                    <div className="hyro-readonly-grid">
                        {view.sections.map((section) => (
                            <ObservabilitySection key={section.id} section={section} />
                        ))}
                    </div>

                    <details className="hyro-observation__technical" data-testid="hyro-observation-technical">
                        <summary>技術詳細（opaque binding / schema / hash / API / raw code）</summary>
                        <dl className="hyro-trial-definition-grid">
                            <div><dt>schemaVersion</dt><dd>{view.technical.schemaVersion}</dd></div>
                            <div><dt>readKind</dt><dd>{view.technical.readKind}</dd></div>
                            <div><dt>observedAt (UTC)</dt><dd>{view.technical.observedAtUtc}</dd></div>
                            <div><dt>ageSeconds</dt><dd>{view.technical.ageSeconds}</dd></div>
                            <div><dt>opaque binding</dt><dd>{view.technical.opaqueKey} / {view.technical.binding}</dd></div>
                            <div><dt>observationVersion</dt><dd>{view.technical.observationVersion}</dd></div>
                            <div><dt>evidence sha256</dt><dd>{view.technical.evidenceSha256}</dd></div>
                            <div><dt>plan sha256</dt><dd>{view.technical.planSha256}</dd></div>
                            <div><dt>raw freshness</dt><dd>{view.technical.rawFreshness}</dd></div>
                            <div><dt>raw decision</dt><dd>{view.technical.rawDecisionStatus} / {view.technical.rawReason} / {view.technical.rawSelectionStatus}</dd></div>
                            <div><dt>raw account</dt><dd>equity={view.technical.rawEquity} / currentLoss={view.technical.rawCurrentLoss} / violations={view.technical.rawViolationCount}</dd></div>
                            <div><dt>raw completeness</dt><dd>positions={view.technical.rawPositionCount} / openOrders={view.technical.rawOpenOrderCount} / conditional={view.technical.rawConditionalOrders} / flat={view.technical.rawFlatClaim}</dd></div>
                            <div><dt>raw blockers</dt><dd>{view.technical.rawBlockers.length ? view.technical.rawBlockers.join(", ") : "なし"}</dd></div>
                            <div><dt>読取API</dt><dd>{HYRO_OBSERVATION_READ_MODEL_PATH}（GET / 認証必須）</dd></div>
                        </dl>
                    </details>
                </>
            )}

            {!view && snapshot.state !== "FAILED" && (
                <p className="hyro-observation__note" data-testid="hyro-observation-loading">
                    保存済み観測を読み込み中…
                </p>
            )}
        </section>
    );
}
