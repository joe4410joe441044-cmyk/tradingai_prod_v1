import { useHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";
import HyroSavedSnapshotPanel from "./HyroSavedSnapshotPanel.jsx";
import "./prop-accounts.css";

const shown = (value) => value || "未確認";

export default function HyroTrialAccountStatus() {
    const operator = useHyroTrialOperator();
    const status = operator.accountStatus;
    const challenge = operator.selectedChallenge;
    const runningThisAccount = operator.simulation.accountId === challenge?.id;
    const automationStatus = operator.automation?.status;
    const automationRunning = automationStatus?.runtimeState === "RUNNING";
    return (
        <section className="account-status-page hyro-trial-account-status" data-testid="hyro-trial-account-status">
            <header className="as-page-header">
                <div><span className="as-page-kicker">SAMPLE / SIMULATION / READ ONLY</span><h1>Account Status（HyroTraderサンプル）</h1></div>
                <span className="as-page-badge">NO ORDERS</span>
            </header>
            <p className="hyro-trial-warning">仮データによる発行前プレビューです。公式の無料トライアル、有料One-Step、実口座の判定ではありません。</p>
            <dl className="hyro-trial-definition-grid" data-testid="prop-authority-separation">
                <div><dt>Paper Protection</dt><dd>UNKNOWN</dd></div>
                <div><dt>Hyro Connection</dt><dd>UNAVAILABLE</dd></div>
                <div><dt>PROP Live Protection</dt><dd>NOT_APPLIED</dd></div>
            </dl>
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
                    <div><span>建玉</span><strong>{status.positions}</strong></div>
                    <div><span>通常注文</span><strong>{status.openOrders}</strong></div>
                    <div><span>条件注文</span><strong>{status.conditionalOrders}</strong></div>
                    <div><span>最終更新</span><strong>{shown(challenge?.updatedAt)}</strong></div>
                </div>
                <section className="hyro-trial-rules">
                    <h3>サンプル用ルール</h3>
                    <p>{status.rules}</p>
                    <strong>NOT OFFICIAL — 未確認値を0として表示しません</strong>
                </section>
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
            </article>
            <HyroSavedSnapshotPanel />
        </section>
    );
}
