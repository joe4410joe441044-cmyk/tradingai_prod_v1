import { HYRO_CHECKED_AT, HYRO_SOURCES, PROP_CONTRACT_PROVIDERS } from "../../features/money-management/view/hyroContractCatalog.js";
import {
    CONTRACT_RULE_LABELS,
    formatAccountSize,
    formatContractRule,
    formatUsdAmount,
} from "../../features/money-management/view/propContractSelection.js";

const verifiedDate = new Intl.DateTimeFormat("ja-JP", {
    dateStyle: "medium", timeStyle: "short", timeZone: "Asia/Tokyo",
}).format(new Date(HYRO_CHECKED_AT));

function SourceLink({ source }) {
    return <a href={source.url} target="_blank" rel="noreferrer">{source.label}</a>;
}

function CatalogRow({ label, children }) {
    return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

export function PropContractSummary({ contract }) {
    return (
        <section aria-label="Selected PROP contract reference" className="mm-prop-tab-status mm-prop-catalog">
            <h2>PROP CONTRACT REFERENCE</h2>
            <dl className="mm-prop-catalog__grid">
                <CatalogRow label="Provider">{contract.provider.label}</CatalogRow>
                <CatalogRow label="Challenge">{contract.program.label} · {contract.program.status}</CatalogRow>
                <CatalogRow label="Account Size">{formatAccountSize(contract.size?.amount)}</CatalogRow>
                <CatalogRow label="Phase">{contract.phase.label}</CatalogRow>
                <CatalogRow label="Contract Verification">{contract.contractStatus}</CatalogRow>
                <CatalogRow label="Contract Version">{contract.version?.label ?? "UNKNOWN"}</CatalogRow>
                <CatalogRow label="Daily Loss Limit">{formatContractRule(contract.rules.dailyLoss)}</CatalogRow>
                <CatalogRow label="Maximum Loss Limit">{formatContractRule(contract.rules.maximumLoss)}</CatalogRow>
            </dl>
        </section>
    );
}

function CatalogFields({ contract, onChange }) {
    const { provider, program, version, size, phase, phases } = contract;
    return (
        <div className="mm-prop-catalog__grid">
            <label className="mm-configuration-field">
                <span>Provider</span>
                <select value={provider.id} onChange={(event) => onChange({ providerId: event.target.value })}>
                    {PROP_CONTRACT_PROVIDERS.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                </select>
            </label>
            <label className="mm-configuration-field">
                <span>Challenge Type</span>
                <select value={program.id} onChange={(event) => onChange({ programId: event.target.value })}>
                    {provider.programs.map(({ id, label, status }) => <option key={id} value={id}>{label} · {status}</option>)}
                </select>
            </label>
            <label className="mm-configuration-field">
                <span>Contract Version</span>
                <select value={version?.id ?? ""} onChange={(event) => onChange({ versionId: event.target.value })}>
                    <option value="">Unknown / 個別契約未特定</option>
                    {program.versions.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                </select>
            </label>
            <label className="mm-configuration-field">
                <span>Account Size</span>
                <select value={size?.amount ?? ""} onChange={(event) => onChange({
                    accountSize: event.target.value === "" ? "" : Number(event.target.value),
                })}>
                    <option value="">口座サイズを選択</option>
                    {program.sizes.map(({ amount }) => <option key={amount} value={amount}>{formatAccountSize(amount)}</option>)}
                </select>
            </label>
            <label className="mm-configuration-field">
                <span>Phase</span>
                <select value={phase.id} onChange={(event) => onChange({ phaseId: event.target.value })}>
                    {phases.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
                </select>
            </label>
            <label className="mm-configuration-field">
                <span>Purchase Date（任意）</span>
                <input type="date" value={contract.purchaseDate} onChange={(event) => onChange({ purchaseDate: event.target.value })} />
            </label>
        </div>
    );
}

function CatalogPrice({ contract }) {
    const { price } = contract;
    return (
        <details className="mm-prop-detail-disclosure" open>
            <summary>ENTRY PRICE（USD）</summary>
            <dl className="mm-prop-catalog__grid" aria-label="PROP price">
                <CatalogRow label="Official List Price">{formatUsdAmount(price?.listPrice)}</CatalogRow>
                {price?.status === "OUTDATED" && <CatalogRow label="Historical List Price · OUTDATED">
                    {formatUsdAmount(price.historicalListPrice)}
                </CatalogRow>}
                <CatalogRow label="Promotional Price">{formatUsdAmount(price?.promotionalPrice)}</CatalogRow>
                <CatalogRow label="Checkout Price">{formatUsdAmount(price?.checkoutPrice)}</CatalogRow>
                <CatalogRow label="Actual Purchase Price">{price?.actualPurchasePrice ?? "NOT SET"}</CatalogRow>
            </dl>
            {price && <p><SourceLink source={price.evidence} /> · 取得 {verifiedDate} JST</p>}
            <p>公開定価は掲載時点の参考値です。地域・キャンペーンによる購入時の金額は未確認です。</p>
            <p>{contract.program.paymentTerms} <SourceLink source={contract.program.legalSource} /></p>
        </details>
    );
}

function CatalogRules({ contract }) {
    return (
        <>
            <h3>PUBLIC CONTRACT RULES</h3>
            <dl className="mm-prop-catalog__grid" aria-label="Published PROP rules">
                {Object.entries(contract.rules).map(([id, rule]) => (
                    <div key={id} data-catalog-rule={id}>
                        <dt>{CONTRACT_RULE_LABELS[id]}</dt>
                        <dd>{formatContractRule(rule)}{rule.value !== null && ` · ${rule.status}`}</dd>
                        {rule.referenceAmount !== null && <dd>{id === "profitTarget" ? "REFERENCE TARGET AMOUNT" : "REFERENCE LIMIT AMOUNT"} · {formatUsdAmount(rule.referenceAmount)}</dd>}
                        {rule.notes && <dd>{rule.notes}</dd>}
                        {rule.resetTime && <dd>RESET · {rule.resetTime} {rule.resetTimezone}</dd>}
                        {rule.evidence.length > 0 && <dd className="mm-prop-catalog__sources">
                            {rule.evidence.map((evidence) => <SourceLink key={evidence.url} source={evidence} />)}
                        </dd>}
                    </div>
                ))}
            </dl>
            <p>参考換算は公称口座額 × ルール率をセント単位に四捨五入した値です。実際の違反下限と残余バッファはUNKNOWNです。</p>
        </>
    );
}

export default function MoneyManagementPropContractCatalog({ contract, onChange }) {
    return (
        <section aria-label="PROP challenge catalog" className="mm-prop-tab-status mm-prop-catalog">
            <h2>PROP CHALLENGE SELECTION</h2>
            <CatalogFields contract={contract} onChange={onChange} />
            <p>契約の確認状態 · {contract.contractStatus} ／ この選択は公開カタログの参照用です。</p>
            {contract.version?.scope && <p>{contract.version.scope}</p>}
            {contract.scopeWarning && <p role="status">{contract.scopeWarning}</p>}
            <CatalogPrice contract={contract} />
            <CatalogRules contract={contract} />
            <details className="mm-prop-detail-disclosure">
                <summary>出典と確認状態</summary>
                <p>公式情報の最終確認 · {verifiedDate} JST。VERIFIEDは選択した公開資料の個別値の確認状態です。</p>
                <p><SourceLink source={HYRO_SOURCES.outdatedCheckout} /> · {HYRO_SOURCES.outdatedCheckout.status}。旧プログラムと旧One-Step条件を掲載しています。</p>
                <p><SourceLink source={HYRO_SOURCES.checkout} /> · 購入額の確認には対象プランを指定した購入画面が必要です。</p>
            </details>
        </section>
    );
}
