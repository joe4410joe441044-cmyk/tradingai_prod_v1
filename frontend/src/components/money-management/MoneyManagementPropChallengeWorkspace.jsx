import { useState } from "react";

import {
    createPropChallengeViewModel,
} from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function PropSection({ children, className = "", number, status = null, title, titleJa }) {
    return (
        <section
            className={`mm-dual-config-section ${className}`.trim()}
            data-prop-section={number}
        >
            <header className="mm-dual-config-section__header">
                <span aria-hidden="true" className="mm-dual-config-section__number">{number}</span>
                <div>
                    <h2>{title}</h2>
                    <p>{titleJa}</p>
                </div>
                {status && <MoneyManagementZoneBadge label={status} zone="UNKNOWN" />}
            </header>
            <div className="mm-dual-config-section__body">{children}</div>
        </section>
    );
}

function AuthorityCard({ label, labelJa, source = null, value }) {
    return (
        <div className="mm-prop-status-card">
            <div>
                <strong>{label}</strong>
                <small>{labelJa}</small>
            </div>
            <span
                className={value === "UNKNOWN" || value === "NO" || value === "NO (0)"
                    ? "mm-value--unavailable"
                    : ""}
                data-rule-source={source ?? undefined}
            >
                {value}
            </span>
        </div>
    );
}

function RuleCard({ row }) {
    return (
        <article className="mm-prop-rule-card">
            <strong>{row.label}</strong>
            <span className="mm-value--unavailable">{row.value}</span>
            <MoneyManagementZoneBadge label={row.source} zone="UNKNOWN" />
        </article>
    );
}

function SupportDetails({ entry, labelKey }) {
    const label = entry[labelKey];
    return (
        <details className="mm-prop-support-card">
            <summary>
                <strong>{label}</strong>
                <MoneyManagementZoneBadge label={entry.support} zone="UNKNOWN" />
            </summary>
            <p>{entry.note}</p>
        </details>
    );
}

