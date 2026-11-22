import { MONEY_MANAGEMENT_CONFIGURATION_SECTION } from "../../features/money-management/view/moneyManagementInteractionViewModel.js";
import MoneyManagementConfigurationCard from "./MoneyManagementConfigurationCard";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function readValue(source, key) {
    const value = source?.[key];
    return value === null || value === undefined || value === "" ? null : value;
}

function AccordionCard({ children, icon = "MM", meta = null, open = false, state = {}, summary = null, title }) {
    return (
        <details className="mm-config-accordion" open={open}>
            <summary>
                <span className="mm-config-card-heading">
                    <span aria-hidden="true" className="mm-config-card-icon">{icon}</span>
                    <span><strong>{title}</strong>{summary && <small>{summary}</small>}</span>
                </span>
                <span className="mm-accordion-meta">
                    <span>{state.mode ?? "READ ONLY"}</span>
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
            <AccordionCard
                icon="01"
                meta={`REV ${interaction.configuration.revision}`}
                state={headerState}
                summary={`Risk ${readValue(configuration, "riskPerTradePercent") ?? "UNKNOWN"}% / Daily ${readValue(configuration, "dailyBlockPercent") ?? "UNKNOWN"}% / DD ${readValue(configuration, "maximumDrawdownPercent") ?? "UNKNOWN"}%`}
                title="BASIC MM"
            >
                <MoneyManagementConfigurationCard
                    authoritativeConfiguration={configuration}
                    draft={draft}
                    interaction={interaction}
                    onDraftChange={moneyManagement.updateConfigurationDraft}
                    onReset={moneyManagement.resetConfigurationDraft}
                    onSave={moneyManagement.saveConfiguration}
                    sections={[MONEY_MANAGEMENT_CONFIGURATION_SECTION.CORE]}
                    title="BASIC MM"
                />
            </AccordionCard>

            <AccordionCard
                icon="02"
                summary={configuration?.smallAccountMinimumContractMode === true ? "Minimum contract profile configured ON" : "Minimum contract profile configured OFF"}
                meta={configuration?.smallAccountMinimumContractMode === true
                    ? "CONFIGURED ON / EFFECTIVE UNKNOWN"
                    : "CONFIGURED OFF"}
                state={{ ...headerState, mode: configuration?.smallAccountMinimumContractMode === true ? "ON" : "OFF" }}
                title="SMALL ACCOUNT MM"
            >
                <MoneyManagementConfigurationCard
                    authoritativeConfiguration={configuration}
                    draft={draft}
                    interaction={interaction}
                    onDraftChange={moneyManagement.updateConfigurationDraft}
                    onReset={moneyManagement.resetConfigurationDraft}
                    onSave={moneyManagement.saveConfiguration}
                    sections={[MONEY_MANAGEMENT_CONFIGURATION_SECTION.SMALL_ACCOUNT]}
                    title="SMALL ACCOUNT MM"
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
                icon="03"
                meta="CALCULATOR IN SIMULATION TAB"
                summary={`Notional ${readValue(configuration, "maximumPositionNotional") ?? "UNKNOWN"} USDT / Leverage ${readValue(configuration, "maximumLeverage") ?? "UNKNOWN"}x`}
                title="POSITION SIZING"
            >
                <MetricList rows={positionRows} />
                <p className="mm-current-field__note">
                    Position Size CalculatorはSIMULATIONタブへ移設しました。
                    ここでは設定上限とRuntimeの推奨値をREAD-ONLYで表示します。
                </p>
            </AccordionCard>

            <AccordionCard icon="04" meta="NOT IMPLEMENTED" summary="READ ONLY / NOT_CONNECTED" title="KELLY CRITERION">
                <UnavailableFeature
                    description="Kelly allocation is not exposed or applied by the current MM backend. No Kelly fraction is calculated or shown."
                    id="kelly"
                />
            </AccordionCard>

            <AccordionCard icon="05" meta="NOT IMPLEMENTED" summary="READ ONLY / NOT_CONNECTED" title="BALSARA RISK OF RUIN">
                <UnavailableFeature
                    description="Balsara risk of ruin is not implemented/calibrated. A probability is not displayed."
                    id="balsara"
                />
            </AccordionCard>

            <AccordionCard
                icon="06"
                meta={`${survival.groups.length} GROUPS`}
                summary={`Remaining budget ${readValue(status?.metrics, "riskBudgetRemaining") ?? "UNKNOWN"} USDT / ${status?.riskState ?? "UNKNOWN"}`}
                title="ACCOUNT SURVIVAL MM"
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

            <AccordionCard icon="07" meta="READ-ONLY" summary="Compounding plus unexposed controls" title="ADVANCED MM">
                <MetricList rows={advancedRows} />
                <p className="mm-current-field__note">
                    Backend config responseに存在しない高度設定はUNKNOWNです。
                    保存契約を変更せずに新しい制御を有効化しません。
                </p>
            </AccordionCard>
        </section>
    );
}
