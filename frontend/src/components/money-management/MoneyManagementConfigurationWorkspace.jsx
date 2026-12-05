import { useState } from "react";

import { MONEY_MANAGEMENT_CONFIGURATION_SECTION } from "../../features/money-management/view/moneyManagementInteractionViewModel.js";
import MoneyManagementConfigurationCard from "./MoneyManagementConfigurationCard";
import MoneyManagementGlobalAuthorityCard from "./MoneyManagementGlobalAuthorityCard";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function readValue(source, key) {
    const value = source?.[key];
    return value === null || value === undefined || value === "" ? null : value;
}

function AccordionCard({ cardId, children, icon = "MM", meta = null, open = false, state = {}, summary = null, title, titleJa }) {
    return (
        <details className="mm-config-accordion" data-config-card={cardId} open={open}>
            <summary>
                <span className="mm-config-card-heading">
                    <span aria-hidden="true" className="mm-config-card-icon">{icon}</span>
                    <span><strong>{title}</strong>{titleJa && <small>（{titleJa}）</small>}{summary && <small>{summary}</small>}</span>
                </span>
                <span className="mm-accordion-meta">
                    <span data-state={String(state.mode ?? "READ ONLY").replaceAll(" ", "_")}>{state.mode ?? "READ ONLY"}</span>
                    <span>ZONE {state.zone ?? "UNKNOWN"}</span>
                    <span>WARN {state.warningCount ?? 0}</span>
                    <span>BLOCK {state.blocked ? "YES" : "NO"}</span>
                    {state.dirty && <span>UNSAVED</span>}
                    {meta && <span>{meta}</span>}
                </span>
            </summary>
            <div className="mm-config-accordion__body">{children}</div>
        </details>
    );
}

function MetricList({ rows }) {
    return (
        <dl className="mm-metric-list">
            {rows.map(([label, value, unit]) => (
                <div className="mm-metric-row" key={label}>
                    <dt>{label}</dt>
                    <dd className={value === null ? "mm-value--unavailable" : ""}>
                        {value === null ? "UNKNOWN" : String(value)}
                        {value !== null && unit && <small>{unit}</small>}
                    </dd>
                </div>
            ))}
        </dl>
    );
}

function UnavailableFeature({ description, id }) {
    return (
        <div className="mm-unavailable-feature" data-feature={id}>
            <MoneyManagementZoneBadge label="NOT AVAILABLE" zone="UNKNOWN" />
            <p>{description}</p>
            <p className="mm-current-field__note">
                未実装のBackend制御を実装済みとして表示しません。
            </p>
        </div>
    );
}

