import { useState } from "react";

import { useHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW } from "../../features/prop-accounts/hyroTrialOperatorFeature.js";
import { hasHyroPretradeProjection, pretradeReadItemStatuses } from "../../features/prop-accounts/hyroTrialPretradeApi.js";
import { HYRO_DASHBOARD_URL } from "../../features/prop-accounts/hyroTrialReadModel.js";
import { useProviderMarketSelection } from "../../hooks/useProviderMarketSelection.js";
import ProviderMarketSelectionSummary from "../market-selection/ProviderMarketSelectionSummary.jsx";
import { navigateTo } from "../../utils/appNavigation.js";
import AccountSwitch from "./AccountSwitch.jsx";
import HyroObservationSnapshotPanel from "./HyroObservationSnapshotPanel.jsx";
import PropOperationalSurface from "./PropOperationalSurface.jsx";
import "./prop-accounts.css";
import "../../styles/prop-operational.css";

const ACCOUNT_STATUS_PATH = "/account-status";

const shown = (value) => value || "未確認";

const connectionLabel = (state) => ({
    NOT_CHECKED: "未確認",
    CHECKING: "確認中…",
    CONNECTED_SAMPLE: "隔離カタログ確認済み（実更新なし）",
    FAILED: "確認失敗",
}[state] || "未確認");

const listLabel = (state) => ({
    IDLE: "未取得",
    LOADING: "取得中…",
    READY: "選択してください",
    EMPTY: "対象なし（完全なサンプル一覧）",
    INCOMPLETE: "取得不完全 — 対象なしとは判定しません",
    FAILED: "取得失敗 — 対象なしとは判定しません",
}[state] || "未確認");

