import { ACCOUNT_MODE, resolveProviderContext } from "../../features/market-selection/providerMarketSelection.js";

// WORK-FF-02 / WORK-FF-03-R1: the PROP workspace never shows KuCoin order book,
// trades, replay or AI material as PROP evidence. FF03-R1 also removes the
// blanket "NORMAL-ONLY" claim: public market observations are a shared,
// read-only observation source that may be reused for PROP instruments once
// instrument compatibility is verified. What remains genuinely unavailable is
// stated as a capability limitation, not as an account-type rule.
export default function PropMarketAnalysisUnavailable({
    providerLabel,
    executionVenue = "HYRO_MCP",
    officialUniverseStatus = "UNAVAILABLE",
    orderAuthority = false,
}) {
    const context = resolveProviderContext(ACCOUNT_MODE.PROP);
    const provider = providerLabel || context.providerLabel;
    const universeStatus = String(officialUniverseStatus || "UNAVAILABLE").toUpperCase();
    return (
        <section
            className="mi-prop-analysis-unavailable"
            data-testid="prop-market-analysis-unavailable"
            aria-labelledby="prop-market-analysis-title"
        >
            <header>
                <div>
                    <span>{`${provider} · PROP`}</span>
                    <h2 id="prop-market-analysis-title">
                        PROP MARKET EVIDENCE / PROP市場証跡
                    </h2>
                </div>
                <span className="mi-prop-analysis-unavailable__badge">READ-ONLY</span>
            </header>
            <dl className="mi-prop-analysis-unavailable__grid">
                <div><dt>OFFICIAL INSTRUMENT UNIVERSE / 公式銘柄ユニバース</dt><dd>{universeStatus}</dd></div>
                <div><dt>MARKET OBSERVATION SOURCE / 市場観測ソース</dt><dd>SHARED PUBLIC DATA — REUSED ONLY WHEN INSTRUMENT COMPATIBILITY IS VERIFIED / 銘柄互換性確認時のみ再利用</dd></div>
                <div><dt>INSTRUMENT AUTHORITY / 銘柄権限</dt><dd>PROP OFFICIAL UNIVERSE ONLY / PROP公式ユニバースのみ</dd></div>
                <div><dt>EXECUTION VENUE / 執行会場</dt><dd>{executionVenue}</dd></div>
                <div><dt>ORDER AUTHORITY / 注文権限</dt><dd>{orderAuthority === true ? "REVIEW REQUIRED / 要確認" : "NO / なし"}</dd></div>
                <div><dt>REPLAY / AI INTELLIGENCE / リプレイ・AI分析</dt><dd>NOT AVAILABLE FOR THIS ACCOUNT / この口座では利用不可</dd></div>
            </dl>
            <p>
                KuCoin等の公開市場データは読み取り専用の観測ソースであり、PROPの公式銘柄ユニバースや
                取引権限を意味しません。銘柄互換性が確認された場合に限り、同一の選定パイプラインで再利用します。
                公開取引所の全銘柄で公式ユニバースを代替することはありません。
            </p>
            <p>
                市場選定の詳細は共通のAUTO MARKET SELECTIONカードを確認してください。
            </p>
        </section>
    );
}
