/**
 * PROP operational dashboard — presentation only.
 *
 * Receives an already-built operational view (see propOperationalViewModel) and
 * dispatches user intent through callbacks. It performs no fetching, no
 * mutation and no authority decision of its own: the only mutation entry point
 * is the explicit, confirmed PROP BOT start/stop callback.
 */

import { useState } from "react";

import { PROP_OP_STATE } from "../../../features/prop-accounts/propOperationalViewModel.js";

const STATE_TONE = {
    [PROP_OP_STATE.READY]: "ok",
    [PROP_OP_STATE.BLOCKED]: "blocked",
    [PROP_OP_STATE.UNKNOWN]: "unknown",
    [PROP_OP_STATE.UNAVAILABLE]: "unavailable",
    [PROP_OP_STATE.NOT_APPLICABLE]: "na",
    [PROP_OP_STATE.NOT_REACHED]: "na",
    [PROP_OP_STATE.HISTORICAL]: "historical",
};

const tone = (state) => STATE_TONE[state] ?? "unknown";

function Value({ value, state = PROP_OP_STATE.UNKNOWN }) {
    return <strong className="prop-op-value" data-tone={tone(state)}>{value}</strong>;
}

function Row({ label, value, state, children }) {
    return (
        <div className="prop-op-row">
            <dt>{label}</dt>
            <dd>{children ?? <Value value={value} state={state} />}</dd>
        </div>
    );
}

/* ---------------------------------------------------------------- D1 header */

function GlobalHeader({ header }) {
    return (
        <section className="prop-op-header" data-testid="prop-global-header" aria-label="PROP global status">
            {header.rows.map((row) => (
                <div className="prop-op-header__cell" key={row.key} data-testid={`prop-header-${row.key}`} data-tone={tone(row.state)}>
                    <span>{row.label}</span>
                    <strong>{row.value}</strong>
                </div>
            ))}
            <p className="prop-op-header__note">{header.browserWsNote}</p>
        </section>
    );
}

/* -------------------------------------------------------- D2 trading account */

function TradingAccount({ account, onSelectAccount, onOpenAccountStatus }) {
    return (
        <section className="prop-op-card" data-testid="prop-trading-account">
            <header className="prop-op-card__head">
                <h2>TRADING ACCOUNT</h2>
                <span className="prop-op-badge">表示口座の変更は実行口座を変更しません</span>
            </header>

            {account.emptyState ? (
                <div className="prop-op-empty" data-testid="prop-account-empty">
                    <h3>{account.emptyState.title}</h3>
                    <p>{account.emptyState.body}</p>
                    <button type="button" className="prop-op-button" onClick={onOpenAccountStatus}>
                        {account.emptyState.actionLabel}
                    </button>
                </div>
            ) : (
                <>
                    <label className="prop-op-field">
                        <span>対象口座（{account.registeredCount} 件登録）</span>
                        <select
                            data-testid="prop-account-select"
                            value={account.display.accountId ?? ""}
                            onChange={(event) => onSelectAccount?.(event.target.value || null)}
                        >
                            {account.options.map((option) => (
                                <option key={option.id} value={option.id}>
                                    {option.label} · {option.accountType} · {option.phase}
                                    {option.verified ? " · VERIFIED" : ""}
                                    {option.historical ? " · HISTORICAL" : ""}
                                </option>
                            ))}
                        </select>
                    </label>

                    <dl className="prop-op-grid">
                        <Row label="種別 / 段階" value={`${account.display.accountType} / ${account.display.phase}`} state={PROP_OP_STATE.UNKNOWN} />
                        <Row label="Program" value={account.display.program ?? "—"} state={PROP_OP_STATE.UNKNOWN} />
                        <Row label="接続 / 検証" value={`${account.display.connectionState} / ${account.display.verificationStatus}`} state={account.display.verificationStatus === "VERIFIED" ? PROP_OP_STATE.READY : PROP_OP_STATE.BLOCKED} />
                        <Row label="表示口座" value={account.display.accountId ?? "—"} state={PROP_OP_STATE.UNKNOWN} />
                        <Row label="実行設定口座" value={account.configuredAccountId ?? "未設定"} state={account.configuredAccountId ? PROP_OP_STATE.UNKNOWN : PROP_OP_STATE.UNAVAILABLE} />
                        <Row label="Runtime口座" value={account.runtimeAccountId ?? "UNBOUND"} state={account.runtimeAccountId ? PROP_OP_STATE.UNKNOWN : PROP_OP_STATE.UNAVAILABLE} />
                    </dl>
                </>
            )}

            {account.emptyState ? null : (
                <div className="prop-op-actions">
                    <button type="button" className="prop-op-button prop-op-button--secondary" onClick={onOpenAccountStatus}>
                        ACCOUNT STATUS を開く
                    </button>
                </div>
            )}
        </section>
    );
}