function ChallengeSelection({ operator }) {
    const listBusy = operator.challengeList.state === "LOADING";
    return (
        <section className="hyro-trial-section" data-testid="hyro-connection-challenge-section">
            <header><span>1</span><h3>接続確認 / チャレンジ選択</h3></header>
            <p className="hyro-trial-warning">発行済みTrialはCC-6Qの前回MCP証跡、サンプルはメモリ内fixtureです。この操作自体は外部通信しません。</p>
            <div className="hyro-trial-actions">
                <button
                    disabled={operator.connection.state === "CHECKING"}
                    onClick={operator.checkConnection}
                    type="button"
                >{operator.connection.state === "CHECKING" ? "接続確認中…" : "接続を確認"}</button>
                <button disabled={listBusy} onClick={operator.loadChallenges} type="button">
                    {listBusy ? "一覧取得中…" : "チャレンジ選択（一覧取得）"}
                </button>
            </div>
            <dl className="hyro-trial-definition-grid">
                <div><dt>Connection</dt><dd data-testid="hyro-connection-state">{connectionLabel(operator.connection.state)}</dd></div>
                <div><dt>Challenge list</dt><dd data-testid="hyro-challenge-list-state">{listLabel(operator.challengeList.state)}</dd></div>
                <div><dt>Source</dt><dd>CC-6Q REDACTED EVIDENCE / IN-MEMORY SAMPLE</dd></div>
                <div><dt>Trading</dt><dd>OFF / 注文不可</dd></div>
            </dl>
            {operator.connection.error && <p className="hyro-trial-error" role="alert">{operator.connection.error}</p>}
            {operator.challengeList.error && <p className="hyro-trial-error" role="alert">{operator.challengeList.error}</p>}
            {operator.challengeList.state === "READY" && (
                <label className="hyro-trial-field">
                    <span>発行済みTrial（読み取り専用）/ サンプル</span>
                    <select
                        data-testid="hyro-challenge-select"
                        onChange={(event) => operator.selectChallenge(event.target.value)}
                        value={operator.selectedChallengeId}
                    >
                        <option value="">選択してください</option>
                        {operator.challengeList.items.map((challenge) => (
                            <option key={challenge.id} value={challenge.id}>{challenge.accountName}</option>
                        ))}
                    </select>
                </label>
            )}
            {operator.selectedChallenge && (
                <dl className="hyro-trial-definition-grid" data-testid="hyro-selected-challenge">
                    <div><dt>口座名</dt><dd>{operator.selectedChallenge.accountName}</dd></div>
                    <div><dt>プラン</dt><dd>{operator.selectedChallenge.plan}</dd></div>
                    <div><dt>段階</dt><dd>{operator.selectedChallenge.stage}</dd></div>
                    <div><dt>期間</dt><dd>{operator.selectedChallenge.period}</dd></div>
                    <div><dt>最終更新</dt><dd>{operator.selectedChallenge.updatedAt}</dd></div>
                    <div><dt>取得元</dt><dd>{shown(operator.selectedChallenge.source)}</dd></div>
                    <div><dt>取得品質</dt><dd>{shown(operator.selectedChallenge.dataQuality)}</dd></div>
                    <div><dt>チャレンジ状態</dt><dd>{shown(operator.selectedChallenge.status)}</dd></div>
                    <div><dt>表示区分</dt><dd>{operator.selectedChallenge.readKind === "ISSUED_READ_ONLY" ? "ISSUED TRIAL / READ ONLY / 注文不可" : "SAMPLE / SIMULATION"}</dd></div>
                </dl>
            )}
            {operator.selectedChallenge?.readKind === "ISSUED_READ_ONLY" && (
                <div className="hyro-trial-refresh" data-testid="hyro-progress-refresh">
                    <button
                        disabled={operator.refreshState.state === "REFRESHING"}
                        onClick={operator.refreshIssuedProgress}
                        type="button"
                    >{operator.refreshState.state === "REFRESHING" ? "更新中…" : "進捗を更新"}</button>
                    <strong data-testid="hyro-refresh-state">{operator.refreshState.state}</strong>
                    {operator.refreshState.state === "FAILED_STALE" && (
                        <small role="alert">更新失敗 — 前回値（{shown(operator.refreshState.previousAt)}）を表示中です。</small>
                    )}
                    {operator.refreshState.state === "SNAPSHOT_STALE" && (
                        <small>前回取得済みスナップショットです。「進捗を更新」で最新値を取得してください。</small>
                    )}
                    {operator.refreshState.state === "PARTIAL" && (
                        <small>部分取得 — 未取得項目は未確認のままです。</small>
                    )}
                </div>
            )}
            {operator.selectedChallenge?.readKind === "ISSUED_READ_ONLY" && (
                <div className="hyro-trial-terminal-link" data-testid="hyro-terminal-link">
                    <a href={HYRO_DASHBOARD_URL} target="_blank" rel="noreferrer noopener">Hyro Terminalを開く</a>
                    <small>HyroTraderのマイチャレンジを開き、25,000 USDT / swing の無料Trialを選択してください。個別URLは未確認です。</small>
                </div>
            )}
        </section>
    );
}

const referenceText = (result) => {
    if (!result || result.state === "UNKNOWN") return `判定不能 — ${result?.reason || "必要データ未取得"}`;
    if (Object.hasOwn(result, "used")) return `${result.state} — ${result.used.toLocaleString()} / ${result.limit.toLocaleString()} USDT`;
    if (Object.hasOwn(result, "actual")) return `${result.state} — ${result.actual} / ${result.required}日`;
    if (Object.hasOwn(result, "countedProfit")) return `${result.state} — ${result.countedProfit.toLocaleString()} / ${result.target.toLocaleString()} USDT`;
    return result.state;
};

