import { MM_PROFILE } from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import {
    resolveActiveRulesDisplay,
    resolveModeDisplay,
    resolveRuntimeMetric,
} from "./moneyManagementControlCenterModel.js";

const UNKNOWN = new Set([null, undefined, "", "UNKNOWN"]);

function value(amount, unit = "") {
    if (UNKNOWN.has(amount)) return "UNKNOWN";
    return `${amount}${unit ? ` ${unit}` : ""}`;
}

function currentField(current, key) {
    return current?.fields?.find((field) => field.key === key) ?? {};
}

function toneFor(text) {
    if (["ON", "READY", "ALLOW"].includes(text)) return "safe";
    if (["OFF", "BLOCKED", "STOPPED", "BLOCK"].includes(text)) return "danger";
    if (["PAPER", "LIVE"].includes(text)) return "info";
    if (["—", "-", "未取得", "確認不可", "UNKNOWN", "NOT CONNECTED"].includes(text)) return "unknown";
    return "unknown";
}

function StatusItem({ label, value: displayValue, detail = null }) {
    return (
        <div className="mm-priority-status__item" data-tone={toneFor(displayValue)}>
            <dt>{label}</dt>
            <dd>{displayValue}</dd>
            {detail && <small>{detail}</small>}
        </div>
    );
}

// Compact status chip. Label and value are separate elements so the status bar
// can never render as one concatenated string (no gap / display collapse), and
// each pair keeps its own badge + semantic tone.
function ControlChip({ label, value: chipValue, tone = "unknown", detail = null }) {
    return (
        <span
            className="mm-control-center__chip"
            data-tone={tone}
            title={detail || undefined}
        >
            <span className="mm-control-center__chip-label">{label}</span>
            <strong className="mm-control-center__chip-value">{chipValue}</strong>
        </span>
    );
}

