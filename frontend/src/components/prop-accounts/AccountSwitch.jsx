import { useHyroTrialOperator } from "../../state/hyro-trial/HyroTrialOperatorContext.jsx";

const shown = (value) => value || "未確認";

export default function AccountSwitch() {
    const operator = useHyroTrialOperator();
    if (!operator.enabled) return null;
    return (
        <section className="hyro-trial-switch" data-testid="trading-account-switch">
            <div>
                <span>取引口座 / TRADING ACCOUNT</span>
                <small>画面の表示対象だけを切り替えます。稼働先・注文権限は変更しません。</small>
            </div>
            <div aria-label="取引口座" className="hyro-trial-switch__buttons" role="group">
                <button
                    aria-pressed={operator.accountMode === "KUCOIN"}
                    className={operator.accountMode === "KUCOIN" ? "is-selected" : ""}
                    onClick={() => operator.selectAccountMode("KUCOIN")}
                    type="button"
                >通常口座 — KuCoin</button>
                <button
                    aria-pressed={operator.accountMode === "HYRO"}
                    className={operator.accountMode === "HYRO" ? "is-selected" : ""}
                    onClick={() => operator.selectAccountMode("HYRO")}
                    type="button"
                >PROP口座 — HyroTrader</button>
            </div>
            {operator.simulation.state !== "STOPPED" && (
                <p className="hyro-trial-running-banner" data-testid="cross-account-running-banner">
                    稼働中サンプル: {shown(operator.simulation.accountName)} / {operator.simulation.state} — 画面切替では停止しません
                </p>
            )}
        </section>
    );
}