/* ------------------------------------------------------ D3 challenge progress */

function ChallengeProgress({ progress }) {
    return (
        <section className="prop-op-card" data-testid="prop-challenge-progress">
            <header className="prop-op-card__head">
                <h2>CHALLENGE PROGRESS</h2>
                {progress.historical && <span className="prop-op-badge prop-op-badge--warn">観測時点の値</span>}
            </header>
            {!progress.available ? (
                <p className="prop-op-muted" data-testid="prop-challenge-unavailable">
                    契約進捗を取得できません（{progress.reason}）。0 や READY として表示しません。
                </p>
            ) : (
                <>
                    <dl className="prop-op-grid prop-op-grid--tight">
                        {progress.rows.map((row) => (
                            <Row key={row.key} label={row.label} value={row.value} state={row.state} />
                        ))}
                    </dl>
                    {progress.observedAt && (
                        <p className="prop-op-muted" data-testid="prop-challenge-observed-at">
                            観測日時: {progress.observedAt}（現在値ではありません）
                        </p>
                    )}
                </>
            )}
        </section>
    );
}

/* ---------------------------------------------------------- D4 trade settings */

function TradeSettings({ settings }) {
    return (
        <section className="prop-op-card" data-testid="prop-trade-settings">
            <header className="prop-op-card__head">
                <h2>TRADE SETTINGS</h2>
                <span className="prop-op-badge">読み取り専用の契約表示</span>
            </header>
            <div className="prop-op-details-stack">
                {settings.groups.map((group) => (
                    <details key={group.id} className="prop-op-details" data-testid={`prop-settings-${group.id}`}>
                        <summary>{group.label}</summary>
                        <dl className="prop-op-grid prop-op-grid--tight">
                            {group.items.map((item) => (
                                <Row key={item.label} label={item.label} value={item.value} state={item.state} />
                            ))}
                        </dl>
                    </details>
                ))}
            </div>
            <p className="prop-op-muted">
                契約上変更不可の項目は読み取り専用です。Providerが未対応の操作は無効化しています。
                設定保存は公式の口座別設定契約を使用し、未対応時は成功表示を行いません。
            </p>
        </section>
    );
}

/* ------------------------------------------------------ D5 final preparation */

function FinalPreparation({ preparation }) {
    return (
        <section className="prop-op-card" data-testid="prop-final-preparation">
            <header className="prop-op-card__head"><h2>FINAL PREPARATION</h2></header>
            <div className="prop-op-table-wrap">
                <table className="prop-op-table">
                    <thead>
                        <tr><th scope="col">項目</th><th scope="col">Configured</th><th scope="col">Effective</th><th scope="col">Runtime</th></tr>
                    </thead>
                    <tbody>
                        {preparation.rows.map((row) => (
                            <tr key={row.label}>
                                <th scope="row">{row.label}</th>
                                <td>{row.configured}</td>
                                <td>{row.effective}</td>
                                <td>{row.runtime}</td>
                            </tr>
                        ))}
                    </tbody>
                </table>
            </div>
            <p className="prop-op-muted">{preparation.separationNotice}</p>
        </section>
    );
}

/* ------------------------------------------------------- D6 start/readiness */

function Readiness({ readiness }) {
    return (
        <section className="prop-op-card" data-testid="prop-readiness">
            <header className="prop-op-card__head">
                <h2>START / READINESS</h2>
                <span className="prop-op-badge" data-tone={readiness.ready ? "ok" : "blocked"}>
                    ROOT BLOCKER: {readiness.rootBlocker}
                </span>
            </header>
            <ul className="prop-op-readiness" data-testid="prop-readiness-rows">
                {readiness.rows.map((row) => (
                    <li key={row.key} data-tone={tone(row.state)}>
                        <span>{row.label}</span>
                        <strong>{row.state}</strong>
                    </li>
                ))}
            </ul>
            <p className="prop-op-muted">{readiness.rootBlockerLabel}</p>
            {readiness.blockers.length > 0 && (
                <details className="prop-op-details" data-testid="prop-readiness-blockers">
                    <summary>停止理由の詳細（{readiness.blockers.length}）</summary>
                    <ul>{readiness.blockers.map((b) => <li key={b.code}><code>{b.code}</code> — {b.label}</li>)}</ul>
                </details>
            )}
        </section>
    );
}

/* ------------------------------------------------------- D7 execution control */