export default function MoneyManagementPropChallengeWorkspace({
    survival,
}) {
    const [provider, setProvider] = useState("HyroTrader");
    const [challenge, setChallenge] = useState("CORE");
    const [phase, setPhase] = useState("EVALUATION");
    const model = createPropChallengeViewModel({ provider, challenge, phase });
    const primaryRules = model.ruleRows.slice(0, 4);
    const additionalRules = model.ruleRows.slice(4);

    return (
        <section
            aria-label="PROP CHALLENGE Money Management"
            className="mm-prop-workspace mm-dual-config-workspace"
        >
            <PropSection
                number="01"
                status="READ ONLY"
                title="PROP PROFILE SELECTION"
                titleJa="プロップ契約プロフィール選択"
            >
                <div className="mm-prop-controls">
                    <label className="mm-configuration-field">
                        <span>Provider（プロバイダー）</span>
                        <select
                            aria-label="PROP Provider"
                            onChange={(event) => setProvider(event.target.value)}
                            value={provider}
                        >
                            {model.providers.map((value) => (
                                <option key={value} value={value}>{value}</option>
                            ))}
                        </select>
                    </label>
                    <label className="mm-configuration-field">
                        <span>Challenge（チャレンジ）</span>
                        <select
                            aria-label="PROP Challenge"
                            onChange={(event) => setChallenge(event.target.value)}
                            value={challenge}
                        >
                            {model.challenges.map((value) => (
                                <option key={value} value={value}>{value}</option>
                            ))}
                        </select>
                    </label>
                    <label className="mm-configuration-field">
                        <span>Phase（フェーズ）</span>
                        <select
                            aria-label="PROP Phase"
                            onChange={(event) => setPhase(event.target.value)}
                            value={phase}
                        >
                            {model.phases.map((value) => (
                                <option key={value} value={value}>{value}</option>
                            ))}
                        </select>
                    </label>
                </div>
                <p className="mm-current-field__note">
                    {model.provider} / {model.challenge} / {model.phase} を表示確認中です。
                    この選択はRuntime、Saved Mode、MMまたはExecution Authorityへ接続しません。
                </p>
            </PropSection>

            <PropSection
                className="mm-dual-config-section--authority"
                number="02"
                status={model.authority.availability}
                title="PROP CONTRACT AUTHORITY"
                titleJa="契約ルール権限"
            >
                <div className="mm-prop-authority-grid" role="status">
                    <AuthorityCard
                        label="Rule Authority"
                        labelJa="ルール権限"
                        value={model.authority.ruleAuthority}
                    />
                    <AuthorityCard
                        label="Rule Source"
                        labelJa="ルールソース"
                        source={model.ruleSource}
                        value={model.ruleSource}
                    />
                    <AuthorityCard
                        label="Adopted Rule Values"
                        labelJa="採用済みルール値"
                        value={model.authority.adoptedRuleValues ? "YES" : "NO (0)"}
                    />
                    <AuthorityCard
                        label="Connected to MM / Execution"
                        labelJa="MM・注文権限への接続"
                        value={model.authority.connectedToMmOrExecution ? "YES" : "NO"}
                    />
                </div>
                <details className="mm-prop-detail-disclosure">
                    <summary>VIEW AUTHORITY BOUNDARY（Authority境界を確認）</summary>
                    <div className="mm-operation-notice mm-operation-notice--danger">
                        <strong>NOT CONNECTED / NOT A TRADING AUTHORITY</strong>
                        <p>
                            PROP画面の完成はPROP Runtime Authorityの完成を意味しません。
                            未確認の契約値を推測・採用せず、取引権限を変更しません。
                        </p>
                    </div>
                </details>
            </PropSection>

            <PropSection
                number="03"
                status="UNVERIFIED"
                title="CONTRACT RULES"
                titleJa="契約ルール"
            >
                <div className="mm-prop-primary-rules">
                    {primaryRules.map((row) => <RuleCard key={row.label} row={row} />)}
                </div>
                <details className="mm-prop-detail-disclosure" data-contract-rules="additional">
                    <summary>VIEW ALL CONTRACT RULES（全契約ルールを表示）</summary>
                    <div className="mm-prop-additional-rules">
                        {additionalRules.map((row) => <RuleCard key={row.label} row={row} />)}
                    </div>
                </details>
                <div className="mm-rule-source-legend" aria-label="Rule Source statuses">
                    {model.ruleSourceLegend.map((entry) => (
                        <MoneyManagementZoneBadge
                            key={entry.value}
                            label={`${entry.value}${entry.active ? " · ACTIVE" : ""}`}
                            zone={entry.active ? "DANGER_ZONE" : "UNKNOWN"}
                        />
                    ))}
                </div>
                <details className="mm-prop-detail-disclosure">
                    <summary>RULE SOURCE DETAILS（ソース分類の説明）</summary>
                    <p className="mm-current-field__note">
                        VERIFIED_OFFICIAL以外は取引Authorityとして扱いません。
                        SYNTHETIC / UNVERIFIED / UNKNOWN / OUTDATED の値を自動適用しません。
                    </p>
                </details>
            </PropSection>

            <PropSection
                number="04"
                status="PREVIEW ONLY"
                title="INTERNAL ACCOUNT SURVIVAL MM"
                titleJa="内部口座存続MM"
            >
                <p className="mm-current-field__note">
                    PROP契約ルールとは別の内部保護プレビューです。NORMAL設定値を流用せず、
                    保存・Runtime・Execution Authorityへ接続しません。
                </p>
                <div className="mm-survival-grid mm-prop-survival-grid">
                    {survival.groups.map((group) => (
                        <details className="mm-survival-group" key={group.id}>
                            <summary>
                                <span>{group.label}</span>
                                <small>NOT CONNECTED · UNKNOWN</small>
                            </summary>
                            <div className="mm-survival-group__body">
                                <dl>
                                    {group.rows.map((row) => (
                                        <div key={`${group.id}-${row.label}`}>
                                            <dt>{row.label}</dt>
                                            <dd className="mm-value--unavailable">UNKNOWN</dd>
                                        </div>
                                    ))}
                                </dl>
                                <p className="mm-current-field__meta">
                                    PREVIEW ONLY · PROP INTERNAL PROTECTION · RUNTIME UNKNOWN
                                </p>
                            </div>
                        </details>
                    ))}
                </div>
            </PropSection>

            <PropSection
                number="05"
                status="READ ONLY"
                title="CONTRACT COMPLIANCE & DETAILS"
                titleJa="契約準拠・詳細"
            >
                <div className="mm-prop-compliance-grid">
                    {survival.propCompliance.rows.map((row) => (
                        <AuthorityCard
                            key={row.label}
                            label={row.label}
                            labelJa={row.note ?? "現在値・Authority"}
                            value={row.value}
                        />
                    ))}
                </div>
                <details className="mm-prop-detail-disclosure" data-support-details>
                    <summary>PROVIDER / CHALLENGE SUPPORT（対応状況）</summary>
                    <div className="mm-prop-support-groups">
                        <div>
                            <h3>PROVIDERS</h3>
                            {model.providerMatrix.map((entry) => (
                                <SupportDetails entry={entry} key={entry.provider} labelKey="provider" />
                            ))}
                        </div>
                        <div>
                            <h3>CHALLENGES</h3>
                            {model.challengeMatrix.map((entry) => (
                                <SupportDetails entry={entry} key={entry.challenge} labelKey="challenge" />
                            ))}
                        </div>
                    </div>
                </details>
                <details className="mm-prop-detail-disclosure" data-audit-details>
                    <summary>VIEW DETAILS（注意事項・監査説明）</summary>
                    <ul className="mm-prop-notes">
                        {model.notes.map((note) => <li key={note}>{note}</li>)}
                    </ul>
                </details>
            </PropSection>
        </section>
    );
}
