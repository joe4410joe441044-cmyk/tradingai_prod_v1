import { useState } from "react";

import {
    createPropChallengeViewModel,
} from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

export default function MoneyManagementPropChallengeWorkspace({
    survival,
}) {
    const [provider, setProvider] = useState("HyroTrader");
    const [challenge, setChallenge] = useState("CORE");
    const [phase, setPhase] = useState("EVALUATION");
    const model = createPropChallengeViewModel({ provider, challenge, phase });

    return (
        <section
            aria-label="PROP CHALLENGE Money Management"
            className="mm-prop-workspace"
        >
            <div className="mm-prop-controls">
                <label className="mm-configuration-field">
                    <span>Provider</span>
                    <select
                        onChange={(event) => setProvider(event.target.value)}
                        value={provider}
                    >
                        {model.providers.map((value) => (
                            <option key={value} value={value}>{value}</option>
                        ))}
                    </select>
                </label>
                <label className="mm-configuration-field">
                    <span>Challenge</span>
                    <select
                        onChange={(event) => setChallenge(event.target.value)}
                        value={challenge}
                    >
                        {model.challenges.map((value) => (
                            <option key={value} value={value}>{value}</option>
                        ))}
                    </select>
                </label>
                <label className="mm-configuration-field">
                    <span>Phase</span>
                    <select
                        onChange={(event) => setPhase(event.target.value)}
                        value={phase}
                    >
                        {model.phases.map((value) => (
                            <option key={value} value={value}>{value}</option>
                        ))}
                    </select>
                </label>
            </div>

            <div className="mm-prop-authority" role="status">
                <div>
                    <h2>PROP CONTRACT AUTHORITY</h2>
                    <p>
                        {model.provider} / {model.challenge} / {model.phase}
                    </p>
                </div>
                <MoneyManagementZoneBadge
                    label={model.authority.availability}
                    zone="UNKNOWN"
                />
            </div>

            <dl className="mm-prop-facts">
                <div>
                    <dt>Rule Authority</dt>
                    <dd>{model.authority.ruleAuthority}</dd>
                </div>
                <div>
                    <dt>Rule Source</dt>
                    <dd data-rule-source={model.ruleSource}>{model.ruleSource}</dd>
                </div>
                <div>
                    <dt>Adopted Rule Values</dt>
                    <dd>{model.authority.adoptedRuleValues ? "YES" : "NO (0)"}</dd>
                </div>
                <div>
                    <dt>Connected to MM / Execution</dt>
                    <dd>{model.authority.connectedToMmOrExecution ? "YES" : "NO"}</dd>
                </div>
            </dl>

            <div className="mm-operation-notice mm-operation-notice--danger">
                <strong>NOT CONNECTED / NOT A TRADING AUTHORITY</strong>
                <p>
                    PROP画面の完成はPROP Runtime Authorityの完成を意味しません。
                    契約ルールが未確認のため、正式な制限値を推測で適用しません。
                </p>
            </div>

            <section className="mm-prop-section">
                <h3>RULE SOURCE（READ-ONLY）</h3>
                <div className="mm-rule-source-legend">
                    {model.ruleSourceLegend.map((entry) => (
                        <MoneyManagementZoneBadge
                            key={entry.value}
                            label={`${entry.value}${entry.active ? " · ACTIVE" : ""}`}
                            zone={entry.active ? "DANGER_ZONE" : "UNKNOWN"}
                        />
                    ))}
                </div>
                <p className="mm-current-field__note">
                    正式契約が VERIFIED_OFFICIAL になるまで制限値を適用しません。
                    SYNTHETIC / UNVERIFIED / OUTDATED は取引Authorityではありません。
                </p>
            </section>

            <section className="mm-prop-section">
                <h3>CONTRACT RULES（READ-ONLY）</h3>
                <div className="mm-table-wrap">
                    <table className="mm-prop-table">
                        <thead>
                            <tr>
                                <th scope="col">Rule</th>
                                <th scope="col">Value</th>
                                <th scope="col">Source</th>
                            </tr>
                        </thead>
                        <tbody>
                            {model.ruleRows.map((row) => (
                                <tr key={row.label}>
                                    <th scope="row">{row.label}</th>
                                    <td className="mm-value--unavailable">{row.value}</td>
                                    <td>{row.source}</td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            </section>

            <section className="mm-prop-section">
                <h3>PROVIDER / CHALLENGE SUPPORT</h3>
                <div className="mm-prop-matrix">
                    <div>
                        <h4>Providers</h4>
                        <ul>
                            {model.providerMatrix.map((entry) => (
                                <li key={entry.provider}>
                                    <strong>{entry.provider}</strong>
                                    <MoneyManagementZoneBadge
                                        label={entry.support}
                                        zone="UNKNOWN"
                                    />
                                    <span>{entry.note}</span>
                                </li>
                            ))}
                        </ul>
                    </div>
                    <div>
                        <h4>Challenges</h4>
                        <ul>
                            {model.challengeMatrix.map((entry) => (
                                <li key={entry.challenge}>
                                    <strong>{entry.challenge}</strong>
                                    <MoneyManagementZoneBadge
                                        label={entry.support}
                                        zone="UNKNOWN"
                                    />
                                    <span>{entry.note}</span>
                                </li>
                            ))}
                        </ul>
                    </div>
                </div>
            </section>

            <section className="mm-prop-section" aria-label="PROP Account Survival preview">
                <h3>INTERNAL ACCOUNT SURVIVAL MM（PREVIEW ONLY）</h3>
                <p className="mm-current-field__note">
                    PROP契約必須ルールとは別の内部保護プレビューです。NORMAL設定値を
                    流用せず、保存・Runtime・Execution Authorityへ接続しません。
                </p>
                <div className="mm-survival-grid">
                    {survival.groups.map((group) => (
                        <details className="mm-survival-group" key={group.id}>
                            <summary><span>{group.label}</span><small>NOT CONNECTED</small></summary>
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
            </section>

            <section className="mm-prop-section">
                <h3>CONTRACT COMPLIANCE（READ-ONLY）</h3>
                <dl className="mm-metric-list">
                    {survival.propCompliance.rows.map((row) => (
                        <div className="mm-metric-row" key={row.label}>
                            <dt>{row.label}</dt>
                            <dd className={row.value === "UNKNOWN"
                                ? "mm-value--unavailable"
                                : ""}>
                                {row.value}
                                {row.note && <small>{row.note}</small>}
                            </dd>
                        </div>
                    ))}
                </dl>
            </section>

            <ul className="mm-prop-notes">
                {model.notes.map((note) => (
                    <li key={note}>{note}</li>
                ))}
            </ul>
        </section>
    );
}
