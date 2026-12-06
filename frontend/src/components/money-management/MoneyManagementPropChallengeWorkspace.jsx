import { useMemo, useState } from "react";

import {
    createPropChallengeViewModel,
} from "../../features/money-management/view/moneyManagementAuthorityViewModel.js";
import {
    createPropRiskImpactPreview,
    createLegacyMigrationCandidate,
    discardPropDraft,
    isPropConfigurationDirty,
    loadPropConfiguration,
    loadPropDraft,
    PROP_ACCOUNT_UNLINKED,
    PROP_CONTRACT_FIELDS,
    PROP_PROFILE_OPTIONS,
    PROP_SURVIVAL_GROUPS,
    readLegacyPropConfiguration,
    savePropConfiguration,
    savePropDraft,
    validatePropConfiguration,
} from "../../features/money-management/view/propConfigurationModel.js";
import { usePropConfiguration } from "../../features/money-management/hooks/usePropConfiguration.js";
import MoneyManagementPropConfigurationField from "./MoneyManagementPropConfigurationField.jsx";
import MoneyManagementPropSurvivalEditor, {
    MoneyManagementPropCompactRiskChange,
    MoneyManagementPropRiskPreview,
} from "./MoneyManagementPropSurvivalEditor.jsx";
import { MoneyManagementZoneBadge } from "./MoneyManagementRiskPrimitives.jsx";

function getPropStorage() {
    try {
        if (typeof window === "undefined") return null;
        const storage = window.localStorage;
        const probe = "tradingai.moneyManagement.propStorageProbe";
        storage.setItem(probe, "1");
        storage.removeItem(probe);
        return storage;
    } catch {
        return null;
    }
}

function initialDraft(profile) {
    const storage = getPropStorage();
    return loadPropDraft(storage, profile) ?? loadPropConfiguration(storage, profile);
}

function ZoneShell({
    badge = null,
    children,
    defaultExpanded = false,
    number,
    subtitle,
    summary = null,
    title,
    tone,
    zone,
}) {
    const [expanded, setExpanded] = useState(defaultExpanded);
    const bodyId = `mm-prop-zone-body-${zone.toLowerCase()}`;
    return (
        <section
            aria-label={title}
            className={`mm-prop-zone mm-prop-zone--${tone} ${expanded ? "is-expanded" : "is-collapsed"}`}
            data-expanded={expanded ? "true" : "false"}
            data-prop-zone={zone}
        >
            <header className="mm-prop-zone__header">
                <button
                    aria-controls={bodyId}
                    aria-expanded={expanded}
                    className="mm-prop-zone__toggle"
                    onClick={() => setExpanded((current) => !current)}
                    type="button"
                >
                    <span aria-hidden="true" className="mm-prop-zone__number">{number}</span>
                    <span className="mm-prop-zone__heading">
                        <span aria-level="2" className="mm-prop-zone__title" role="heading">{title}</span>
                        <span className="mm-prop-zone__subtitle">{subtitle}</span>
                    </span>
                    {badge}
                    <span aria-hidden="true" className="mm-prop-zone__indicator">
                        {expanded ? "−" : "+"}
                    </span>
                    <span className="mm-prop-zone__toggle-label">
                        {expanded ? "COLLAPSE（閉じる）" : "EXPAND（開く）"}
                    </span>
                </button>
            </header>
            {!expanded && summary && (
                <div className="mm-prop-zone__summary" data-prop-zone-summary={zone}>
                    {summary}
                </div>
            )}
            <div className="mm-prop-zone__body" hidden={!expanded} id={bodyId}>
                {children}
            </div>
        </section>
    );
}