function CoreReferencePanel({ operator }) {
    const reference = operator.coreReference;
    if (!reference) return null;
    return (
        <section className="hyro-trial-section hyro-core-reference" data-testid="hyro-core-reference">
            <header><span>R</span><h3>Hyro Core 25K 参考評価</h3></header>
            <p className="hyro-trial-warning">無料Trialの公式判定とは別の参考計算です。Trialのdrawdown値をCoreの日次損失へ流用しません。</p>
            <dl className="hyro-trial-definition-grid">
                <div><dt>総合</dt><dd data-testid="hyro-core-overall">{reference.overall}</dd></div>
                <div><dt>評価期間</dt><dd>{reference.period}</dd></div>
                <div><dt>利益目標</dt><dd>2,500 USDT</dd></div>
                <div><dt>日次損失</dt><dd>{referenceText(reference.dailyLoss)}</dd></div>
                <div><dt>最大損失</dt><dd>{referenceText(reference.maximumLoss)}</dd></div>
                <div><dt>適格取引日</dt><dd>{referenceText(reference.tradingDays)}</dd></div>
                <div><dt>日次利益算入</dt><dd>{referenceText(reference.profitProgress)}</dd></div>
                <div><dt>基準日</dt><dd>UTC</dd></div>
            </dl>
            <p>利益日は1日1,000 USDTまで算入し、損失日は全額算入します。必要なequity・決済履歴が欠ける項目は判定不能です。</p>
            <a href={reference.rules.sourceUrl} target="_blank" rel="noreferrer noopener">Core基準の公式出典</a>
        </section>
    );
}

function Settings({ operator }) {
    const dirty = Boolean(operator.selectedChallenge) && JSON.stringify(operator.selectedDraft) !== JSON.stringify(operator.selectedSavedSettings);
    return (
        <section className="hyro-trial-section" data-testid="hyro-strategy-risk-section">
            <header><span>2</span><h3>戦略・リスク設定</h3></header>
            <div className="hyro-trial-form-grid">
                <label className="hyro-trial-field"><span>戦略</span><select disabled={!operator.selectedChallenge} onChange={(event) => operator.updateDraft("strategy", event.target.value)} value={operator.selectedDraft.strategy}><option value="">選択してください</option><option value="TREND_FOLLOW_SAMPLE">Trend Follow（サンプル）</option><option value="MEAN_REVERSION_SAMPLE">Mean Reversion（サンプル）</option></select></label>
                <label className="hyro-trial-field"><span>1取引リスク (%)</span><input disabled={!operator.selectedChallenge} inputMode="decimal" onChange={(event) => operator.updateDraft("riskPerTradePercent", event.target.value)} value={operator.selectedDraft.riskPerTradePercent} /></label>
                <label className="hyro-trial-field"><span>日次損失上限 (%)</span><input disabled={!operator.selectedChallenge} inputMode="decimal" onChange={(event) => operator.updateDraft("dailyLossLimitPercent", event.target.value)} value={operator.selectedDraft.dailyLossLimitPercent} /></label>
                <label className="hyro-trial-field"><span>最大損失上限 (%)</span><input disabled={!operator.selectedChallenge} inputMode="decimal" onChange={(event) => operator.updateDraft("maximumLossPercent", event.target.value)} value={operator.selectedDraft.maximumLossPercent} /></label>
            </div>
            <div className="hyro-trial-actions">
                <button disabled={!operator.selectedChallenge} onClick={operator.saveSelectedSettings} type="button">設定を保存</button>
                <strong data-testid="hyro-settings-state">{operator.selectedSavedSettings ? dirty ? "UNSAVED CHANGES" : "SAVED FOR THIS ACCOUNT" : "NOT SAVED"}</strong>
            </div>
            <small>設定は選択中の表示口座だけに保存され、KuCoinや別チャレンジへ自動適用しません。発行済みTrialは読み取り専用でSTARTできません。</small>
        </section>
    );
}

const READ_LABEL = Object.freeze({
    SUCCESS: "成功", PARTIAL: "部分成功", FAILED: "失敗",
});
const EXPIRY_LABEL = Object.freeze({
    CONFIRMED: "確認済み", UNCONFIRMED: "未確認", EXPIRED: "期限切れ",
    OPERATOR_INPUT: "手入力（公式未確認）",
});

