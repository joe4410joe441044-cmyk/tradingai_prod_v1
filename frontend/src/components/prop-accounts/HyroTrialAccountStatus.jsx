import { useHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { HYRO_DASHBOARD_URL } from "../../features/prop-accounts/hyroTrialReadModel.js";
import HyroSavedSnapshotPanel from "./HyroSavedSnapshotPanel.jsx";
import "./prop-accounts.css";

const shown = (value) => value || "未確認";

export default function HyroTrialAccountStatus() {
    const operator = useHyroTrialOperator();
    const status = operator.accountStatus;
    const challenge = operator.selectedChallenge;
    const issued = challenge?.readKind === "ISSUED_READ_ONLY";
    const coreReference = operator.coreReference;
    const runningThisAccount = operator.simulation.accountId === challenge?.id;
    const automationStatus = operator.automation?.status;
    const automationRunning = automationStatus?.runtimeState === "RUNNING";
    return (
        <section className="account-status-page hyro-trial-account-status" data-testid="hyro-trial-account-status">
            <header className="as-page-header">
                <div><span className="as-page-kicker">{issued ? "ISSUED TRIAL / READ ONLY" : "SAMPLE / SIMULATION / READ ONLY"}</span><h1>Account Status（HyroTrader）</h1></div>
                <span className="as-page-badge">{automationRunning ? "ADAPTER RUNNING / ISOLATED BOT ROUTE" : "NEW ORDERS BLOCKED"}</span>
            </header>
            <p className="hyro-trial-warning">{issued ? "発行済み無料Trialの前回MCP確認結果です。欠落・古い情報をゼロ補完せず、実注文STARTは明示承認前のため無効です。" : "明示された仮データです。無料TrialやHyro Coreの公式判定ではありません。"}</p>
            <article className="semantic-card as-primary-card clear">
                <header className="as-account-summary">
                    <div className="as-account-summary-identity"><span className="semantic-card-kicker">SELECTED CHALLENGE</span><h2>{shown(challenge?.accountName)}</h2></div>
                    <p className="as-account-summary-context">{shown(challenge?.plan)} / {shown(challenge?.stage)}</p>
                    <div className="as-account-summary-position"><span>SIMULATION</span><strong>{runningThisAccount ? operator.simulation.state : "STOPPED"}</strong></div>
                    <span className="as-account-summary-authority">{automationStatus?.entryAllowed === true ? "HYRO NEW ORDER AUTHORITY ENABLED" : "HYRO NEW ORDER AUTHORITY DISABLED"}</span>
                </header>
                <section className="hyro-trial-runtime-summary" data-testid="hyro-automation-account-status">
                    <h3>Hyro automation</h3>
                    <dl className="hyro-trial-definition-grid">
                        <div><dt>Adapter</dt><dd>{automationStatus?.runtimeState || "NOT CHECKED"}</dd></div>
                        <div><dt>BOT manager</dt><dd>{automationStatus?.botManagerBinding || "UNBOUND"} / {automationStatus?.botLifecycleState || "UNBOUND"}</dd></div>
                        <div><dt>戦略loop</dt><dd>{automationStatus?.botLoopState || "UNBOUND"}</dd></div>
                        <div><dt>実効BOT発注権限</dt><dd>{automationStatus?.botExecutionAuthority || "DISABLED"}</dd></div>
                        <div><dt>実行先</dt><dd>{automationStatus?.executionVenue || "未確認"}</dd></div>
                        <div><dt>新規発注</dt><dd>{automationStatus?.entryAllowed === true ? "ENABLED" : "DISABLED"}</dd></div>
                        <div><dt>対象照合</dt><dd>{automationStatus?.targetIdentityVerified === true ? "VERIFIED" : "UNCONFIRMED"}</dd></div>
                        <div><dt>約定照合</dt><dd>{automationStatus?.fillReconciliationStatus || "UNCONFIRMED"}</dd></div>
                        <div><dt>Trial公式ルール</dt><dd>{automationStatus?.trialRulesState || "UNCONFIRMED"} / {automationStatus?.trialRulesCode || "未確認"}</dd></div>
                        <div><dt>Core 25K参考</dt><dd>{automationStatus?.core25kReferenceState || "UNCONFIRMED"} / {automationStatus?.core25kReferenceCode || "未確認"}</dd></div>
                        <div><dt>リスク観測</dt><dd>{shown(automationStatus?.riskObservedAt)} / {automationStatus?.riskSourceFreshness || "未確認"}</dd></div>
                        <div><dt>未照合注文</dt><dd>{automationStatus?.unresolvedOrderCount ?? "未確認"}</dd></div>
                        <div><dt>STOP方針</dt><dd>{automationStatus?.stopPolicy || "未確認"}</dd></div>
                    </dl>
                    <p className="hyro-trial-block-reasons" data-testid="hyro-automation-blockers">
                        {automationStatus?.blockers?.length ? automationStatus.blockers.join(" / ") : "阻害理由なし"}
                    </p>
                    <small>STARTはBOT managerのHyro route・strategy loop・新規発注authorityを有効化し、STOPは新規送信を遮断します。既存注文の取消や建玉決済は自動実行しません。Trial公式ルールとCore 25K参考値は別々に判定します。</small>
                </section>
                <div className="hyro-trial-status-grid">
                    <div><span>取得状態</span><strong>{operator.challengeList.quality}</strong></div>
                    <div><span>損益</span><strong>{status.pnl}</strong></div>
                    <div><span>日次損失までの余裕</span><strong>{status.dailyLossHeadroom}</strong></div>
                    <div><span>最大損失までの余裕</span><strong>{status.maximumLossHeadroom}</strong></div>
                    <div><span>残高</span><strong>{status.balance}</strong></div>
                    <div><span>Equity</span><strong>{status.equity}</strong></div>
                    <div><span>MCP currentDrawdown</span><strong>{status.currentDrawdown}</strong></div>
                    <div><span>MCP currentLoss</span><strong>{status.currentLoss}</strong></div>
                    <div><span>適格取引日</span><strong>{status.qualifyingTradingDays}</strong></div>
                    <div><span>建玉</span><strong>{status.positions}</strong></div>
                    <div><span>通常注文</span><strong>{status.openOrders}</strong></div>
                    <div><span>条件注文</span><strong>{status.conditionalOrders}</strong></div>
                    <div><span>最終更新</span><strong>{shown(challenge?.updatedAt)}</strong></div>
                </div>
                <section className="hyro-trial-rules">
                    <h3>{issued ? "Trialルール取得状況" : "サンプル用ルール"}</h3>
                    <p>{status.rules}</p>
                    <strong>{issued ? "MCP RULE VALUES NOT ADOPTED — 型・単位契約未確定" : "NOT OFFICIAL"} — 未確認値を0として表示しません</strong>
                </section>
                {issued && (
                    <section className="hyro-trial-runtime-summary" data-testid="hyro-issued-read-summary">
                        <h3>発行済みTrial 読み取り</h3>
                        <dl className="hyro-trial-definition-grid">
                            <div><dt>状態</dt><dd>{shown(challenge.status)}</dd></div>
                            <div><dt>ステージ</dt><dd>{shown(challenge.stage)}</dd></div>
                            <div><dt>取得元</dt><dd>{shown(challenge.source)}</dd></div>
                            <div><dt>品質</dt><dd>{shown(challenge.dataQuality)}</dd></div>
                            <div><dt>最終取得</dt><dd>{shown(challenge.updatedAt)}</dd></div>
                            <div><dt>Core参考評価</dt><dd>{shown(coreReference?.overall)}</dd></div>
                        </dl>
                        <div className="hyro-trial-refresh" data-testid="hyro-account-status-refresh">
                            <button
                                disabled={operator.refreshState.state === "REFRESHING"}
                                onClick={operator.refreshIssuedProgress}
                                type="button"
                            >{operator.refreshState.state === "REFRESHING" ? "更新中…" : "進捗を更新"}</button>
                            <strong>{operator.refreshState.state}</strong>
                            {operator.refreshState.state === "FAILED_STALE" && (
                                <small role="alert">更新失敗 — 前回取得 {shown(operator.refreshState.previousAt)} の古いデータを表示中です。</small>
                            )}
                        </div>
                        <a href={HYRO_DASHBOARD_URL} target="_blank" rel="noreferrer noopener">Hyro Terminalを開く</a>
                        <small>マイチャレンジから「25,000 USDT / Trial / swing」を選択してください。</small>
                    </section>
                )}
                <section className="hyro-trial-runtime-summary">
                    <h3>シミュレーション結果</h3>
                    <dl className="hyro-trial-definition-grid">
                        <div><dt>状態</dt><dd>{operator.simulation.state}</dd></div>
                        <div><dt>稼働対象</dt><dd>{shown(operator.simulation.accountName)}</dd></div>
                        <div><dt>開始時刻</dt><dd>{shown(operator.simulation.startedAt)}</dd></div>
                        <div><dt>停止時刻</dt><dd>{shown(operator.simulation.stoppedAt)}</dd></div>
                        <div><dt>外部通信</dt><dd>{operator.counts.externalNetworkCalls}</dd></div>
                        <div><dt>注文操作</dt><dd>{operator.counts.orderCalls}</dd></div>
                    </dl>
                </section>
                <HyroSavedSnapshotPanel />
            </article>
        </section>
    );
}