function PropSection({ children, className = "", number, status = null, title, titleJa, zone }) {
    return (
        <section
            className={`mm-dual-config-section ${className}`.trim()}
            data-prop-section={number}
            data-prop-section-zone={zone}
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

function StatusRow({ label, labelJa, note = null, state = null, value }) {
    return (
        <div className="mm-prop-status-summary__row" data-state={state ?? undefined}>
            <span>
                {label}
                <small>{labelJa}</small>
            </span>
            <strong>{value}</strong>
            {note && <small className="mm-prop-status-summary__note">{note}</small>}
        </div>
    );
}

function PropProfileSelection({
    accountId,
    backendAvailable,
    challenge,
    challenges,
    onAccountChange,
    onChallengeChange,
    onPhaseChange,
    onProviderChange,
    phase,
    phases,
    provider,
    providers,
}) {
    return (
        <PropSection
            number="01"
            status="LOCAL PREVIEW"
            title="PROP PROFILE SELECTION"
            titleJa="プロップ契約プロフィール選択"
            zone="SETTINGS"
        >
            <div className="mm-prop-controls">
                <label className="mm-configuration-field">
                    <span>Provider（プロバイダー）</span>
                    <select
                        aria-label="PROP Provider"
                        onChange={(event) => onProviderChange(event.target.value)}
                        value={provider}
                    >
                        {(providers ?? PROP_PROFILE_OPTIONS.providers).map((value) => (
                            <option key={value} value={value}>{value}</option>
                        ))}
                    </select>
                </label>
                <label className="mm-configuration-field">
                    <span>Challenge（チャレンジ）</span>
                    <select
                        aria-label="PROP Challenge"
                        onChange={(event) => onChallengeChange(event.target.value)}
                        value={challenge}
                    >
                        {(challenges ?? PROP_PROFILE_OPTIONS.challenges).map((value) => (
                            <option key={value} value={value}>{value}</option>
                        ))}
                    </select>
                </label>
                <label className="mm-configuration-field">
                    <span>Phase（フェーズ）</span>
                    <select
                        aria-label="PROP Phase"
                        onChange={(event) => onPhaseChange(event.target.value)}
                        value={phase}
                    >
                        {(phases ?? PROP_PROFILE_OPTIONS.phases).map((value) => (
                            <option key={value} value={value}>{value}</option>
                        ))}
                    </select>
                </label>
                <label className="mm-configuration-field">
                    <span>Account（口座ID）</span>
                    <input
                        aria-label="PROP Account ID"
                        onChange={(event) => onAccountChange(event.target.value)}
                        placeholder={PROP_ACCOUNT_UNLINKED}
                        spellCheck={false}
                        type="text"
                        value={accountId}
                    />
                </label>
            </div>
            <div className="mm-prop-profile-summary" role="status">
                <div>
                    <span>SELECTED PROFILE（選択中）</span>
                    <strong>{provider} / {challenge} / {phase}</strong>
                </div>
                <div>
                    <span>PERSISTENCE（保存先）</span>
                    <strong>
                        {backendAvailable
                            ? "BACKEND AUTHORITY · LOCAL PREVIEW"
                            : "LOCAL PREVIEW · BROWSER LOCAL"}
                    </strong>
                </div>
                <div>
                    <span>ACCOUNT（口座）</span>
                    <strong>{accountId || PROP_ACCOUNT_UNLINKED}</strong>
                </div>
            </div>
            <p className="mm-current-field__note" data-state="NOT_CONNECTED">
                RUNTIME NOT CONNECTED · 保存成功は取引ルールのRuntime適用ではありません。Runtime適用状態は② MONITORINGで確認してください。
            </p>
            <p className="mm-current-field__note">
                {provider} / {challenge} / {phase} / {accountId || PROP_ACCOUNT_UNLINKED} の設定はProvider・Challenge・Phase・Account別に分離して保存します。
                NORMAL TRADING設定の読込・上書き・流用は行いません。この画面からRuntime・Execution・注文へは接続しません。
            </p>
        </PropSection>
    );
}

function PropProfileConfiguration(props) {
    const configuration = props.backend?.configuration;
    const revision = configuration?.configurationRevision ?? 0;
    const loadedAccount = configuration?.accountId ?? PROP_ACCOUNT_UNLINKED;
    const editorKey = `${props.accountId || PROP_ACCOUNT_UNLINKED}::${loadedAccount}::${revision}`;
    return <PropConfigurationEditor key={editorKey} {...props} />;
}

function PropConfigurationEditor({
    accountId,
    backend,
    challenge,
    challenges,
    onAccountChange,
    onChallengeChange,
    onPhaseChange,
    onProviderChange,
    phase,
    phases,
    provider,
    providers,
    survival,
}) {
    const profile = { provider, challenge, phase };
    const backendSaved = backend?.savedConfiguration ?? null;
    const backendPersisted = Boolean(backend?.persisted);
    const initialSaved = backendPersisted && backendSaved
        ? backendSaved
        : loadPropConfiguration(getPropStorage(), profile);
    const initialDraftValue = backendPersisted && backendSaved
        ? backendSaved
        : initialDraft(profile);
    const [saved, setSaved] = useState(initialSaved);
    const [draft, setDraft] = useState(initialDraftValue);
    const [fieldErrors, setFieldErrors] = useState(() => validatePropConfiguration(initialDraftValue).errors);
    const [feedback, setFeedback] = useState(
        backendPersisted
            ? `BACKEND LOADED（Backend保存値）/ REV ${backend?.configuration?.configurationRevision ?? 0} · VALIDATED · RUNTIME NOT CONNECTED`
            : null,
    );
    const [storageAvailable] = useState(() => Boolean(getPropStorage()));

    const backendAvailable = Boolean(backend?.backendAvailable);
    const backendConfigurationStatus = backend?.configurationStatus ?? "NOT_CONFIGURED";
    const backendContractStatus = backend?.contractVerificationStatus ?? "UNKNOWN";
    const backendRuntimeConnection = backend?.runtimeConnection ?? "NOT_CONNECTED";
    const backendSaving = Boolean(backend?.saving);
    const legacySaved = readLegacyPropConfiguration(getPropStorage(), profile);
    const migration = createLegacyMigrationCandidate(legacySaved, profile, accountId);

    const model = createPropChallengeViewModel({ provider, challenge, phase });
    const preview = useMemo(
        () => createPropRiskImpactPreview(saved, draft),
        [saved, draft],
    );
    const dirty = isPropConfigurationDirty(saved, draft);
    const contractErrorCount = PROP_CONTRACT_FIELDS.filter(
        (field) => fieldErrors?.[field.key],
    ).length;
    const fieldErrorCount = Object.keys(fieldErrors ?? {}).length;

    const applyDraft = (nextDraft) => {
        const validation = validatePropConfiguration(nextDraft);
        setDraft(nextDraft);
        setFieldErrors(validation.errors);
        setFeedback(null);
        const storage = getPropStorage();
        if (storage) savePropDraft(storage, nextDraft);
    };

    const changeSetting = (key, value) => {
        applyDraft({
            ...draft,
            settings: { ...draft.settings, [key]: value },
        });
    };

    const changeContractRule = (key, value) => {
        applyDraft({
            ...draft,
            contractRuleSource: "USER_ENTERED_UNVERIFIED",
            contractRules: { ...draft.contractRules, [key]: value },
        });
    };

    const resetDraft = () => {
        const storage = getPropStorage();
        if (storage) discardPropDraft(storage, draft.profile);
        setDraft(saved);
        setFieldErrors({});
        setFeedback("RESET TO SAVED（保存値へ戻しました）。Runtime適用値ではありません。");
    };

    const save = () => {
        const storage = getPropStorage();
        if (!storage) {
            setFeedback("LOCAL STORAGE UNAVAILABLE（保存できません）。この画面を離れると変更は失われます。");
            return;
        }
        const validation = validatePropConfiguration(draft);
        if (!validation.valid) {
            setFieldErrors(validation.errors);
            setFeedback("VALIDATION BLOCKED（検証不可）。入力値を修正してください。");
            return;
        }
        try {
            const result = savePropConfiguration(storage, draft, saved.revision);
            setSaved(result);
            setDraft(result);
            setFieldErrors({});
            discardPropDraft(storage, draft.profile);
            setFeedback(`LOCAL SAVED（ブラウザ内保存）/ REV ${result.revision} · PREVIEW ONLY · NOT RUNTIME APPLIED`);
        } catch (error) {
            if (error?.code === "PROP_CONFIGURATION_REVISION_CONFLICT") {
                const reloaded = loadPropConfiguration(storage, draft.profile);
                setSaved(reloaded);
                setDraft(reloaded);
                setFieldErrors({});
                setFeedback("REVISION CONFLICT（別タブで保存済み）。最新の保存値を再読込しました。再編集してください。");
                return;
            }
            setFeedback(`SAVE NOT COMPLETED（保存未完了）: ${error?.code ?? "UNKNOWN_ERROR"}`);
        }
    };

    const saveToBackend = async () => {
        const validation = validatePropConfiguration(draft);
        if (!validation.valid) {
            setFieldErrors(validation.errors);
            setFeedback("VALIDATION BLOCKED（検証不可）。Backendへ保存しません。");
            return;
        }
        if (!backendAvailable) {
            setFeedback("BACKEND UNAVAILABLE（Backend未接続）。LOCAL PREVIEWのみ保存できます。");
            return;
        }
        try {
            const result = await backend.save(draft);
            setFieldErrors({});
            const storage = getPropStorage();
            if (storage) discardPropDraft(storage, draft.profile);
            setFeedback(
                `BACKEND SAVED / REV ${result?.configurationRevision ?? "?"} · VALIDATED · CONTRACT ${backendContractStatus} · RUNTIME NOT CONNECTED`,
            );
        } catch (error) {
            if (error?.code === "REVISION_CONFLICT") {
                setFeedback("REVISION CONFLICT（別端末などで保存済み）。最新のBackend値を再読込しました。再編集してください。");
                return;
            }
            if (error?.code === "UNAUTHORIZED" || error?.code === "FORBIDDEN") {
                setFeedback("OPERATOR AUTH REQUIRED（Backend保存にはOperator認証が必要です）。");
                return;
            }
            if (error?.code === "VALIDATION_ERROR") {
                setFieldErrors(validation.errors);
                setFeedback("BACKEND VALIDATION BLOCKED（Backendで検証失敗）。入力値を修正してください。");
                return;
            }
            setFeedback(`BACKEND SAVE NOT COMPLETED（保存未完了）: ${error?.code ?? "UNKNOWN_ERROR"}`);
        }
    };

    const migrateLegacy = async () => {
        if (!migration || !backendAvailable) return;
        try {
            const result = await backend.save(migration.draft);
            setFeedback(
                `MIGRATED LOCAL PREVIEW TO BACKEND / REV ${result?.configurationRevision ?? "?"} · REVIEW BEFORE USE · RUNTIME NOT CONNECTED`,
            );
        } catch (error) {
            setFeedback(`MIGRATION NOT COMPLETED（移行未完了）: ${error?.code ?? "UNKNOWN_ERROR"}`);
        }
    };

    const statusText = storageAvailable
        ? saved.savedAt
            ? `LOCAL SAVED · REV ${saved.revision} · ${saved.savedAt}`
            : "SYNTHETIC PREVIEW DEFAULT · NOT YET SAVED"
        : "LOCAL STORAGE UNAVAILABLE · CHANGES NOT PERSISTED";

    const configurationState = dirty
        ? "UNSAVED CHANGES"
        : backendPersisted
            ? `${backendConfigurationStatus} · BACKEND`
            : saved.savedAt
                ? "SAVED · BROWSER LOCAL"
                : "SYNTHETIC PREVIEW DEFAULT";
    const blockers = !storageAvailable
        ? "LOCAL STORAGE UNAVAILABLE"
        : fieldErrorCount > 0
            ? "VALIDATION BLOCKED"
            : !backendAvailable
                ? "BACKEND UNAVAILABLE (LOCAL PREVIEW ONLY)"
                : "NONE DETECTED";

    return (
        <div className="mm-prop-zones">
            <ZoneShell
                badge={<MoneyManagementZoneBadge label="EDITABLE · LOCAL PREVIEW" zone="UNKNOWN" />}
                number="①"
                subtitle="設定・変更エリア"
                summary={(
                    <div className="mm-prop-zone__summary-grid">
                        <div>
                            <small>SELECTED PROFILE</small>
                            <strong>{provider} / {challenge} / {phase}</strong>
                        </div>
                        <div>
                            <small>PREVIEW</small>
                            <strong>LOCAL PREVIEW</strong>
                        </div>
                        <div>
                            <small>PERSISTENCE</small>
                            <strong>{storageAvailable ? "BROWSER LOCAL" : "LOCAL STORAGE UNAVAILABLE"}</strong>
                        </div>
                        {dirty && (
                            <div data-state="unsaved">
                                <small>CHANGES</small>
                                <strong>UNSAVED CHANGES</strong>
                            </div>
                        )}
                        {fieldErrorCount > 0 && (
                            <div data-state="error">
                                <small>VALIDATION</small>
                                <strong>{fieldErrorCount} ERROR</strong>
                            </div>
                        )}
                    </div>
                )}
                title="PROP CHALLENGE SETTINGS"
                tone="settings"
                zone="SETTINGS"
            >
                <p className="mm-prop-config-groups" data-prop-config-groups="phase3">
                    GROUP 1 Provider / Challenge / Phase。
                    GROUP 2 Contract Rules。
                    GROUP 3 Personal MM（ACCOUNT SURVIVAL MM）。
                    GROUP 4 Emergency / Safety。
                    Contract Rules と Personal MM は別データです。未接続の機能は稼働中と表示しません。
                </p>

                <PropProfileSelection
                    accountId={accountId}
                    backendAvailable={backendAvailable}
                    challenge={challenge}
                    challenges={challenges}
                    onAccountChange={onAccountChange}
                    onChallengeChange={onChallengeChange}
                    onPhaseChange={onPhaseChange}
                    onProviderChange={onProviderChange}
                    phase={phase}
                    phases={phases}
                    provider={provider}
                    providers={providers}
                />

                <PropSection
                    number="02"
                    status="USER_ENTERED_UNVERIFIED"
                    title="PROP CONTRACT RULES"
                    titleJa="プロップ契約条件（手動入力・プレビュー保存）"
                    zone="SETTINGS"
                >
                    <div className="mm-prop-contract-state">
                        <strong>USER_ENTERED_UNVERIFIED</strong>
                        <span>公式検証済みではありません。内部MM防御設定とは別データです。</span>
                    </div>
                    <details className="mm-prop-contract-disclosure" open>
                        <summary>
                            <span>CONTRACT INPUTS（契約条件を編集）</span>
                            <span>
                                TARGET {draft.contractRules.profitTarget}% · MAX LOSS {draft.contractRules.maximumLossLimit}%
                                {contractErrorCount > 0 ? ` · ${contractErrorCount} ERROR` : ""}
                            </span>
                        </summary>
                        <div className="mm-prop-contract-grid">
                            {PROP_CONTRACT_FIELDS.map((field) => (
                                <MoneyManagementPropConfigurationField
                                    error={fieldErrors?.[field.key] ?? null}
                                    field={field}
                                    key={field.key}
                                    onChange={(value) => changeContractRule(field.key, value)}
                                    value={draft.contractRules[field.key]}
                                />
                            ))}
                        </div>
                    </details>
                    <p className="mm-current-field__meta">
                        CONTRACT RULE SOURCE {draft.contractRuleSource ?? "UNKNOWN"} · RUNTIME NOT_CONNECTED
                    </p>
                </PropSection>

                <PropSection
                    number="03"
                    status="NOT CONNECTED"
                    title="ACCOUNT SURVIVAL MM"
                    titleJa="口座存続マネーマネジメント（主要設定）"
                    zone="SETTINGS"
                >
                    <div className="mm-prop-status-banner" role="status">
                        <div>
                            <strong>LOCAL PREVIEW · NOT RUNTIME APPLIED</strong>
                            <span>{statusText}</span>
                        </div>
                        <div className="mm-prop-status-banner__badges">
                            <MoneyManagementZoneBadge label={dirty ? "UNSAVED CHANGES" : "NO UNSAVED CHANGES"} zone={dirty ? "DANGER_ZONE" : "UNKNOWN"} />
                            <MoneyManagementZoneBadge label={`ERRORS ${fieldErrorCount}`} zone={fieldErrorCount > 0 ? "DANGER_ZONE" : "UNKNOWN"} />
                        </div>
                    </div>
                    <div className="mm-prop-safety-strip">
                        <strong>BROWSER LOCAL</strong>
                        <span>ブラウザ内保存のみ。端末間同期・Runtime適用・注文権限の変更は行いません。</span>
                    </div>

                    <MoneyManagementPropSurvivalEditor
                        draft={draft}
                        fieldErrors={fieldErrors}
                        groups={PROP_SURVIVAL_GROUPS}
                        onChange={changeSetting}
                        preview={preview}
                    />
                </PropSection>

                <MoneyManagementPropCompactRiskChange preview={preview} />

                <details className="mm-prop-config-group" data-prop-config-group="emergency">
                    <summary>
                        <span>EMERGENCY / SAFETY</span>
                        <span data-state="NOT_CONNECTED">NOT CONNECTED</span>
                    </summary>
                    <p>
                        Emergency Stop、Fail-Closed、Operator Override は、このPROPローカル設定では編集しません。
                        未接続のため稼働中とは表示しません。Contract Rules や Personal MM の保存では解除しません。
                    </p>
                </details>

                <footer className="mm-prop-actions" aria-label="PROP configuration actions">
                    <span>
                        {dirty ? "UNSAVED CHANGES（未保存）" : "SAVED（保存済み）"}
                        {" · "}REV {backendPersisted ? backend?.configuration?.configurationRevision : saved.revision}
                    </span>
                    <div className="mm-action-row">
                        <button disabled={!dirty} onClick={resetDraft} type="button">RESET TO SAVED</button>
                        <button disabled={!dirty} onClick={resetDraft} type="button">DISCARD CHANGES</button>
                        <button disabled={!storageAvailable} onClick={save} type="button">SAVE LOCAL PREVIEW</button>
                        <button
                            disabled={!backendAvailable || backendSaving || fieldErrorCount > 0}
                            onClick={saveToBackend}
                            type="button"
                        >
                            {backendSaving ? "SAVING BACKEND..." : "SAVE CONFIGURATION (BACKEND)"}
                        </button>
                        {migration && !backendPersisted && backendAvailable && (
                            <button disabled={backendSaving} onClick={migrateLegacy} type="button">
                                MIGRATE LOCAL PREVIEW TO BACKEND
                            </button>
                        )}
                    </div>
                    <p className="mm-current-field__meta" data-backend-state={backendConfigurationStatus}>
                        BACKEND {backendAvailable ? "AVAILABLE" : "UNAVAILABLE"}
                        {" · "}CONFIGURATION {backendConfigurationStatus}
                        {" · "}CONTRACT {backendContractStatus}
                        {" · "}RUNTIME {backendRuntimeConnection}
                    </p>
                    {backend?.error && (
                        <p className="mm-current-field__note" data-state="error" role="alert">
                            BACKEND ERROR（接続・保存エラー）: {backend.error.code ?? "UNKNOWN_ERROR"}
                        </p>
                    )}
                    {backend?.conflict && (
                        <p className="mm-current-field__note" data-state="error" role="alert">
                            REVISION CONFLICT（最新値を再読込済み）。再編集して保存してください。
                        </p>
                    )}
                    {feedback && <p aria-live="polite">{feedback}</p>}
                </footer>
            </ZoneShell>

            <ZoneShell
                badge={<MoneyManagementZoneBadge label="READ ONLY · VERIFICATION" zone="UNKNOWN" />}
                number="②"
                subtitle="設定結果・リスク確認エリア"
                summary={(
                    <div className="mm-prop-zone__summary-grid">
                        <div>
                            <small>RUNTIME</small>
                            <strong data-state="NOT_CONNECTED">NOT CONNECTED</strong>
                        </div>
                        <div>
                            <small>EFFECTIVE MM</small>
                            <strong>UNKNOWN</strong>
                        </div>
                        <div data-state={fieldErrorCount > 0 ? "error" : "ok"}>
                            <small>WARNINGS</small>
                            <strong>{fieldErrorCount}</strong>
                        </div>
                        <div data-state={blockers === "NONE DETECTED" ? "ok" : "error"}>
                            <small>BLOCKERS</small>
                            <strong>{blockers}</strong>
                        </div>
                    </div>
                )}
                title="PROP MM MONITORING & VERIFICATION"
                tone="verification"
                zone="VERIFICATION"
            >
                <PropSection
                    number="04"
                    status={preview.valid ? "PREVIEW" : "VALIDATION BLOCKED"}
                    title="RISK IMPACT PREVIEW"
                    titleJa="設定変更によるリスク影響（Before / After）"
                    zone="VERIFICATION"
                >
                    <MoneyManagementPropRiskPreview draft={draft} preview={preview} />
                </PropSection>

                <PropSection
                    className="mm-dual-config-section--authority"
                    number="05"
                    status={model.authority.availability}
                    title="PROP CONTRACT AUTHORITY"
                    titleJa="契約ルール権限"
                    zone="VERIFICATION"
                >
                    <p className="mm-prop-section-intro">
                        Authorityは「誰の値が取引判断へ採用されるか」を示します。このLocal PreviewはRuntime・MM・Executionへ接続されません。
                    </p>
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
                                この画面で入力・保存した値はブラウザ内のプレビュー設定であり、PROP Runtime Authorityではありません。
                                未確認の契約値を推測・採用せず、取引権限を変更しません。
                            </p>
                        </div>
                    </details>
                </PropSection>

                <PropSection
                    number="06"
                    status="READ ONLY"
                    title="CONTRACT COMPLIANCE & DETAILS"
                    titleJa="契約準拠・詳細"
                    zone="VERIFICATION"
                >
                    <div className="mm-prop-compliance-boundary" role="note">
                        <strong>CONFIGURATION COMPARISON ONLY</strong>
                        <span>設定値同士の比較です。Runtime未接続のため実際の契約遵守状況・違反判定は行いません。</span>
                    </div>
                    <h3 className="mm-prop-subheading">CONFIGURED RULE COMPARISON（設定値比較）</h3>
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
                            <li>ブラウザ内保存はサーバー保存ではなく、Runtime適用済みでもありません。</li>
                            <li>UNKNOWNの実測値は0へ変換せず、算出不能な値はNOT CALCULABLEとして表示します。</li>
                        </ul>
                    </details>
                </PropSection>

                <PropSection
                    number="07"
                    status="READ ONLY"
                    title="MM STATUS SUMMARY"
                    titleJa="状態サマリー（設定と適用は別状態）"
                    zone="VERIFICATION"
                >
                    <div className="mm-prop-status-summary" role="status">
                        <StatusRow
                            label="SELECTED PROFILE"
                            labelJa="選択中のPROPプロフィール"
                            value={`${provider} / ${challenge} / ${phase} / ${accountId || PROP_ACCOUNT_UNLINKED}`}
                        />
                        <StatusRow
                            label="CONFIGURATION"
                            labelJa="設定状態"
                            note="CONFIGURED ≠ EFFECTIVE"
                            state={dirty ? "UNSAVED" : "SAVED"}
                            value={configurationState}
                        />
                        <StatusRow
                            label="PERSISTENCE"
                            labelJa="保存先"
                            value={backendAvailable ? "BACKEND AUTHORITY (+ LOCAL PREVIEW)" : storageAvailable ? "BROWSER LOCAL" : "LOCAL STORAGE UNAVAILABLE"}
                        />
                        <StatusRow
                            label="CONTRACT VERIFICATION"
                            labelJa="契約確認状態"
                            note="UNVERIFIED ≠ OFFICIALLY VERIFIED"
                            value={backendContractStatus}
                        />
                        <StatusRow
                            label="RUNTIME CONNECTION"
                            labelJa="Runtime接続状態"
                            state="NOT_CONNECTED"
                            value="NOT CONNECTED"
                        />
                        <StatusRow
                            label="EFFECTIVE MM"
                            labelJa="実際の適用状態"
                            note="NOT CONNECTED ≠ DISABLED / UNKNOWN ≠ SAFE"
                            value="UNKNOWN"
                        />
                        <StatusRow
                            label="CONFIGURATION REVISION"
                            labelJa="設定リビジョン"
                            value={`${backendPersisted ? backend?.configuration?.configurationRevision : saved.revision}`}
                        />
                        <StatusRow
                            label="WARNINGS"
                            labelJa="検証警告件数"
                            value={`${fieldErrorCount}`}
                        />
                        <StatusRow
                            label="BLOCKERS"
                            labelJa="設定上のブロッカー"
                            note="Runtime・契約遵守の判定ではありません。"
                            value={blockers}
                        />
                    </div>
                    <p className="mm-current-field__meta">
                        SAVED ≠ RUNTIME APPLIED · LOCAL PREVIEW ≠ LIVE TRADING · USER ENTERED ≠ OFFICIALLY VERIFIED
                    </p>
                </PropSection>
            </ZoneShell>
        </div>
    );
}

export default function MoneyManagementPropChallengeWorkspace({
    survival,
}) {
    const backend = usePropConfiguration();
    const {
        accountId,
        challenge,
        challenges,
        phase,
        phases,
        provider,
        providers,
    } = backend;

    return (
        <section
            aria-label="PROP CHALLENGE Money Management"
            className="mm-prop-workspace mm-dual-config-workspace"
            data-runtime-application="NOT_CONNECTED"
        >
            <PropProfileConfiguration
                accountId={accountId}
                backend={backend}
                challenge={challenge}
                challenges={challenges}
                key={`${provider}::${challenge}::${phase}`}
                onAccountChange={backend.setAccountId}
                onChallengeChange={backend.setChallenge}
                onPhaseChange={backend.setPhase}
                onProviderChange={backend.setProvider}
                phase={phase}
                phases={phases}
                provider={provider}
                providers={providers}
                survival={survival}
            />
        </section>
    );
}