function PretradeConfirmation({ operator }) {
    if (operator.selectedChallenge?.readKind !== "ISSUED_READ_ONLY") return null;
    const result = operator.pretrade.result;
    const readStatus = result?.readStatus || "UNKNOWN";
    const expiryStatus = result?.expiryStatus || "UNCONFIRMED";
    const readLabel = READ_LABEL[readStatus] || "未確認";
    const expiryLabel = EXPIRY_LABEL[expiryStatus] || "未確認";
    const validity = result?.preOrderValidity || null;
    const validityStatus = validity?.status || (result?.state === "READY" ? "PASS" : "BLOCKED");
    const stale = result?.stale === true || operator.pretrade.state === "STALE";
    const confirmed = !stale && readStatus === "SUCCESS" && result?.state === "READY" && validityStatus === "PASS";
    const settings = operator.selectedSavedSettings;
    const hasProjection = hasHyroPretradeProjection(result);
    const missing = result
        ? hasProjection ? [] : ["事前照会結果の詳細が不完全です。再取得してください"]
        : ["事前照会結果が未取得です"];
    const read = result?.read || {};
    const readItems = pretradeReadItemStatuses(read);
    const readBlockers = result?.individualBlockers && typeof result.individualBlockers === "object"
        ? Object.entries(result.individualBlockers)
        : [];
    const readClassifications = result?.readDiagnostics?.errorClassifications
        ? Object.entries(result.readDiagnostics.errorClassifications)
        : [];
    const metrics = read.metrics || {};
    return (
        <section className="hyro-trial-section" data-testid="hyro-pretrade-confirmation">
            <header><span>3</span><h3>読み取り事前照会 / 注文前の最終確認</h3></header>
            <p className="hyro-trial-warning">実行時はTTYの非表示入力を使い、接続入力はTrading ONトークンとTrial IDの2つだけです。終了日時の手入力はありません。期限は公式応答から取得できた場合だけ表示し、UNKNOWN単独では阻害しません。token・Trial IDはブラウザ・引数・履歴・ログへ渡しません。この画面から注文は送信できません。結果はソースへ埋め込まず、隔離Backendが対象別の事前照会JSONを読み取ります。</p>
            <div className="hyro-trial-actions">
                <button disabled={!operator.selectedSavedSettings || operator.pretrade.state === "CHECKING"} onClick={operator.runReadOnlyPretrade} type="button">{operator.pretrade.state === "CHECKING" ? "読み取り確認中…" : "読み取り事前照会（注文なし）"}</button>
                <strong data-testid="hyro-pretrade-state">{operator.pretrade.state}</strong>
            </div>
            <dl className="hyro-trial-definition-grid" data-testid="hyro-pretrade-readiness">
                <div><dt>読み取り結果</dt><dd data-testid="hyro-pretrade-read-status">{readStatus} — {readLabel}</dd></div>
                <div><dt>有効期限（公式取得時のみ）</dt><dd data-testid="hyro-pretrade-expiry-status">{expiryStatus} — {expiryLabel}{result?.target?.expiry ? `（${result.target.expiry}）` : "（UNKNOWN単独では阻害しません）"}</dd></div>
                <div><dt>公式応答による注文前有効性</dt><dd data-testid="hyro-pretrade-validity">{validityStatus}</dd></div>
                <div><dt>対象紐付け</dt><dd data-testid="hyro-pretrade-target-binding">{shown(result?.target?.binding)}{result?.target?.key ? ` / ${result.target.key}` : ""}</dd></div>
                <div><dt>実注文</dt><dd data-testid="hyro-pretrade-order-authority">BLOCKED</dd></div>
                <div><dt>画面準備状態</dt><dd>{confirmed ? "CONFIRMED（読み取りのみ）" : "NOT CONFIRMED"}</dd></div>
                <div><dt>外部発注の許可状態</dt><dd>DISABLED — 明示承認前</dd></div>
                <div><dt>固定注文範囲</dt><dd>BTCUSDT / BUY / MARKET / 1x のみ</dd></div>
                <div><dt>データ期限</dt><dd>取得から5分。再読込・口座/stage切替・設定変更でも失効</dd></div>
            </dl>
            {operator.pretrade.error && <p className="hyro-trial-error" role="alert">阻害理由: {operator.pretrade.error}</p>}
            {missing.map((reason) => <p className="hyro-trial-error" key={reason} role="status">{reason}</p>)}
            {stale && (
                <p className="hyro-trial-error" data-testid="hyro-pretrade-stale" role="status">
                    STALE — 観測から5分超。表示は観測時点の実取得結果であり、注文準備は実行直前の再確認まで不可です。
                </p>
            )}
            {hasProjection && (
                <dl className="hyro-trial-definition-grid" data-testid="hyro-pretrade-connection-items">
                    <div><dt>接続結果（項目別・注文準備とは別）</dt><dd>
                        {readItems.map((item) => `${item.name}:${item.status === "SUCCESS" ? "成功" : "取得不能"}`).join(" / ")}
                    </dd></div>
                </dl>
            )}
            {hasProjection && <>
                <dl className="hyro-trial-definition-grid" data-testid="hyro-pretrade-details">
                    <div><dt>対象Trial</dt><dd>{shown(result.target.account)}</dd></div><div><dt>Stage</dt><dd>{shown(result.target.stage)}</dd></div>
                    <div><dt>期限</dt><dd>{shown(result.target.expiry)}（{expiryLabel} / 取得元: {shown(result.target.expirySource)}）</dd></div><div><dt>取得時刻</dt><dd>{result.observedAt}</dd></div>
                    <div><dt>取得元</dt><dd>{shown(result.source)}</dd></div><div><dt>戦略</dt><dd>{shown(settings?.strategy)}</dd></div>
                    <div><dt>1取引リスク</dt><dd>{settings ? `${settings.riskPerTradePercent}%` : "未確認"}</dd></div>
                    <div><dt>日次損失上限</dt><dd>{settings ? `${settings.dailyLossLimitPercent}%` : "未確認"}</dd></div><div><dt>最大損失上限</dt><dd>{settings ? `${settings.maximumLossPercent}%` : "未確認"}</dd></div>
                    <div><dt>設定revision</dt><dd>{shown(operator.settingsRevision)}</dd></div><div><dt>Trial公式ルール</dt><dd>{shown(operator.selectedChallenge?.status)} / 公式判定は別途未確認</dd></div>
                    <div><dt>Core 25K参考</dt><dd>{operator.coreReference?.overall || "UNKNOWN"} — 公式判定ではありません</dd></div><div><dt>注文案</dt><dd>{result.order.symbol} / {result.order.side} / {result.order.type}</dd></div>
                    <div><dt>Leverage</dt><dd>{result.order.leverage}</dd></div>                    <div><dt>参考価格</dt><dd>{shown(result.order.referencePrice)}（取得元: {shown(result.order.priceSource)} / {shown(result.order.priceObservedAt)}）</dd></div>
                    <div><dt>実測quantity</dt><dd>{shown(result.order.quantity)}（根拠: {shown(result.order.quantityBasis)} / BASE_ASSET）</dd></div><div><dt>想定元本</dt><dd>{shown(result.order.estimatedNotional)}（算出来源: {shown(result.order.notionalBasis)} / 上限100 USDT以内 / {shown(result.order.notionalCap)}）</dd></div>
                    <div><dt>初期margin</dt><dd>{shown(result.order.initialMargin)}</dd></div><div><dt>fees+slippage</dt><dd>{shown(result.order.allInCost)}</dd></div>
                    <div><dt>instrument制約</dt><dd>{shown(result.order.instrumentConstraints)}</dd></div><div><dt>新規送信上限</dt><dd>{result.order.maximumSubmissions}回</dd></div>
                    <div><dt>Challenge状態</dt><dd>{shown(read.challenge?.status)}</dd></div><div><dt>Stage種別</dt><dd>{shown(read.stage?.type)}</dd></div>
                    <div><dt>現行損失</dt><dd>{shown(metrics.currentLoss)}</dd></div><div><dt>現行drawdown</dt><dd>{shown(metrics.currentDrawdown)}</dd></div>
                    <div><dt>建玉</dt><dd>{Array.isArray(read.positions) ? `${read.positions.length}件` : "未取得"}</dd></div><div><dt>未約定注文</dt><dd>{Array.isArray(read.openOrders) ? `${read.openOrders.length}件` : "未取得"}</dd></div>
                    <div><dt>建玉完全性</dt><dd>{shown(read.completeness?.positions?.retrieval)} / 空配列FLAT: {read.completeness?.positions?.emptyMeansFlat === true ? "確認済み" : "未確認"}</dd></div>
                    <div><dt>注文完全性</dt><dd>通常 {shown(read.completeness?.openOrders?.normal)} / 条件 {shown(read.completeness?.openOrders?.conditional)}</dd></div>
                    <div><dt>instrument制約不足</dt><dd>{Array.isArray(read.instrument?.missingFields) && read.instrument.missingFields.length > 0 ? read.instrument.missingFields.join(", ") : "不足なし（確認済み）"}</dd></div>
                    <div><dt>instrument limits</dt><dd>{read.instrument ? `step ${shown(read.instrument.qtyStep)} / min ${shown(read.instrument.minOrderQty)} / minNotional ${shown(read.instrument.minNotional)}` : "未取得"}</dd></div>
                    <div><dt>preview（Provider値）</dt><dd>{read.preview ? `price ${shown(read.preview.referencePrice)} / provider notional ${shown(read.preview.estimatedNotional)} / margin ${shown(read.preview.initialMargin)} / all-in ${shown(read.preview.allInCost)}` : "未取得"}</dd></div>
                    <div><dt>算出区別</dt><dd>Provider確認値とローカル推定値（qty×referencePrice）を分離。不明値は0補完しません</dd></div>
                    <div><dt>損失監視閾値</dt><dd>{result.containment.lossMonitoringThreshold}</dd></div><div><dt>監視期限</dt><dd>{result.containment.monitoringDeadline}</dd></div>
                    <div><dt>STOP</dt><dd>{shown(result.containment.stop)}</dd></div><div><dt>Fill</dt><dd>{result.containment.fill}</dd></div>
                </dl>
                {readBlockers.length > 0 && (
                    <ul className="hyro-trial-block-reasons" data-testid="hyro-pretrade-blockers">
                        {readBlockers.map(([name, reason]) => <li key={name}>{name}: {reason}</li>)}
                    </ul>
                )}
                {readClassifications.length > 0 && (
                    <ul className="hyro-trial-block-reasons" data-testid="hyro-pretrade-error-classifications">
                        {readClassifications.map(([name, classification]) => (
                            <li key={name}>{name}: {classification.category} / {classification.confidence} / {classification.evidence.join(", ")}</li>
                        ))}
                    </ul>
                )}
                <ul className="hyro-trial-block-reasons"><li>取消: {result.containment.cancel}</li><li>決済: {result.containment.close}</li><li>25 USDTの監視閾値は損失額の保証ではありません。遅延・スリッページにより損失は増え得ます。</li><li>hard killや応答不明のcloseでは終了確認が残り得ます。</li><li>約定未確定はUNKNOWNとして扱い、注文一覧の消失や建玉変化だけで約定確定にしません。</li><li>最終承認時はCore 25K参考基準で試す方針を確認します。Trialの再作成・購入は自動実行しません。</li></ul>
                <button disabled type="button">{confirmed ? "実注文は別の明示承認待ち" : "阻害理由の解消前は送信不可"}</button>
            </>}
        </section>
    );
}