function ExecutionControl({ control, onStartBot, onStopBot, pending, error }) {
    const [confirmation, setConfirmation] = useState(null);
    const confirm = () => {
        const action = confirmation;
        setConfirmation(null);
        if (action === "START") onStartBot?.();
        if (action === "STOP") onStopBot?.();
    };
    return (
        <section className="prop-op-card" data-testid="prop-execution-control">
            <header className="prop-op-card__head">
                <h2>EXECUTION CONTROL</h2>
                <span className="prop-op-badge">{control.bot.stateText}</span>
            </header>

            <div className="prop-op-control-group">
                <h3>BOT</h3>
                <div className="prop-op-actions">
                    <button
                        type="button"
                        className="prop-op-button"
                        data-testid="prop-bot-start"
                        disabled={pending || !control.bot.canStart}
                        title={control.bot.startBlocker ?? undefined}
                        onClick={() => setConfirmation("START")}
                    >
                        START PROP BOT
                    </button>
                    <button
                        type="button"
                        className="prop-op-button prop-op-button--danger"
                        data-testid="prop-bot-stop"
                        disabled={pending || !control.bot.canStop}
                        onClick={() => setConfirmation("STOP")}
                    >
                        STOP PROP BOT
                    </button>
                </div>
                {control.bot.startBlocker && (
                    <p className="prop-op-blocker" data-testid="prop-bot-blocker">{control.bot.startBlocker}</p>
                )}
            </div>

            <div className="prop-op-control-group">
                <h3>MANUAL</h3>
                <div className="prop-op-actions">
                    {control.manual.actions.map((action) => (
                        <button
                            key={action}
                            type="button"
                            className="prop-op-button prop-op-button--disabled"
                            data-testid={`prop-manual-${action.split(" ")[0].toLowerCase()}`}
                            disabled
                            title={control.manual.reason}
                        >
                            {action}
                        </button>
                    ))}
                </div>
                {control.manual.checks?.length ? (
                    <details className="prop-op-details" data-testid="prop-manual-checks-details">
                        <summary data-testid="prop-manual-checks-summary">
                            {control.manual.checksSummary}
                        </summary>
                        <ul className="prop-op-checklist" data-testid="prop-manual-checks">
                            {control.manual.checks.map((check) => (
                                <li key={check.name} data-state={check.state} title={check.code || undefined}>
                                    {check.label}: {check.state}
                                    {check.code ? ` (${check.code})` : ""}
                                </li>
                            ))}
                        </ul>
                    </details>
                ) : null}
                <p className="prop-op-blocker" data-testid="prop-manual-blocker">
                    {control.manual.available ? control.manual.stateText : control.manual.reason}
                </p>
            </div>

            <dl className="prop-op-grid prop-op-grid--tight">
                <Row label="CONTROL AUTHORITY" value={control.common.controlAuthority} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="RUNTIME ACCOUNT" value={control.common.runtimeAccount} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="EXECUTION LOCK" value={control.common.executionLock} state={control.common.executionLock === "LOCKED" ? PROP_OP_STATE.BLOCKED : PROP_OP_STATE.UNKNOWN} />
            </dl>

            {error && <p className="prop-op-error" role="alert" data-testid="prop-bot-error">{error}</p>}

            {confirmation && (
                <div className="prop-op-confirm" role="dialog" aria-modal="true" aria-label="PROP BOT confirmation" data-testid="prop-bot-confirm">
                    <h4>{confirmation === "START" ? "PROP BOT を開始しますか" : "PROP BOT を停止しますか"}</h4>
                    <p>
                        {confirmation === "START"
                            ? "保存済み設定とRuntime権限に対して開始を要求します。実行権限はBackendが判定します。"
                            : "自動売買を停止し、実行権限を解除します。建玉の強制決済は行いません。"}
                    </p>
                    <div className="prop-op-actions">
                        <button type="button" className="prop-op-button" onClick={confirm} data-testid="prop-bot-confirm-execute">
                            確認して{confirmation}
                        </button>
                        <button type="button" className="prop-op-button prop-op-button--secondary" onClick={() => setConfirmation(null)} data-testid="prop-bot-confirm-cancel">
                            キャンセル
                        </button>
                    </div>
                </div>
            )}
        </section>
    );
}

/* --------------------------------------------------- D8 position / open orders */

