import MoneyManagementPropChallengeWorkspace from "./MoneyManagementPropChallengeWorkspace.jsx";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

const PROP_GROUPS = Object.freeze({
    MONITORING: Object.freeze([
        ["Contract Status", Object.freeze([
            ["Provider / Challenge / Phase", "NOT CONNECTED"],
            ["Challenge State", "UNKNOWN"],
        ])],
        ["Challenge Progress", Object.freeze([
            ["Trading Days", "UNKNOWN"],
            ["Profit Target", "NOT VERIFIED"],
        ])],
        ["Daily Loss Remaining", Object.freeze([
            ["Daily Loss", "UNKNOWN"],
        ])],
        ["Maximum Loss Remaining", Object.freeze([
            ["Maximum Loss", "UNKNOWN"],
        ])],
        ["Contract Authority", Object.freeze([
            ["Contract Authority", "NOT CONNECTED"],
        ])],
        ["Personal MM Status", Object.freeze([
            ["Personal MM", "NOT CONNECTED"],
        ])],
        ["BLOCK / WARNING", Object.freeze([
            ["MM Block", "UNKNOWN"],
            ["Warning", "PROP RUNTIME NOT CONNECTED"],
        ])],
        ["STOP / RESTART", Object.freeze([
            ["停止理由", "UNKNOWN"],
            ["解除条件", "応答がないため表示しません"],
            ["再開方法", "応答がないため表示しません"],
        ])],
    ]),
    SIMULATION: Object.freeze([
        ["Challenge Scenario", Object.freeze([
            ["Challenge Scenario", "NOT IMPLEMENTED"],
            ["Scenario Comparison", "NOT IMPLEMENTED"],
        ])],
        ["Contract Loss Simulation", Object.freeze([
            ["Contract Loss Simulation", "NOT IMPLEMENTED"],
            ["Contract Rule Source", "USER ENTERED / UNVERIFIED"],
        ])],
        ["Profit Target Scenario", Object.freeze([
            ["Profit Target Scenario", "NOT IMPLEMENTED"],
            ["Initial Capital", "NOT CONNECTED"],
        ])],
        ["Personal MM Scenario", Object.freeze([
            ["Personal MM Scenario", "NOT IMPLEMENTED"],
            ["Position Size Calculation", "NOT IMPLEMENTED"],
            ["Compounding", "ISOLATED / NOT CONNECTED"],
            ["Runtime Side Effects", "NONE"],
        ])],
    ]),
    ANALYSIS: Object.freeze([
        ["Challenge Performance", Object.freeze([
            ["Challenge Progress", "INSUFFICIENT DATA"],
            ["Statistics", "NOT IMPLEMENTED"],
        ])],
        ["Contract Compliance", Object.freeze([
            ["Contract Compliance", "NOT CONNECTED"],
            ["Runtime History", "NOT CONNECTED"],
        ])],
        ["Loss Distribution", Object.freeze([
            ["Loss Distribution", "NOT IMPLEMENTED"],
        ])],
        ["Progress Analysis", Object.freeze([
            ["Completion Projection", "NOT IMPLEMENTED"],
            ["Kelly Criterion", "NOT APPLICABLE / NOT IMPLEMENTED"],
            ["Balsara Risk of Ruin", "NOT IMPLEMENTED"],
        ])],
        ["Personal MM Effectiveness", Object.freeze([
            ["Personal MM Effectiveness", "NOT CONNECTED"],
        ])],
    ]),
});

function PropUnavailableWorkspace({ tab }) {
    const title = tab === "ANALYSIS" ? "ANALYSIS & PROJECTION" : tab;
    const groups = PROP_GROUPS[tab];
    return (
        <div
            aria-label={`PROP CHALLENGE ${title}`}
            className="mm-prop-tab-workspace"
            data-prop-screen={tab}
            data-runtime-application="NOT_CONNECTED"
        >
            <section className="mm-operation-notice mm-operation-notice--danger">
                <div>
                    <strong>PROP実績データ：未接続</strong><p>個別値が取得できない項目は — です。NORMALの履歴は使いません。</p><strong>PROP CHALLENGE · {title}</strong>
                    <p>
                        PROP Runtime Authority は未接続です。NORMAL TRADINGの設定・監視値・履歴を
                        PROPの事実として流用しません。Contract Rules と Personal MM は別です。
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
                {groups.map(([group, rows]) => (
                    <details className="mm-prop-phase-group" key={group} open>
                        <summary>{group}</summary>
                        <dl className="mm-prop-tab-status__grid">
                            {rows.map(([label, value]) => (
                                <div className="mm-decision-row" key={`${group}-${label}`}>
                                    <dt>{label}</dt>
                                    <dd className="mm-value--unavailable">{value}</dd>
                                </div>
                            ))}
                        </dl>
                    </details>
                ))}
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