export default function MoneyManagementConfigurationWorkspace({
    configuration,
    draft,
    interaction,
    moneyManagement,
    status,
    survival,
}) {
    const [footerFeedback, setFooterFeedback] = useState(null);
    const positionRows = [
        ["Maximum Position Notional", readValue(configuration, "maximumPositionNotional"), "USDT"],
        ["Maximum Leverage", readValue(configuration, "maximumLeverage"), "x"],
        ["Total Exposure Limit", readValue(configuration, "totalExposurePercent"), "%"],
        ["Single Symbol Exposure", readValue(configuration, "singleSymbolExposurePercent"), "%"],
        ["Recommended Notional (Runtime)", readValue(status?.metrics, "recommendedPositionNotional"), "USDT"],
        ["Recommended Quantity (Runtime)", readValue(status?.metrics, "recommendedPositionQuantity"), null],
    ];
    const headerState = {
        mode: configuration?.enabled === true ? "ON" : configuration?.enabled === false ? "OFF" : "UNKNOWN",
        zone: status?.riskState ?? "UNKNOWN",
        warningCount: Array.isArray(status?.warningReasons) ? status.warningReasons.length : 0,
        blocked: Array.isArray(status?.blockReasons) && status.blockReasons.length > 0,
        dirty: interaction.configuration.dirty,
    };
    const dirty = interaction.configuration.dirty;
    const fieldErrorCount = Object.keys(interaction.configuration.fieldErrors ?? {}).length;
    const previewChanges = () => setFooterFeedback(dirty
        ? "UNSAVED CHANGES（未保存の変更）— 編集内容はOverviewの効果予測にも反映されます。"
        : "NO UNSAVED CHANGES（未保存の変更なし）");
    const validate = () => setFooterFeedback(fieldErrorCount === 0
        ? "VALIDATION PASS（検証成功）— 保存とRuntime適用は別状態です。"
        : "VALIDATION BLOCKED（検証不可）— " + fieldErrorCount + " field error(s)");
    const save = async () => {
        const result = await moneyManagement.saveConfiguration();
        setFooterFeedback(result?.ok
            ? "SAVED（保存済み）— Runtime APPLIEDは別途確認が必要です。"
            : result?.readOnlyPreview
                ? "READ ONLY PREVIEW（閲覧専用Preview）— 保存リクエストは送信されません。"
                : "SAVE NOT COMPLETED（保存未完了）");
    };

    const advancedRows = [
        ["Maximum Leverage", readValue(configuration, "maximumLeverage"), "x"],
        ["Maximum Position Notional", readValue(configuration, "maximumPositionNotional"), "USDT"],
        ["Compounding", configuration?.compoundingEnabled === true
            ? "ON"
            : configuration?.compoundingEnabled === false ? "OFF" : null, null],
        ["Slippage Reserve", null, "%"],
        ["Multi Bot", null, null],
        ["Profile", readValue(configuration, "source"), null],
    ];

    return (
        <section
            aria-label="NORMAL TRADING Money Management configuration"
            className="mm-config-workspace"
        >
            <MoneyManagementGlobalAuthorityCard
                configuration={configuration}
                draft={draft}
                moneyManagement={moneyManagement}
            />
            <div className="mm-normal-config-status" role="status">
                <div>
                    <span>CONFIGURATION TARGET（設定対象）</span>
                    <strong>NORMAL TRADING</strong>
                </div>
                <div>
                    <span>SAVE STATUS（保存状態）</span>
                    <strong data-state={dirty ? "UNSAVED" : "SAVED"}>{dirty ? "UNSAVED" : "SAVED"} · REV {interaction.configuration.revision}</strong>
                </div>
                <div>
                    <span>RUNTIME EFFECTIVE（実行時適用）</span>
                    <strong data-state="UNKNOWN">UNKNOWN</strong>
                </div>
                <div>
                    <span>EDITING AUTHORITY（編集権限）</span>
                    <strong>{moneyManagement.isReadOnlyPreview ? "READ ONLY PREVIEW" : "BACKEND AUTHORITY"}</strong>
                </div>
                <div>
                    <span>RISK STATE（リスク状態）</span>
                    <strong data-state={status?.riskState ?? "UNKNOWN"}>{status?.riskState ?? "UNKNOWN"}</strong>
                </div>
            </div>

            <div className="mm-config-group-heading" data-config-group-heading="active">
                <div>
                    <span>GROUP 1</span>
                    <h2>RISK CONTROL</h2>
                </div>
                <p>日次・週次・月次損失、最大DD、取引リスクをDraftで編集</p>
            </div>

            <AccordionCard
                cardId="basic-mm"
                icon="01"
                meta={`REV ${interaction.configuration.revision}`}
                state={headerState}
                summary={`Risk ${readValue(configuration, "riskPerTradePercent") ?? "UNKNOWN"}% / Daily ${readValue(configuration, "dailyBlockPercent") ?? "UNKNOWN"}% / DD ${readValue(configuration, "maximumDrawdownPercent") ?? "UNKNOWN"}%`}
                title="RISK CONTROL" titleJa="リスク制御"
            >
                <MoneyManagementConfigurationCard
                    authoritativeConfiguration={configuration}
                    draft={draft}
                    interaction={interaction}
                    onDraftChange={moneyManagement.updateConfigurationDraft}
                    onReset={moneyManagement.resetConfigurationDraft}
                    onSave={moneyManagement.saveConfiguration}
                    sections={[MONEY_MANAGEMENT_CONFIGURATION_SECTION.CORE]}
                    showActions={false}
                    title="RISK CONTROL" titleJa="リスク制御"
                />
            </AccordionCard>

            <div className="mm-config-group-heading" data-config-group-heading="capital">
                <div>
                    <span>GROUP 2</span>
                    <h2>CAPITAL &amp; SIZING</h2>
                </div>
                <p>資本基準、ポジション上限、高度設定</p>
            </div>

            <AccordionCard
                cardId="small-account-mm"
                icon="02"
                summary={configuration?.smallAccountMinimumContractMode === true ? "Minimum contract profile configured ON" : "Minimum contract profile configured OFF"}
                meta={configuration?.smallAccountMinimumContractMode === true
                    ? "CONFIGURED ON / EFFECTIVE UNKNOWN"
                    : "CONFIGURED OFF"}
                state={{ ...headerState, mode: configuration?.smallAccountMinimumContractMode === true ? "ON" : "OFF" }}
                title="SMALL ACCOUNT MM" titleJa="少額口座MM"
            >
                <MoneyManagementConfigurationCard
                    authoritativeConfiguration={configuration}
                    draft={draft}
                    interaction={interaction}
                    onDraftChange={moneyManagement.updateConfigurationDraft}
                    onReset={moneyManagement.resetConfigurationDraft}
                    onSave={moneyManagement.saveConfiguration}
                    sections={[MONEY_MANAGEMENT_CONFIGURATION_SECTION.SMALL_ACCOUNT]}
                    showActions={false}
                    title="SMALL ACCOUNT MM" titleJa="少額口座MM"
                />
                <div className="mm-operation-notice">
                    <strong>CONFIGURED ≠ EFFECTIVE</strong>
                    <p>
                        実装上の適用条件は LIVE + MANUAL + loop OFF +
                        minimum contract fallback です。BOT向けの設定ではありません。
                        専用Runtime契約が未実装のため EFFECTIVE は UNKNOWN です。
                    </p>
                </div>
            </AccordionCard>

            <AccordionCard
                cardId="position-sizing"
                icon="03"
                meta="CALCULATOR IN SIMULATION TAB"
                summary={`Notional ${readValue(configuration, "maximumPositionNotional") ?? "UNKNOWN"} USDT / Leverage ${readValue(configuration, "maximumLeverage") ?? "UNKNOWN"}x`}
                title="POSITION SIZING" titleJa="ポジションサイズ"
            >
                <MetricList rows={positionRows} />
                <p className="mm-current-field__note">
                    Position Size CalculatorはSIMULATIONタブへ移設しました。
                    ここでは設定上限とRuntimeの推奨値をREAD-ONLYで表示します。
                </p>
            </AccordionCard>

            <div className="mm-config-group-heading" data-config-group-heading="analytics">
                <div>
                    <span>GROUP 3</span>
                    <h2>ADVANCED MM / FUTURE</h2>
                </div>
                <p>未実装の分析機能。現在はREAD ONLY / NOT IMPLEMENTED</p>
            </div>

            <AccordionCard cardId="kelly-criterion" icon="04" meta="NOT IMPLEMENTED" summary="READ ONLY / NOT_CONNECTED" title="KELLY CRITERION" titleJa="ケリー基準">
                <UnavailableFeature
                    description="Kelly allocation is not exposed or applied by the current MM backend. No Kelly fraction is calculated or shown."
                    id="kelly"
                />
            </AccordionCard>

            <AccordionCard cardId="balsara-risk-of-ruin" icon="05" meta="NOT IMPLEMENTED" summary="READ ONLY / NOT_CONNECTED" title="BALSARA RISK OF RUIN" titleJa="バルサラ破産確率">
                <UnavailableFeature
                    description="Balsara risk of ruin is not implemented/calibrated. A probability is not displayed."
                    id="balsara"
                />
            </AccordionCard>

            <AccordionCard
                cardId="account-survival-mm"
                icon="06"
                meta={`${survival.groups.length} GROUPS`}
                summary={`Remaining budget ${readValue(status?.metrics, "riskBudgetRemaining") ?? "UNKNOWN"} USDT / ${status?.riskState ?? "UNKNOWN"}`}
                title="ACCOUNT SURVIVAL MM" titleJa="口座存続MM"
            >
                <p className="mm-current-field__note">
                    NORMALでは任意の予防的MM。PROPでは主要な内部防御機能として
                    位置づけますが、PROP Authorityは未接続です。
                    SURVIVAL BUDGET / DEFENSIVE の閾値はBASIC MMカードで編集できます。
                    未公開項目はREAD-ONLY/UNKNOWNとして表示し、Runtime適用済みとは
                    表示しません。
                </p>
                <div className="mm-survival-grid">
                    {survival.groups.map((group, index) => (
                        <details className="mm-survival-group" key={group.id} open={index === 0}>
                            <summary><span>{group.label}</span><small>{group.runtimeApplied}</small></summary>
                            <div className="mm-survival-group__body">
                            <dl>
                                {group.rows.map((row) => (
                                    <div key={`${group.id}-${row.label}`}>
                                        <dt>{row.label}</dt>
                                        <dd className={row.value === "UNKNOWN"
                                            ? "mm-value--unavailable"
                                            : ""}>
                                            {row.value}
                                            {row.value !== "UNKNOWN" && row.unit && (
                                                <small>{row.unit}</small>
                                            )}
                                        </dd>
                                    </div>
                                ))}
                            </dl>
                            <p className="mm-current-field__meta">
                                EDITABLE {group.editable} · SAVE {group.saveTarget}
                            </p>
                            <p className="mm-current-field__meta">
                                RUNTIME {group.runtimeApplied} · SOURCE {group.rows[0]?.source}
                                {" / "}{group.rows[0]?.freshness}
                            </p>
                            </div>
                        </details>
                    ))}
                </div>
            </AccordionCard>

            <AccordionCard
                cardId="emergency-fail-closed"
                icon="07"
                meta="RUNTIME AUTHORITY · READ ONLY"
                summary="Emergency Stop / Authority / fail-closed boundaries"
                state={{ ...headerState, mode: "READ ONLY" }}
                title="EMERGENCY / FAIL-CLOSED" titleJa="緊急停止・安全側制御"
            >
                <div className="mm-operation-notice mm-operation-notice--danger">
                    <strong>EXECUTION SAFETY IS NOT CONFIGURED HERE</strong>
                    <p>
                        Emergency Stop、Execution Authority、Pending Order Guard、Position Guardは
                        独立したRuntime Authorityです。この画面は状態を推測せず、MM設定保存で解除・上書きしません。
                    </p>
                    <MoneyManagementZoneBadge label={headerState.blocked ? "BLOCKED" : "AUTHORITY CHECK REQUIRED"} zone={headerState.blocked ? "DANGER_ZONE" : "UNKNOWN"} />
                </div>
            </AccordionCard>

            <AccordionCard cardId="advanced-mm" icon="08" meta="READ-ONLY" summary="Compounding plus unexposed controls" title="ADVANCED MM" titleJa="高度資金管理">
                <MetricList rows={advancedRows} />
                <p className="mm-current-field__note">
                    Backend config responseに存在しない高度設定はUNKNOWNです。
                    保存契約を変更せずに新しい制御を有効化しません。
                </p>
            </AccordionCard>

            <footer className="mm-configuration-footer" aria-label="Configuration actions">
                <div>
                    <strong>EDITING SUMMARY（編集中の変更）</strong>
                    <span>{dirty ? "UNSAVED（未保存）" : "SAVED（保存済み）"} · ERRORS {fieldErrorCount}</span>
                </div>
                <div className="mm-action-row">
                    <button disabled={!dirty} onClick={moneyManagement.resetConfigurationDraft} type="button">RESET（保存値へ戻す）</button>
                    <button disabled={!dirty} onClick={moneyManagement.resetConfigurationDraft} type="button">DISCARD CHANGES（変更を破棄）</button>
                    <button onClick={previewChanges} type="button">PREVIEW CHANGES（変更をプレビュー）</button>
                    <button onClick={validate} type="button">VALIDATE（設定を検証）</button>
                    <button disabled={moneyManagement.isReadOnlyPreview || Boolean(interaction.configuration.saveDisabledReason)} onClick={() => void save()} type="button">{moneyManagement.isReadOnlyPreview ? "SAVE DISABLED IN PREVIEW" : "SAVE CONFIGURATION（設定を保存）"}</button>
                </div>
                {footerFeedback && <p aria-live="polite">{footerFeedback}</p>}
            </footer>
        </section>
    );
}
