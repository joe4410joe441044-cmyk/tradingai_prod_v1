import MoneyManagementPropChallengeWorkspace from "./MoneyManagementPropChallengeWorkspace.jsx";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

const UNKNOWN_ROWS = Object.freeze({
    MONITORING: Object.freeze([
        ["Provider / Challenge / Phase", "NOT CONNECTED"],
        ["Daily Loss", "UNKNOWN"],
        ["Maximum Loss", "UNKNOWN"],
        ["Profit Target", "NOT VERIFIED"],
        ["Trading Days", "UNKNOWN"],
        ["Challenge State", "UNKNOWN"],
        ["MM Block", "UNKNOWN"],
        ["Warning", "PROP RUNTIME NOT CONNECTED"],
    ]),
    SIMULATION: Object.freeze([
        ["Contract Rule Source", "USER ENTERED / UNVERIFIED"],
        ["Initial Capital", "NOT CONNECTED"],
        ["Scenario Comparison", "NOT IMPLEMENTED"],
        ["Position Size Calculation", "NOT IMPLEMENTED"],
        ["Compounding", "ISOLATED / NOT CONNECTED"],
        ["Runtime Side Effects", "NONE"],
    ]),
    ANALYSIS: Object.freeze([
        ["Challenge Progress", "INSUFFICIENT DATA"],
        ["Statistics", "NOT IMPLEMENTED"],
        ["Runtime History", "NOT CONNECTED"],
        ["Completion Projection", "NOT IMPLEMENTED"],
        ["Kelly Criterion", "NOT APPLICABLE / NOT IMPLEMENTED"],
        ["Balsara Risk of Ruin", "NOT IMPLEMENTED"],
    ]),
});

function PropUnavailableWorkspace({ tab }) {
    const title = tab === "ANALYSIS" ? "ANALYSIS & PROJECTION" : tab;
    const rows = UNKNOWN_ROWS[tab];
    return (
        <div
            aria-label={`PROP CHALLENGE ${title}`}
            className="mm-prop-tab-workspace"
            data-prop-screen={tab}
            data-runtime-application="NOT_CONNECTED"
        >
            <section className="mm-operation-notice mm-operation-notice--danger">
                <div>
                    <strong>PROP CHALLENGE · {title}</strong>
                    <p>
                        PROP Runtime Authority は未接続です。NORMAL TRADINGの設定・監視値・履歴を
                        PROPの事実として流用しません。
                    </p>
                </div>
                <MoneyManagementZoneBadge label="NOT CONNECTED" zone="UNKNOWN" />
            </section>

            <section className="mm-prop-tab-status" aria-label={`${title} availability`}>
                <header className="mm-section-header">
                    <div>
                        <h2>{title}</h2>
                        <p>利用可能なAuthorityがない項目はUNKNOWN / NOT IMPLEMENTEDとして表示します。</p>
                    </div>
                    <span className="mm-chip mm-chip--muted">PROP ONLY · READ-ONLY</span>
                </header>
                <dl className="mm-prop-tab-status__grid">
                    {rows.map(([label, value]) => (
                        <div className="mm-decision-row" key={label}>
                            <dt>{label}</dt>
                            <dd className="mm-value--unavailable">{value}</dd>
                        </div>
                    ))}
                </dl>
            </section>

            <section className="mm-operation-notice">
                <strong>SAFE PREVIEW BOUNDARY</strong>
                <p>
                    この画面の表示・タブ切替は、Runtime、Saved MM Configuration、SavedMode、
                    Execution Authority、注文、ポジションを変更しません。
                </p>
                <MoneyManagementZoneBadge label="NO SIDE EFFECTS" zone="SAFE_ZONE" />
            </section>
        </div>
    );
}

export default function MoneyManagementPropTabWorkspace({ survival, tab }) {
    if (tab === "CONFIGURATION") {
        return <MoneyManagementPropChallengeWorkspace survival={survival} />;
    }
    return <PropUnavailableWorkspace tab={tab} />;
}
