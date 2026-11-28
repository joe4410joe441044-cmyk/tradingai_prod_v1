import { useState } from "react";

import { createMoneyManagementMasterStatusViewModel } from "../../features/money-management/view/moneyManagementMasterStatusViewModel.js";

function StatusValue({ value, tone = null }) {
    const text = value === null || value === undefined || value === ""
        ? "UNKNOWN"
        : String(value);
    return (
        <strong
            className={`mm-master-panel__value${text === "UNKNOWN" ? " mm-master-panel__value--unknown" : ""}`}
            data-state={tone ?? text}
        >
            {text}
        </strong>
    );
}

function Row({ field, label, children }) {
    return (
        <div className="mm-master-panel__row" data-field={field}>
            <dt>{label}</dt>
            <dd>{children}</dd>
        </div>
    );
}

export default function MoneyManagementMasterControlStatusPanel({
    displayState,
    isProp = false,
    moneyManagement,
}) {
    const [pendingEnabled, setPendingEnabled] = useState(null);
    const [feedback, setFeedback] = useState(null);
    const configuration = moneyManagement?.configuration ?? null;
    const status = moneyManagement?.status ?? null;
    const viewModel = createMoneyManagementMasterStatusViewModel({
        configuration,
        status,
        displayState,
        isProp,
        isReadOnlyPreview: moneyManagement?.isReadOnlyPreview === true,
    });
    const updating = moneyManagement?.isUpdatingConfiguration === true
        || pendingEnabled !== null;
    const readOnly = moneyManagement?.isReadOnlyPreview === true;
    const canOperate = Boolean(
        configuration
        && !readOnly
        && !updating
        && typeof moneyManagement?.setGlobalEnabled === "function",
    );

    const applyMaster = async (enabled) => {
        if (pendingEnabled !== null) return;
        setFeedback(null);
        setPendingEnabled(enabled);
        try {
            const result = await moneyManagement.setGlobalEnabled(enabled);
            if (result?.ok) {
                setFeedback({
                    tone: "safe",
                    text: "SAVED（保存済み）— Runtime APPLIEDは別途確認が必要です。",
                });
            } else if (result?.blockedByDraft) {
                setFeedback({
                    tone: "danger",
                    text: "UNSAVED DRAFT（未保存の変更）があります。設定タブで保存または破棄してからMASTERを変更してください。",
                });
            } else if (result?.conflict) {
                setFeedback({
                    tone: "danger",
                    text: "REVISION CONFLICT（Revision競合）— 最新設定を再読み込みしました。再度操作してください。",
                });
            } else if (result?.readOnlyPreview) {
                setFeedback({
                    tone: "unknown",
                    text: "READ ONLY PREVIEW — 保存リクエストは送信されません。",
                });
            } else if (result?.inProgress) {
                setFeedback({
                    tone: "unknown",
                    text: "別のMM操作が実行中です。完了後に再度操作してください。",
                });
            } else {
                setFeedback({
                    tone: "danger",
                    text: "SAVE NOT COMPLETED（保存未完了）— 変更は保存されていません。",
                });
            }
        } catch {
            setFeedback({
                tone: "danger",
                text: "SAVE FAILED（保存失敗）— 変更は保存されていません。",
            });
        } finally {
            setPendingEnabled(null);
        }
    };

    const savedTone = viewModel.savedGlobal.value === "ON"
        ? "safe"
        : viewModel.savedGlobal.value === "OFF"
            ? "caution"
            : "unknown";

    return (
        <section
            aria-label="MM MASTER CONTROL & CURRENT STATUS"
            className="mm-master-panel"
            data-mm-master-profile="NORMAL_TRADING"
            data-testid="mm-master-control-status"
        >
            <header className="mm-master-panel__header">
                <div>
                    <span className="mm-master-panel__eyebrow">NORMAL TRADING</span>
                    <h2>MM MASTER CONTROL &amp; CURRENT STATUS</h2>
                </div>
                <span className="mm-master-panel__chip">
                    SAVED / EFFECTIVE / EXECUTED は別Authority
                </span>
            </header>

            <div className="mm-master-panel__grid">
                <section
                    aria-label="Master control"
                    className="mm-master-panel__column"
                    data-column="master"
                >
                    <h3>MASTER CONTROL</h3>
                    <p className="mm-master-panel__lead">
                        {isProp ? "NORMAL TRADING専用（PROPへは適用しません）" : "NORMAL TRADING MM"}
                    </p>
                    <div
                        aria-label="NORMAL TRADING master control"
                        className="mm-master-panel__switch"
                        role="group"
                    >
                        <button
                            aria-pressed={viewModel.savedGlobal.value === "ON"}
                            data-master-action="ON"
                            disabled={!canOperate}
                            onClick={() => void applyMaster(true)}
                            type="button"
                        >
                            ON
                        </button>
                        <button
                            aria-pressed={viewModel.savedGlobal.value === "OFF"}
                            data-master-action="OFF"
                            disabled={!canOperate}
                            onClick={() => void applyMaster(false)}
                            type="button"
                        >
                            OFF
                        </button>
                    </div>
                    <dl className="mm-master-panel__rows">
                        <Row field="savedMaster" label="SAVED MM">
                            <StatusValue tone={savedTone} value={viewModel.savedGlobal.value} />
                        </Row>
                        <Row field="savedAuthority" label="SAVED AUTHORITY">
                            <StatusValue value={viewModel.savedGlobal.savedState} />
                        </Row>
                        <Row field="operationState" label="OPERATION">
                            <StatusValue
                                value={pendingEnabled !== null
                                    ? "SAVING…"
                                    : viewModel.isReadOnlyPreview
                                        ? "READ ONLY"
                                        : "READY"}
                            />
                        </Row>
                    </dl>
                    {feedback && (
                        <p
                            className="mm-master-panel__feedback"
                            data-tone={feedback.tone}
                            role="status"
                        >
                            {feedback.text}
                        </p>
                    )}
                    {viewModel.savedGlobal.needsReconfirmation && (
                        <p className="mm-master-panel__note" data-tone="danger">
                            保存されたON/OFFが未確認です。設定タブで明示的に選択してください。
                        </p>
                    )}
                </section>

                <section
                    aria-label="Configuration status"
                    className="mm-master-panel__column"
                    data-column="configuration"
                >
                    <h3>CONFIGURATION</h3>
                    <dl className="mm-master-panel__rows">
                        <Row field="savedMm" label="SAVED MM">
                            <StatusValue tone={savedTone} value={viewModel.savedGlobal.value} />
                        </Row>
                        <Row field="configured" label="CONFIGURED RULES">
                            <StatusValue value={viewModel.configuredCount} />
                        </Row>
                        <Row field="unconfigured" label="UNCONFIGURED RULES">
                            <StatusValue value={viewModel.unconfiguredCount} />
                        </Row>
                        <Row field="revision" label="SAVED REVISION">
                            <StatusValue value={viewModel.savedRevision} />
                        </Row>
                        <Row field="lastSaved" label="LAST SAVED">
                            <StatusValue value={viewModel.lastSavedTime} />
                        </Row>
                    </dl>
                </section>

                <section
                    aria-label="Effective rules"
                    className="mm-master-panel__column"
                    data-column="effective"
                >
                    <h3>EFFECTIVE RULES</h3>
                    <dl className="mm-master-panel__rules">
                        {viewModel.primaryRules.map((rule) => (
                            <div
                                className="mm-master-panel__rule"
                                data-rule={rule.key}
                                data-state={rule.state}
                                key={rule.key}
                            >
                                <dt>{rule.label}</dt>
                                <dd>
                                    <span data-state={rule.state}>{rule.state}</span>
                                    {rule.value !== null && (
                                        <small>{rule.value}{rule.unit ?? ""}</small>
                                    )}
                                </dd>
                            </div>
                        ))}
                    </dl>
                    <p className="mm-master-panel__note" data-field="effective-summary">
                        ACTIVE {viewModel.activeRuleCount} / {viewModel.ruleStates.length}
                        {viewModel.otherActiveRuleCount > 0
                            && `（その他 ${viewModel.otherActiveRuleCount}）`}
                    </p>
                </section>

                <section
                    aria-label="Runtime and execution status"
                    className="mm-master-panel__column"
                    data-column="runtime"
                >
                    <h3>RUNTIME / EXECUTION</h3>
                    <dl className="mm-master-panel__rows">
                        <Row field="runtimeState" label="RUNTIME STATE">
                            <StatusValue
                                tone={viewModel.runtimeConnected ? "safe" : "unknown"}
                                value={viewModel.runtimeState}
                            />
                        </Row>
                        <Row field="effectiveRevision" label="EFFECTIVE REVISION">
                            <StatusValue value={viewModel.effectiveRevision} />
                        </Row>
                        <Row field="executionAuthority" label="EXECUTION AUTHORITY">
                            <StatusValue value={viewModel.executionAuthority} />
                        </Row>
                        <Row field="mmBlock" label="MM BLOCK">
                            <StatusValue value={viewModel.mmBlockStatus} />
                        </Row>
                        <Row field="warning" label="WARNING">
                            <StatusValue value={viewModel.warningStatus} />
                        </Row>
                        <Row field="lastVerified" label="LAST VERIFIED">
                            <StatusValue value={viewModel.lastVerifiedTime} />
                        </Row>
                    </dl>
                </section>
            </div>

            <footer className="mm-master-panel__explanation">
                <h3>AUTO EXPLANATION</h3>
                <p data-testid="mm-master-explanation">{viewModel.explanation}</p>
                {viewModel.mismatch && (
                    <p className="mm-master-panel__mismatch" data-tone="danger" role="alert">
                        SAVED / EFFECTIVE 不一致 — 保存RevisionとEffective Revisionを確認してください。
                    </p>
                )}
            </footer>
        </section>
    );
}