export default function MoneyManagementPriorityStatus({
    configuration,
    configurationFailed = false,
    current,
    profile,
    reportedMode = null,
    status,
}) {
    const isProp = profile === MM_PROFILE.PROP_CHALLENGE;
    const runtimeCurrent = current?.freshness === "FRESH";
    const risk = currentField(current, "riskPerTrade");
    const daily = currentField(current, "dailyLoss");
    const drawdown = currentField(current, "maximumDrawdown");
    const activeRules = resolveActiveRulesDisplay({
        isProp,
        configuration,
        configurationFailed,
    });
    const mmStatus = isProp
        ? "NOT CONNECTED"
        : typeof configuration?.enabled === "boolean"
            ? (configuration.enabled ? "ON" : "OFF")
            : "UNKNOWN";
    const tradingStatus = isProp
        ? "UNKNOWN"
        : runtimeCurrent && current?.entryPermission === "ALLOW"
            ? "READY"
            : runtimeCurrent && current?.entryPermission === "BLOCK" ? "BLOCKED" : "UNKNOWN";
    const capital = resolveRuntimeMetric(runtimeCurrent && !isProp, status?.metrics?.equity, "USDT");
    const dailyCurrent = resolveRuntimeMetric(runtimeCurrent && !isProp, daily.current, daily.unit);
    const drawdownCurrent = resolveRuntimeMetric(runtimeCurrent && !isProp, drawdown.current, drawdown.unit);
    const modes = resolveModeDisplay(isProp ? "UNKNOWN" : status?.mode, isProp ? "UNKNOWN" : reportedMode);
    const tradingMode = isProp ? "PROP CHALLENGE" : "NORMAL TRADING";
    const rootBlocker = typeof current?.rootBlocker === "string" && current.rootBlocker !== ""
        ? current.rootBlocker
        : "UNKNOWN";
    const showBlocker = rootBlocker !== "NONE" && rootBlocker !== "UNKNOWN";
    // When the runtime is stopped the MM status endpoint has no runtime mode.
    // Show the reported (saved/bot) mode explicitly instead of a bare UNKNOWN,
    // while keeping RUNTIME MODE visible in the chip detail so the two are
    // never conflated.
    const runtimeModeKnown = !isProp && ["PAPER", "LIVE"].includes(status?.mode);
    const reportedModeValue = modes.items.find((item) => item.label === "REPORTED MODE")?.value ?? null;
    const modeSummary = isProp
        ? "UNKNOWN"
        : runtimeModeKnown
            ? (modes.mismatch ? "不一致" : modes.items[0].value)
            : (reportedModeValue ?? "未取得");
    const modeDetail = runtimeModeKnown
        ? modes.items.map((item) => `${item.label}: ${item.value}`).join(" / ")
        : `RUNTIME MODE: ${status?.mode ?? "未取得"} / REPORTED（保存）: ${reportedModeValue ?? "未取得"}`;

    return (
        <section aria-label="MM CONTROL CENTER" className="mm-priority-status mm-control-center">
            <div className="mm-control-center__sticky" aria-label="Compact MM status">
                <strong className="mm-control-center__title">{tradingMode}</strong>
                <ControlChip label="TRADING STATUS" value={tradingStatus} tone={toneFor(tradingStatus)} />
                <ControlChip label="MM STATUS" value={mmStatus} tone={toneFor(mmStatus)} />
                <ControlChip
                    label="MODE"
                    value={modeSummary}
                    tone={runtimeModeKnown ? (modes.mismatch ? "warning" : toneFor(modeSummary)) : "warning"}
                    detail={modeDetail}
                />
                <ControlChip label="ACCOUNT CAPITAL" value={capital} tone={runtimeCurrent && !isProp ? "safe" : "unknown"} />
                <ControlChip label="ACTIVE RULES" value={activeRules.value} detail={activeRules.detail} />
                <ControlChip label="ROOT BLOCKER" value={rootBlocker} tone={showBlocker ? "danger" : "unknown"} />
            </div>
            {isProp && (
                <div className="mm-priority-status__blocker" data-tone="danger">
                    <span>PROP CONTRACT</span>
                    <strong>PROP_CONTRACT_AUTHORITY_NOT_CONNECTED</strong>
                    <small>NORMALの状態・履歴・損益はPROPの実績として使いません。</small>
                </div>
            )}
            <p className="mm-control-center__meaning">MM CONTROL CENTER（資金管理コントロール）。MM OFFはTRADING READYを意味しません。Execution Authorityを常に優先します。</p>
            <details className="mm-control-center__details">
                <summary>詳細状態（重複する内訳）</summary>
            <dl className="mm-priority-status__grid">
                <StatusItem detail="取引Runtimeの入口判定です。未接続のときはREADYにしません。" label="TRADING STATUS" value={tradingStatus} />
                <StatusItem detail="保存済み設定です。Runtime適用済みONではありません。" label="MM STATUS" value={mmStatus} />
                {modes.items.map((item) => (
                    <StatusItem detail={item.detail} key={item.label} label={item.label} value={item.value} />
                ))}
                <StatusItem detail={runtimeCurrent && !isProp ? "CURRENT RUNTIME" : "未接続。実測値は表示しません"} label="ACCOUNT CAPITAL" value={capital} />
                <StatusItem detail="保存値です。Runtimeの実測リスクとは分けて表示します。" label="RISK PER TRADE" value={value(risk.configured, risk.unit)} />
                <StatusItem detail={activeRules.detail} label="ACTIVE MM RULES" value={activeRules.value} />
                <StatusItem detail={daily.configured ? `LIMIT ${value(daily.configured, daily.unit)}` : "CURRENT LOSS IS NEVER INFERRED"} label="DAILY LOSS LIMIT" value={dailyCurrent} />
                <StatusItem detail={drawdown.configured ? `LIMIT ${value(drawdown.configured, drawdown.unit)}` : "CURRENT / LIMIT IN OVERVIEW GAUGE"} label="MAXIMUM DRAWDOWN" value={drawdownCurrent} />
            </dl>
            </details>
            {showBlocker && (
                <div className="mm-priority-status__blocker" data-tone="danger">
                    <span>ROOT BLOCKER（取引停止の原因）</span>
                    <strong>{rootBlocker}</strong>
                    <small>重大な停止理由です。技術コードの詳細はAuthority Detailsにあります。</small>
                </div>
            )}
        </section>
    );
}
