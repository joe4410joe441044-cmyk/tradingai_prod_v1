const DISPLAY_STATES = ["NOT_APPLIED", "READY", "ACTIVE", "STOPPED", "UNVERIFIED"];

export default function InternalPaperAuthorityStrip({ botStatus = {} }) {
    const rawMode = String(
        botStatus?.executionMode || botStatus?.runtimeMode || botStatus?.mode || "UNKNOWN",
    ).toUpperCase();
    const tradingMode = rawMode === "PAPER" || rawMode === "LIVE" ? rawMode : "UNKNOWN";
    const mmCandidate = botStatus?.mmAppliedStatus;
    const mmApplied = mmCandidate === "ON" || mmCandidate === "OFF" || mmCandidate === "NOT_APPLIED"
        ? mmCandidate
        : "UNKNOWN";
    const paperCandidate = botStatus?.protectionDisplayStatus;
    const paperProtection = DISPLAY_STATES.includes(paperCandidate) ? paperCandidate : "NOT_APPLIED";

    return (
        <section className="semantic-card as-card clear internal-paper-authority" data-testid="internal-paper-authority">
            <header>
                <span>Runtime authority（実行権限）</span>
                <strong>内部PAPERはHyroTrader口座ではありません</strong>
            </header>
            <dl>
                <div><dt>TRADING_MODE</dt><dd data-trading-mode={tradingMode}>{tradingMode}</dd></div>
                <div><dt>MM_APPLIED_STATUS</dt><dd data-mm-applied={mmApplied}>{mmApplied}</dd></div>
                <div><dt>PAPER_PROTECTION_STATUS</dt><dd data-paper-protection={paperProtection}>{paperProtection}</dd></div>
                <div><dt>HYRO_CONNECTION_STATUS</dt><dd data-hyro-connection="UNVERIFIED">UNVERIFIED</dd></div>
                <div><dt>PROP_LIVE_PROTECTION_STATUS</dt><dd data-prop-live-protection="NOT_APPLIED">NOT_APPLIED</dd></div>
            </dl>
            <p>保存済み設定だけではACTIVEになりません。Hyro接続が未確認のときはUNVERIFIEDです。PROP LIVE保護はNOT_APPLIEDです。</p>
        </section>
    );
}
