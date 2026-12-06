import { formatAccountSize, formatUsdAmount } from "../../features/money-management/view/propContractSelection.js";
import { formatProtectionRate as rate, PROP_PROTECTION_POLICY } from "../../features/money-management/view/propProtectionModel.js";

const methods = {
    START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT: {
        formula: "違反下限の基準は日初Equity − 初期残高 × 契約率。現在Equityが下限を下回るか判定します。",
        basis: "金額換算は初期残高、判定は日初と現在のEquity。現在BalanceとEquityは別の口座値です。",
        pnl: "Balanceに反映された決済損益と、保有中の含み損益をEquityで扱います。",
    },
    INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT: {
        formula: "初期残高 − 初期残高 × 契約率。利益に追従しない固定の下限です。",
        basis: "初期残高を基準に算出します。判定時のBalance / Equityの扱いは公開資料で未確認です。",
        pnl: "決済・未決済損益の判定への反映は、個別契約の確認が必要です。",
    },
    CLOSED_POSITION_NET_LOSS_VS_INITIAL_BALANCE: {
        formula: "完全決済までの手数料込み損失を、初期残高 × 契約率と比較します。",
        basis: "公称額の換算基準は初期残高。判定対象は個別ポジションの完全決済後の損失です。",
        pnl: "個別取引が完全決済された時点の損失で判定します。",
    },
};

