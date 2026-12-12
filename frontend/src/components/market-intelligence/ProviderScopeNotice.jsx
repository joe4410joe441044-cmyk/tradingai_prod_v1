import { useOptionalHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { ACCOUNT_MODE, resolveProviderContext } from "../../features/market-selection/providerMarketSelection.js";

// WORK-FF-03-R1: the scope notice must not claim that the shared market
// observation architecture is NORMAL-only. Public observations are read-only and
// are not PROP instrument authority; the NORMAL-scope views are the order book,
// trades, replay and AI panels. The provider name follows the resolved account
// context (supplied by the selection panel) rather than assuming every PROP
// account is HyroTrader.
export default function ProviderScopeNotice({ providerLabel = null, accountContextLabel = null }) {
    const operator = useOptionalHyroTrialOperator();
    const isProp = operator?.enabled === true && operator?.accountMode === "HYRO";
    if (!isProp) return null;
    const context = resolveProviderContext(ACCOUNT_MODE.PROP);
    const label = accountContextLabel || context.accountContextLabel;
    const provider = providerLabel || context.providerLabel;
    return (
        <aside className="mi-provider-scope-notice" data-testid="mi-provider-scope-notice" role="status">
            <strong>{label}</strong>
            <span>
                共有市場観測は読み取り専用であり、PROPの公式銘柄ユニバース・取引権限ではありません。
                {`${provider} の公式銘柄のみが銘柄権限を持ち、観測ソースが執行会場を意味することはありません。`}
                板情報・約定・リプレイ・AI分析の表示は通常口座スコープです。
                {" / "}
                Shared public observations are read-only and never PROP instrument authority or
                trading permission; only the official {provider} universe carries instrument
                authority, and an observation source never implies an execution venue. Order
                book, trades, replay and AI views remain NORMAL-scope.
            </span>
        </aside>
    );
}