function FinalPreparation({ operator }) {
    const [confirmation, setConfirmation] = useState(null);
    const running = operator.simulation.state === "RUNNING";
    const pending = ["STARTING", "STOPPING"].includes(operator.simulation.state);
    const automationStatus = operator.automation?.status;
    const automationRunning = automationStatus?.runtimeState === "RUNNING";
    const automationStartReady = (
        operator.selectedChallenge?.readKind === "ISSUED_READ_ONLY"
        && operator.selectedSavedSettings
        && operator.automation?.state === "READY"
        && automationStatus?.configured === true
        && automationStatus?.automationEnabled === true
        && automationStatus?.runtimeState === "STOPPED"
    );
    const confirm = async () => {
        const action = confirmation;
        setConfirmation(null);
        if (action === "START") await operator.startSimulation();
        if (action === "STOP") await operator.stopSimulation();
    };
    return (
        <section className="hyro-trial-section hyro-trial-final" data-testid="hyro-final-preparation">
            <header><span>4</span><h3>FINAL PREPARATION / START / READINESS</h3></header>
            <dl className="hyro-trial-definition-grid">
                <div><dt>対象口座</dt><dd>{shown(operator.selectedChallenge?.accountName)}</dd></div>
                <div><dt>適用戦略</dt><dd>{shown(operator.selectedSavedSettings?.strategy)}</dd></div>
                <div><dt>1取引リスク</dt><dd>{operator.selectedSavedSettings ? `${operator.selectedSavedSettings.riskPerTradePercent}%` : "未確認"}</dd></div>
                <div><dt>実行方式</dt><dd>注文を送らないシミュレーション</dd></div>
                <div><dt>READINESS</dt><dd data-testid="hyro-readiness">{operator.readiness.state}</dd></div>
                <div><dt>Hyro adapter</dt><dd data-testid="hyro-automation-state">{automationStatus?.runtimeState || "NOT CHECKED"}</dd></div>
                <div><dt>BOT manager</dt><dd>{automationStatus?.botManagerBinding || "UNBOUND"} / {automationStatus?.botLifecycleState || "UNBOUND"}</dd></div>
                <div><dt>戦略loop</dt><dd>{automationStatus?.botLoopState || "UNBOUND"}</dd></div>
                <div><dt>実効BOT発注権限</dt><dd>{automationStatus?.botExecutionAuthority || "DISABLED"}</dd></div>
                <div><dt>新規発注権限</dt><dd>{automationStatus?.entryAllowed === true ? "ENABLED" : "DISABLED"}</dd></div>
                <div><dt>約定照合</dt><dd>{automationStatus?.fillReconciliationStatus || "UNCONFIRMED"}</dd></div>
                <div><dt>Trial公式ルール</dt><dd>{automationStatus?.trialRulesState || "UNCONFIRMED"}</dd></div>
                <div><dt>Core 25K参考</dt><dd>{automationStatus?.core25kReferenceState || "UNCONFIRMED"}</dd></div>
                <div><dt>未照合注文</dt><dd>{automationStatus?.unresolvedOrderCount ?? "未確認"}</dd></div>
                <div><dt>実Hyro START</dt><dd>{automationStartReady || automationRunning ? "ADAPTER ARMED — BOT発注経路は隔離実証のみ（本番接続未承認）" : "DISABLED — Trading権限・設定・契約確認待ち"}</dd></div>
            </dl>
            {automationStatus?.blockers?.length > 0 && <ul className="hyro-trial-block-reasons" data-testid="hyro-automation-blockers">{automationStatus.blockers.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
            {operator.readiness.reasons.length > 0 && <ul className="hyro-trial-block-reasons" data-testid="hyro-readiness-reasons">{operator.readiness.reasons.map((reason) => <li key={reason}>{reason}</li>)}</ul>}
            <div className="hyro-trial-runtime" data-testid="hyro-simulation-runtime">
                <strong>SIMULATION {operator.simulation.state}</strong>
                <span>稼働対象: {shown(operator.simulation.accountName)}</span>
                <span>注文・取消・決済: 0</span>
            </div>
            <div className="hyro-trial-actions">
                {!running && <button disabled={pending || operator.readiness.state !== "READY"} onClick={() => setConfirmation("START")} type="button">{operator.simulation.state === "STARTING" ? "STARTING…" : "シミュレーション START"}</button>}
                {running && <button disabled={pending} onClick={() => setConfirmation("STOP")} type="button">シミュレーション STOP</button>}
                {!automationRunning && <button disabled={!automationStartReady} onClick={operator.startAutomation} type="button">Hyro BOT START（新規発注権限を有効化）</button>}
                {automationRunning && <button onClick={operator.stopAutomation} type="button">Hyro BOT STOP（新規送信遮断）</button>}
                <button disabled type="button">実Hyro START（未確認のため無効）</button>
            </div>
            {operator.automation?.error && <p className="hyro-trial-error" role="alert">{operator.automation.error}</p>}
            {operator.actionError && <p className="hyro-trial-error" role="alert">{operator.actionError}</p>}
            {confirmation && (
                <div className="hyro-trial-confirm" role="dialog" aria-modal="true" aria-label={`${confirmation} simulation confirmation`}>
                    <div>
                        <h4>{confirmation === "START" ? "シミュレーションを開始しますか" : "シミュレーションを停止しますか"}</h4>
                        <p>対象: {confirmation === "STOP" ? operator.simulation.accountName : operator.selectedChallenge?.accountName}</p>
                        <p>{confirmation === "START" ? "注文を送らず、共有状態だけをRUNNINGへ変更します。" : "シミュレーション状態だけを停止します。注文取消・建玉決済は実行しません。"}</p>
                        <button onClick={confirm} type="button">確認して{confirmation}</button>
                        <button onClick={() => setConfirmation(null)} type="button">キャンセル</button>
                    </div>
                </div>
            )}
        </section>
    );
}

function HyroTrialPanel() {
    const operator = useHyroTrialOperator();
    const providerSelection = useProviderMarketSelection();
    return (
        <div className="terminal-panel operation-console hyro-trial-console" data-testid="hyro-trial-operator-panel">
            {HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW ? (
                <header className="hyro-trial-hero" data-testid="hyro-preview-banner">
                    <span>DEVELOPMENT PREVIEW ONLY — 本番通常表示ではありません</span>
                    <h2>HyroTrader 無料トライアル発行前シミュレーション（隔離プレビュー）</h2>
                    <p>この領域は架空データ専用です。実口座、公式ルール、MCP再照会、取引権限へ接続しません。</p>
                </header>
            ) : (
                <header className="hyro-trial-hero" data-testid="hyro-readonly-banner">
                    <span>PROP OPERATIONS · 保存観測ベース / 実行権限はBackendが判定</span>
                    <h2>PROP 取引運用センター</h2>
                    <p>表示される残高・進捗は保存観測の値であり、現在値ではありません。実注文・BOT STARTは本画面の明示操作とBackendの権限判定によってのみ実行されます。</p>
                </header>
            )}

            {HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW ? (
                <>
                    <ProviderMarketSelectionSummary
                        mode="PROP"
                        accountContextLabel={providerSelection.accountContextLabel}
                        providerLabel={providerSelection.providerLabel}
                        status={providerSelection.status}
                        loading={providerSelection.loading}
                        unavailable={providerSelection.unavailable}
                        error={providerSelection.error}
                        historical={true}
                    />
                    <HyroObservationSnapshotPanel />
                    <div className="hyro-trial-grid" data-testid="hyro-sample-preview">
                        <ChallengeSelection operator={operator} />
                        <CoreReferencePanel operator={operator} />
                        <Settings operator={operator} />
                        <PretradeConfirmation operator={operator} />
                        <FinalPreparation operator={operator} />
                    </div>
                </>
            ) : (
                <>
                    <PropOperationalSurface
                        onOpenAccountStatus={() => navigateTo(ACCOUNT_STATUS_PATH)}
                    />
                    <ProviderMarketSelectionSummary
                        mode="PROP"
                        accountContextLabel={providerSelection.accountContextLabel}
                        providerLabel={providerSelection.providerLabel}
                        status={providerSelection.status}
                        loading={providerSelection.loading}
                        unavailable={providerSelection.unavailable}
                        error={providerSelection.error}
                        historical={true}
                    />
                    <details className="hyro-trial-raw-observation" data-testid="hyro-raw-observation">
                        <summary>保存観測の生データ・完全性情報を開く</summary>
                        <HyroObservationSnapshotPanel />
                    </details>
                </>
            )}
        </div>
    );
}

export default function HyroTrialOperationSurface({ children }) {
    const operator = useHyroTrialOperator();
    if (!operator.enabled) return children;
    const kucoinControls = HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW ? (
        <fieldset
            className="operation-auth-gate operation-auth-gate--preview-disabled"
            data-testid="preview-disabled-kucoin-controls"
            disabled
        >
            <legend>KuCoin既存PAPER / LIVE操作（隔離プレビューでは操作無効）</legend>
            {children}
        </fieldset>
    ) : children;
    return <>
        <AccountSwitch />
        {operator.accountMode === "HYRO" ? <HyroTrialPanel /> : kucoinControls}
    </>;
}