function PositionOrders({ position }) {
    return (
        <section className="prop-op-card" data-testid="prop-position-orders">
            <header className="prop-op-card__head"><h2>POSITION / OPEN ORDERS</h2></header>
            <dl className="prop-op-grid prop-op-grid--tight">
                <Row label="建玉状態" value={position.positionState} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="数量" value={position.quantity} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="建値" value={position.entryPrice} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="含み損益" value={position.unrealizedPnl} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="建玉数" value={position.positionsCount} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="通常注文数" value={position.openOrdersCount} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="条件注文取得" value={position.conditionalOrdersCompleteness} state={position.flatIsAbsolute ? PROP_OP_STATE.READY : PROP_OP_STATE.UNAVAILABLE} />
                <Row label="FLAT主張" value={position.flatClaim} state={position.flatIsAbsolute ? PROP_OP_STATE.READY : PROP_OP_STATE.UNAVAILABLE} />
                <Row label="未解決注文" value={position.pendingOrder} state={PROP_OP_STATE.UNKNOWN} />
            </dl>
            <p className="prop-op-muted" data-testid="prop-position-note">{position.note}</p>
        </section>
    );
}

/* ------------------------------------------------------------ D9 trading cycle */

function TradingCycle({ cycle }) {
    return (
        <section className="prop-op-card" data-testid="prop-trading-cycle">
            <header className="prop-op-card__head">
                <h2>TRADING CYCLE</h2>
                <span className="prop-op-badge" data-tone={tone(cycle.state)}>{cycle.state}</span>
            </header>
            <dl className="prop-op-grid prop-op-grid--tight">
                <Row label="Stage" value={cycle.stage} state={cycle.state === PROP_OP_STATE.NOT_REACHED ? PROP_OP_STATE.NOT_REACHED : PROP_OP_STATE.UNKNOWN} />
                <Row label="Cycle ID" value={cycle.cycleId ?? "—"} state={PROP_OP_STATE.UNKNOWN} />
                <Row label="Root Blocker" value={cycle.rootBlocker} state={PROP_OP_STATE.UNKNOWN} />
            </dl>
            {cycle.note && <p className="prop-op-muted">{cycle.note}</p>}
        </section>
    );
}

/* --------------------------------------------------- D10 technical details */

function TechnicalDetails({ details }) {
    return (
        <section className="prop-op-card prop-op-card--technical" data-testid="prop-technical-details">
            <header className="prop-op-card__head"><h2>HISTORICAL / TECHNICAL DETAILS</h2></header>
            <ul className="prop-op-warnings" data-testid="prop-safety-warnings">
                {details.mustRemainVisible.map((line) => <li key={line}>{line}</li>)}
            </ul>
            <details className="prop-op-details" data-testid="prop-technical-disclosure">
                <summary>保存観測・来歴・技術情報を開く</summary>
                <dl className="prop-op-grid prop-op-grid--tight">
                    <Row label="観測日時" value={details.observation.observedAt ?? "—"} state={PROP_OP_STATE.HISTORICAL} />
                    <Row label="Challenge ID" value={details.observation.challengeIdentity ?? "—"} state={PROP_OP_STATE.HISTORICAL} />
                    <Row label="観測Scope" value={details.observation.observationScope ?? "—"} state={PROP_OP_STATE.HISTORICAL} />
                    <Row label="保存スナップショット" value={details.provenance?.snapshotSha256 ?? "—"} state={PROP_OP_STATE.UNAVAILABLE} />
                    <Row label="Runtime Authority" value={details.authority?.runtimeAuthority ?? "—"} state={PROP_OP_STATE.UNKNOWN} />
                    <Row label="Data Gating" value={details.dataGating?.status ?? "—"} state={PROP_OP_STATE.UNKNOWN} />
                </dl>
            </details>
        </section>
    );
}

/* ------------------------------------------------------------------ compose */

export default function PropOperationalDashboard({
    view,
    onSelectAccount = () => {},
    onOpenAccountStatus = () => {},
    onStartBot = () => {},
    onStopBot = () => {},
    botPending = false,
    botError = null,
}) {
    if (!view) {
        return (
            <section className="prop-op" data-testid="prop-operational-dashboard">
                <p className="prop-op-muted">PROP 運用情報を読み込み中です。</p>
            </section>
        );
    }
    return (
        <div className="prop-op" data-testid="prop-operational-dashboard">
            <GlobalHeader header={view.globalHeader} />
            <div className="prop-op-grid-layout">
                <TradingAccount
                    account={view.tradingAccount}
                    onSelectAccount={onSelectAccount}
                    onOpenAccountStatus={onOpenAccountStatus}
                />
                <ChallengeProgress progress={view.challengeProgress} />
                <ExecutionControl
                    control={view.executionControl}
                    onStartBot={onStartBot}
                    onStopBot={onStopBot}
                    pending={botPending}
                    error={botError}
                />
                <Readiness readiness={view.readiness} />
                <PositionOrders position={view.positionOrders} />
                <TradingCycle cycle={view.tradingCycle} />
            </div>
            <TradeSettings settings={view.tradeSettings} />
            <FinalPreparation preparation={view.finalPreparation} />
            <TechnicalDetails details={view.technicalDetails} />
        </div>
    );
}