const dayTime = (rule) => rule.resetTime && rule.resetTimezone ? `${rule.resetTime} ${rule.resetTimezone}` : null;
const treatment = (value) => value == null ? "UNKNOWN" : value ? "INCLUDED" : "EXCLUDED";
const dateFormat = new Intl.DateTimeFormat("ja-JP", { dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Tokyo" });

function ContractEvidence({ id, contract }) {
    const rule = contract.rules[id];
    const method = methods[rule.calculationMethod];
    return (
        <details className="mm-prop-detail-disclosure">
            <summary>公式出典と損失の計算方法</summary>
            <dl className="mm-prop-guide-details">
                <div><dt>RULE CALCULATION METHOD</dt><dd>{method?.formula ?? "UNKNOWN"}</dd></div>
                <div><dt>BALANCE / EQUITY BASIS</dt><dd>{method?.basis ?? "UNKNOWN"}</dd></div>
                <div><dt>REALIZED / UNREALIZED PNL</dt><dd>{method?.pnl ?? "UNKNOWN"}</dd></div>
                <div><dt>FLOATING PNL</dt><dd>{id === "maximumLossPerTrade" && method ? "NOT_APPLICABLE · CLOSED TRADE" : treatment(rule.floatingPnlIncluded)}</dd></div>
                <div><dt>FEES</dt><dd>{id === "maximumLossPerTrade" && method ? "INCLUDED" : treatment(rule.feesIncluded)}</dd></div>
                <div><dt>RULE RESET TIME / TIMEZONE</dt><dd>{dayTime(rule) ?? (id === "dailyLoss" ? "UNKNOWN" : "NOT_APPLICABLE · DAILY RESET")}</dd></div>
                <div><dt>LAST VERIFIED</dt><dd>{rule.verifiedAt ? `${dateFormat.format(new Date(rule.verifiedAt))} JST` : "UNKNOWN"}</dd></div>
            </dl>
            {rule.notes && <p>{rule.notes}</p>}
            <ul>
                {rule.evidence.map((source) => <li key={source.url}>
                    <a href={source.url} target="_blank" rel="noreferrer">{source.label}</a>
                    {source.status && ` · ${source.status}`}
                </li>)}
            </ul>
        </details>
    );
}

function StopConditions({ id, row, rule }) {
    const reset = rule.status === "VERIFIED" ? dayTime(rule) : null;
    const release = id === "dailyLoss"
        ? reset ? `日次リセット（${reset}）後に契約条件と口座状態を再評価します。` : "日次リセットの時刻とタイムゾーンが未確認です。解除時期はUNKNOWNです。"
        : id === "maximumLoss" ? "日次リセットでは解除せず、契約条件と口座状態を再評価します。"
            : "決済済み取引と警告・失格の状態を照合し、個別契約を再評価します。";
    return (
        <details className="mm-prop-detail-disclosure">
            <summary>STOPの範囲・解除・再開条件</summary>
            <dl className="mm-prop-guide-details">
                <div><dt>STOP TRIGGER</dt><dd>{row.settings.enabled && row.usable && row.validation !== "INVALID" ? `対象の損失指標が ${rate(row.selected.stop)} に到達した場合の候補。` : "この設定から発動条件を確定できません。"}</dd></div>
                <div><dt>STOP SCOPE / DURATION</dt><dd>新規エントリーが対象。解除条件を確認するまで停止する想定です。</dd></div>
                <div><dt>RELEASE CONDITION</dt><dd>{release}</dd></div>
                <div><dt>RESTART / OPERATOR ACTION</dt><dd>契約状態、現在のリスク、許可条件を確認してから再開を判断します。設定の変更やOFF操作で公式契約違反が解消されることはありません。</dd></div>
            </dl>
            <p>STOP解除・再開処理 · NOT IMPLEMENTED</p>
        </details>
    );
}

export default function MoneyManagementPropProtectionGuide({ id, row, contract }) {
    const rule = contract.rules[id];
    const mode = row.settings.stop.mode;
    return (
        <aside aria-label="Contract and safety guide" className="mm-prop-protection-guide">
            <h4>CONTRACT &amp; SAFETY GUIDE</h4>
            <p>公式公開上限 {rate(row.limit)} · {rule.status} ／ 個別契約 {contract.contractStatus}</p>
            <p>参照契約版 · {contract.version?.label ?? "UNKNOWN"}</p>
            {row.usable && (mode === "AUTO"
                ? <p data-protection-explanation="auto">
                    AUTOは契約上限 {rate(row.limit)} から選択した余裕 {rate(row.selected.buffer, "buffer")} を引き、
                    STOP候補を {rate(row.selected.stop)} と計算します。初期余裕は契約上限の {PROP_PROTECTION_POLICY.bufferRatio}% です。
                </p>
                : <p data-protection-explanation="custom">
                    CUSTOM STOP {rate(row.selected.stop)}。契約上限との差は {rate(row.remaining, "buffer")} です。設定したSafety Buffer {rate(row.selected.buffer, "buffer")} は確保する最低幅です。
                </p>)}
            {!row.usable && <p data-protection-explanation="unverifiable">契約整合性を判定できないためAUTO計算を保留しています。</p>}
            {!row.settings.enabled && <p data-protection-explanation="off" data-severity="INFO">任意保護はOFFです。この設定による早期保護がなくなり、契約違反リスクが高まる可能性があります。契約上限と必須の取引安全制御は別の権限で管理されます。</p>}
            {row.narrowBuffer && <p data-severity="WARNING">安全余裕 {rate(row.remaining, "buffer")} は初期基準 {rate(row.auto.buffer, "buffer")} を下回ります。</p>}
            {row.narrowWarningGap && <p data-severity="WARNING">警告からSTOPまで {rate(row.warningGap, "buffer")}。比較基準 {rate(row.recommendedWarningGap, "buffer")} を下回ります。</p>}
            <p>参考換算額 {formatUsdAmount(rule.referenceAmount)} ／ 実際の違反下限・残余バッファ UNKNOWN</p>
            <dl className="mm-prop-guide-details">
                <div><dt>WARNING</dt><dd>{row.settings.warningEnabled && row.usable && row.validation !== "INVALID" ? `${rate(row.selected.warning)} 到達時の通知候補。` : "警告通知の条件は無効または未確定です。"} Runtime通知 · NOT IMPLEMENTED</dd></div>
                <div><dt>ENTRY BLOCK</dt><dd>STOP到達時の新規エントリー制限を想定しています。NOT RUNTIME APPLIED</dd></div>
                <div><dt>POSITION PROTECTION</dt><dd>保有中の含み損は新規エントリー停止後も増える可能性があります。自動決済 · NOT IMPLEMENTED</dd></div>
            </dl>
            <StopConditions id={id} row={row} rule={rule} />
            <ContractEvidence id={id} contract={contract} />
        </aside>
    );
}

export function PropProtectionValidation({ controller }) {
    const { protection, rulesChanged, dirty } = controller;
    const invalid = protection.validation === "INVALID";
    const conflict = Object.values(controller.contract.rules).some(({ status }) => status === "CONFLICT");
    const severity = invalid || conflict ? "CRITICAL" : rulesChanged || protection.validation === "WARNING" ? "WARNING" : "INFO";
    return (
        <section aria-label="Protection validation summary" className="mm-prop-validation" data-severity={severity}>
            <p role={severity === "CRITICAL" ? "alert" : "status"}>
                <strong>{severity} · CONFIGURATION VALIDATION · {protection.validation}</strong>
                {dirty && " · UNSAVED CHANGES"}
            </p>
            {invalid && <p>入力エラーがあります。該当欄を見直してください。保存はできません。</p>}
            {protection.blocked && <p>{protection.blocked}</p>}
            {protection.draftOnly && !protection.blocked && <p>未確認または未対応の契約ルールがあります。</p>}
            {protection.valid && <p>公開ルールとの整合性を確認しました。個別契約の適用状態は {controller.contract.contractStatus} です。</p>}
            {protection.outdated && <p>OUTDATED SOURCE · この参照版には旧資料が含まれます。</p>}
            {protection.draftOnly && <p>保存できる形式はDRAFTです。検証済みの保存値は保全されます。</p>}
            {rulesChanged && <p>RULES CHANGED · RECALCULATION REQUIRED · CUSTOM SETTINGS NEED REVIEW</p>}
        </section>
    );
}

export function PropProtectionAuthoritySummary({ controller }) {
    const { contract, saved, savedDraft, rulesChanged, protection } = controller;
    const publicStatus = Object.values(contract.rules).some(({ status }) => status === "CONFLICT")
        ? "CONFLICT"
        : [contract.rules.dailyLoss, contract.rules.maximumLoss].find(({ status }) => status !== "VERIFIED")?.status ?? "VERIFIED PUBLIC RULES";
    return (
        <section aria-label="PROP protection authority" className="mm-prop-tab-status">
            <h2>PROP PROTECTION STATUS</h2>
            <dl className="mm-prop-catalog__grid">
                <div><dt>SELECTED CONTRACT</dt><dd>{contract.provider.label} / {contract.program.label} / {formatAccountSize(contract.size?.amount)} / {contract.phase.label}</dd></div>
                <div><dt>CONTRACT RULE STATUS</dt><dd>{publicStatus} · 個別契約 {contract.contractStatus}</dd></div>
                <div><dt>PROTECTION CONFIGURATION STATUS</dt><dd>{protection.validation}</dd></div>
                <div><dt>SAVED PROTECTION CONFIGURATION</dt><dd>{saved ? `${rulesChanged ? "REVIEW REQUIRED" : "VALIDATED"} · BROWSER LOCAL · REV ${saved.revision}` : "NO VALIDATED SAVE"}{savedDraft && " · LOCAL DRAFT AVAILABLE"}</dd></div>
                <div><dt>RUNTIME EFFECTIVE CONFIGURATION</dt><dd>NOT CONNECTED · UNKNOWN</dd></div>
            </dl>
        </section>
    );
}
