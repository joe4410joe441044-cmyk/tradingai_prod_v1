import { useOptionalHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { ACCOUNT_MODE, resolveProviderContext } from "../../features/market-selection/providerMarketSelection.js";

// WORK-FF-03-R1: the scope notice must not claim that the shared market
// observation architecture is NORMAL-only. Public observations are read-only and
// are not PROP instrument authority; the NORMAL-scope views are the order book,
// trades, replay and AI panels. The provider name follows the resolved account
// context rather than assuming every PROP account is HyroTrader.
export default function ProviderScopeNotice() {
    const operator = useOptionalHyroTrialOperator();
    const isProp = operator?.enabled === true && operator?.accountMode === "HYRO";
    if (!isProp) return null;
    const context = resolveProviderContext(ACCOUNT_MODE.PROP);
    return (
        <aside className="mi-provider-scope-notice" data-testid="mi-provider-scope-notice" role="status">
            <strong>{context.accountContextLabel}</strong>
            <span>
                共有市場観測は読み取り専用であり、PROPの公式銘柄ユニバース・取引権限ではありません。
                板情報・約定・リプレイ・AI分析の表示は通常口座スコープです。
                {" / "}
                Shared public observations are read-only and never PROP instrument authority or
                trading permission; order book, trades, replay and AI views are NORMAL-scope.
            </span>
        </aside>
    );
}
