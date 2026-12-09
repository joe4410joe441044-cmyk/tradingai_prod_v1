// WORK-FF-02: PROP has no verified official market/universe feed. Never show
// KuCoin market view, order book, trades, replay or AI analysis as PROP data.
export default function PropMarketAnalysisUnavailable() {
    return (
        <section
            className="mi-prop-analysis-unavailable"
            data-testid="prop-market-analysis-unavailable"
            aria-labelledby="prop-market-analysis-title"
        >
            <header>
                <div>
                    <span>PROP / HyroTrader</span>
                    <h2 id="prop-market-analysis-title">
                        MARKET ANALYSIS UNAVAILABLE / 市場分析は通常口座専用
                    </h2>
                </div>
                <span className="mi-prop-analysis-unavailable__badge">NORMAL-ONLY</span>
            </header>
            <dl className="mi-prop-analysis-unavailable__grid">
                <div><dt>KUCOIN MARKET DATA</dt><dd>NOT APPLICABLE TO PROP</dd></div>
                <div><dt>OFFICIAL UNIVERSE</dt><dd>UNKNOWN</dd></div>
                <div><dt>MARKET DATA</dt><dd>UNAVAILABLE</dd></div>
                <div><dt>REPLAY / AI INTELLIGENCE</dt><dd>NORMAL ONLY</dd></div>
            </dl>
            <p>
                KuCoinの銘柄・価格・板情報はPROP情報ではありません。未確認のHyroTrader公式ユニバースを
                KuCoinやBybit全ユニバースで代替しません。
            </p>
            <p>
                市場選定の詳細は共通のAUTO MARKET SELECTIONカードを確認してください。
            </p>
        </section>
    );
}
