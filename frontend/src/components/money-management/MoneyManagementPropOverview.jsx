import {
    MoneyManagementOverviewCard,
    MoneyManagementOverviewSection,
} from "./MoneyManagementOverviewPrimitives";

const UNAVAILABLE_NOTE = "Authoritative PROP contract data is unavailable.";

function CardGrid({ cards, label }) {
    return (
        <div aria-label={label} className="mm-overview-card-grid">
            {cards.map((card) => <MoneyManagementOverviewCard key={card.label} {...card} />)}
        </div>
    );
}

export default function MoneyManagementPropOverview({ current }) {
    const unavailable = (label, labelJa, value = "UNKNOWN", note = UNAVAILABLE_NOTE) => ({
        label,
        labelJa,
        value,
        tone: "unknown",
        note,
    });
    const statusCards = [
        unavailable("Prop Firm", "プロップ会社", "NOT SELECTED"),
        unavailable("Challenge Type", "チャレンジ種別", "NOT CONFIGURED"),
        unavailable("Account Size", "口座規模"),
        unavailable("Connection", "接続状態", "NOT_CONNECTED", "PROP authority is not connected to MM or Execution."),
        unavailable("Challenge Status", "チャレンジ状態"),
    ];
    const progressCards = [
        unavailable("Profit Target", "利益目標", "NOT CONFIGURED"),
        unavailable("Current Profit", "現在利益"),
        unavailable("Target Progress", "目標進捗", "INSUFFICIENT DATA"),
        unavailable("Trading Days", "取引日数"),
    ];
    const riskCards = [
        unavailable("Daily Loss Limit", "日次損失上限", "NOT CONFIGURED"),
        unavailable("Maximum Loss / Drawdown", "最大損失", "NOT CONFIGURED"),
        unavailable("Remaining Loss Buffer", "残り損失余力", "UNKNOWN"),
        unavailable("Profit Target", "利益目標", "NOT CONFIGURED"),
        unavailable("Trading Days", "取引日数", "UNKNOWN"),
        unavailable("Challenge Status", "チャレンジ状態", "UNKNOWN"),
    ];
    const projectionCards = [
        unavailable("Estimated Progress", "推定進捗", "INSUFFICIENT DATA"),
        unavailable("Rule Compliance", "ルール適合", "NOT VERIFIED"),
        unavailable("Data Availability", "データ可用性", "NOT_CONNECTED"),
    ];

    return (
        <div className="mm-prop-overview" data-profile="PROP_CHALLENGE">
            <div className="mm-overview-blocker" role="status">
                <strong>PROP NOT CONNECTED（PROP未接続）</strong>
                <span>表示選択のみです。契約・MM・Execution Authorityは変更されません。</span>
            </div>

            <MoneyManagementOverviewSection title="PROP CHALLENGE STATUS" titleJa="PROPチャレンジ状況">
                <CardGrid cards={statusCards} label="PROP challenge status cards" />
            </MoneyManagementOverviewSection>

            <MoneyManagementOverviewSection title="CHALLENGE PROGRESS" titleJa="チャレンジ進捗">
                <CardGrid cards={progressCards} label="PROP challenge progress cards" />
            </MoneyManagementOverviewSection>

            <MoneyManagementOverviewSection
                description="NORMAL MM values are not reused as PROP contract facts."
                title="PROP RISK LIMITS"
                titleJa="PROPリスク制限"
            >
                <CardGrid cards={riskCards} label="PROP risk limit cards" />
            </MoneyManagementOverviewSection>

            <details className="mm-overview-disclosure" data-panel="prop-contract-rules">
                <summary>
                    <span>CONTRACT RULES（契約条件）</span>
                    <small>VIEW DETAILS（詳細を表示）</small>
                </summary>
                <div className="mm-overview-disclosure__body">
                    <p>NOT CONFIGURED — 正式な契約ルール値は採用されていません。</p>
                    <dl className="mm-overview-audit-grid">
                        {current.fields.filter((field) => ["dailyLoss", "maximumDrawdown", "rootBlocker"].includes(field.key)).map((field) => (
                            <div key={field.key}><dt>{field.label}</dt><dd>{field.configured ?? "UNKNOWN"}</dd></div>
                        ))}
                    </dl>
                </div>
            </details>

            <MoneyManagementOverviewSection title="CHALLENGE PROJECTION" titleJa="チャレンジ予測">
                <CardGrid cards={projectionCards} label="PROP challenge projection cards" />
            </MoneyManagementOverviewSection>

            <details className="mm-overview-disclosure" data-panel="prop-authority-details">
                <summary>
                    <span>PROP CONNECTION &amp; AUTHORITY（PROP接続・権限）</span>
                    <small>VIEW AUDIT DETAILS（監査詳細を表示）</small>
                </summary>
                <div className="mm-overview-disclosure__body">
                    <dl className="mm-overview-audit-grid">
                        <div><dt>Connection Status（接続状態）</dt><dd>NOT_CONNECTED</dd></div>
                        <div><dt>Data Source（データソース）</dt><dd>NOT_CONNECTED</dd></div>
                        <div><dt>Contract Authority（契約権限）</dt><dd>NOT VERIFIED</dd></div>
                        <div><dt>Runtime Linkage（Runtime接続）</dt><dd>NONE</dd></div>
                        <div><dt>MM Linkage（MM接続）</dt><dd>NONE</dd></div>
                        <div><dt>Execution Linkage（Execution接続）</dt><dd>NONE</dd></div>
                        <div><dt>Freshness（鮮度）</dt><dd>{current.freshness}</dd></div>
                        <div><dt>Unavailable Reason（利用不可理由）</dt><dd>{current.rootBlocker}</dd></div>
                    </dl>
                </div>
            </details>
        </div>
    );
}
