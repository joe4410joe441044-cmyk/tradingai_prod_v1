import { useOptionalHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";

export default function ProviderScopeNotice() {
    const operator = useOptionalHyroTrialOperator();
    const isProp = operator?.enabled === true && operator?.accountMode === "HYRO";
    if (!isProp) return null;
    return (
        <aside className="mi-provider-scope-notice" data-testid="mi-provider-scope-notice" role="status">
            <strong>PROP / HyroTrader</strong>
            <span>KuCoin市場分析・AI分析は通常口座専用 / NORMAL-only. Not PROP market data or execution authority.</span>
        </aside>
    );
}
