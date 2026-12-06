import { MM_PROFILE } from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";

const UNKNOWN = new Set([null, undefined, "", "UNKNOWN"]);

function value(value, unit = "") {
    if (UNKNOWN.has(value)) return "UNKNOWN";
    return `${value}${unit ? ` ${unit}` : ""}`;
}

function currentField(current, key) {
    return current?.fields?.find((field) => field.key === key) ?? {};
}

function toneFor(text) {
    if (["ON", "READY", "ALLOW", "PAPER", "LIVE"].includes(text)) return "safe";
    if (["OFF", "BLOCKED", "STOPPED", "BLOCK"].includes(text)) return "danger";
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

export default function MoneyManagementPriorityStatus({ configuration, current, profile, status }) {
    const isProp = profile === MM_PROFILE.PROP_CHALLENGE;
    const runtimeCurrent = current?.freshness === "FRESH";
    const risk = currentField(current, "riskPerTrade");
    const daily = currentField(current, "dailyLoss");
    const drawdown = currentField(current, "maximumDrawdown");
    const effectiveRules = configuration?.authority?.effectiveRules;
    const activeRules = isProp
        ? "UNKNOWN"
        : Array.isArray(effectiveRules)
            ? String(effectiveRules.length)
            : configuration?.enabled === false ? "0" : "UNKNOWN";
    const mmStatus = isProp
        ? "NOT CONNECTED"
        : typeof configuration?.enabled === "boolean"
            ? (configuration.enabled ? "ON" : "OFF")
            : "UNKNOWN";
    const tradingStatus = isProp
        ? "UNKNOWN"
        : current?.entryPermission === "ALLOW"
            ? "READY"
            : current?.entryPermission === "BLOCK" ? "BLOCKED" : "UNKNOWN";
    const capital = runtimeCurrent ? status?.metrics?.equity : null;
    const mode = ["PAPER", "LIVE"].includes(status?.mode) ? status.mode : "UNKNOWN";
    const rootBlocker = current?.rootBlocker && current.rootBlocker !== "NONE"
        ? current.rootBlocker
        : tradingStatus === "READY" ? "NONE" : "UNKNOWN";

    return (
        <section aria-label="Money Management priority status" className="mm-priority-status">
            <header>
                <div>
                    <p>MONEY MANAGEMENT · CURRENT DECISION VIEW</p>
                    <h1>{isProp ? "PROP CHALLENGE" : "NORMAL TRADING"}</h1>
                </div>
                <span data-tone={toneFor(tradingStatus)}>TRADING {tradingStatus}</span>
            </header>
            <dl className="mm-priority-status__grid">
                <StatusItem detail="SAVED CONFIGURATION" label="MM STATUS" value={mmStatus} />
                <StatusItem detail="EXECUTION ENTRY AUTHORITY" label="TRADING STATUS" value={tradingStatus} />
                <StatusItem detail="RUNTIME MODE" label="MODE" value={isProp ? "UNKNOWN" : mode} />
                <StatusItem detail={runtimeCurrent ? "CURRENT RUNTIME" : "CURRENT RUNTIME UNAVAILABLE"} label="ACCOUNT CAPITAL" value={value(capital, "USDT")} />
                <StatusItem detail="SAVED / EFFECTIVE SHOWN SEPARATELY" label="RISK PER TRADE" value={value(risk.configured, risk.unit)} />
                <StatusItem detail="CURRENT LOSS IS NEVER INFERRED" label="DAILY LOSS LIMIT" value={value(daily.configured, daily.unit)} />
                <StatusItem detail="CURRENT / LIMIT IN OVERVIEW GAUGE" label="MAXIMUM DRAWDOWN" value={value(drawdown.configured, drawdown.unit)} />
                <StatusItem detail="EFFECTIVE RULE AUTHORITY" label="ACTIVE MM RULES" value={activeRules} />
            </dl>
            <div className="mm-priority-status__blocker" data-tone={rootBlocker === "NONE" ? "safe" : "danger"}>
                <span>ROOT BLOCKER</span>
                <strong>{rootBlocker}</strong>
                <small>MM OFFはTRADING READYを意味しません。Execution Authorityを常に優先します。</small>
            </div>
        </section>
    );
}
