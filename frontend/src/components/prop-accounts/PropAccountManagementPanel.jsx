import { useEffect, useMemo, useState } from "react";

import {
    EMPTY_REGISTRATION_INPUT,
    FREE_TRIAL,
    PAID_CHALLENGE,
    REGISTRATION_STATUS,
    VERIFICATION_STATUS,
    buildRegistrationRequest,
    buildRegistrationRequestId,
    classifyVerificationResult,
    deriveAccountLifecycle,
    listManagementAccounts,
    normalizeUniverse,
    validateRegistrationInput,
} from "../../features/prop-accounts/accountManagementModel.js";
import { accountManagementClient } from "../../features/prop-accounts/accountManagementClient.js";
import { PROP_CONTRACT_PROVIDERS } from "../../features/prop-accounts/hyroContractCatalog.js";

/* =================================================
   ACCOUNT MANAGEMENT — compact expandable panel for the PROP ACCOUNT
   SELECTION area of ACCOUNT STATUS.

   Read-only viewing is separated from management mutations:
   - Viewing the registered account list, lifecycle, alias and connection
     status never grants registration or execution authority.
   - Registration is a CLAIMED context until the canonical CC registry
     returns a verified identity. In the isolated preview a fixture client
     demonstrates the workflow; in production the submit action is disabled
     because the canonical registration endpoint is not yet wired.

   No credential material is ever collected, stored or logged.
================================================= */

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);

const FILTERS = Object.freeze([
    { id: "ACTIVE", label: "Active（有効）" },
    { id: "ARCHIVED", label: "Archived / Expired（保管・失効）" },
    { id: "ALL", label: "All（すべて）" },
]);

function accountFilterMatch(account, filter) {
    if (filter === "ALL") return true;
    if (filter === "ACTIVE") return account.lifecycle.executable === true;
    return account.lifecycle.executable === false;
}

function AccountRow({ account, selected, onSelect }) {
    const lifecycle = account.lifecycle ?? deriveAccountLifecycle(account);
    const shown = (value, fallback = "—") => (value === null || value === undefined || value === "" ? fallback : String(value));
    return (
        <button
            type="button"
            className={`am-account-row${selected ? " am-account-row--selected" : ""}`}
            onClick={() => onSelect(account.accountId)}
            data-testid={`am-account-row-${account.accountId}`}
        >
            <span className="am-account-row-id" data-testid={`am-account-id-${account.accountId}`}>{account.accountId}</span>
            <span className="am-account-row-label">{shown(account.alias ?? account.label)}</span>
            <span className={`am-lifecycle-badge am-lifecycle-badge--${lifecycle.state.toLowerCase()}`} data-testid={`am-lifecycle-${account.accountId}`}>
                {lifecycle.state}
            </span>
            <span className="am-account-row-verified" data-testid={`am-verified-${account.accountId}`}>
                {account.verified ? "VERIFIED" : "UNVERIFIED"}
            </span>
        </button>
    );
}

function AccountDetail({ account }) {
    if (!account) {
        return <p className="am-empty" data-testid="am-account-detail-empty">アカウントを選択してください。</p>;
    }
    const lifecycle = account.lifecycle ?? deriveAccountLifecycle(account);
    return (
        <div className="am-account-detail" data-testid="am-account-detail">
            <div className="am-detail-row"><span>Account ID（口座ID）</span><code>{account.accountId}</code></div>
            <div className="am-detail-row"><span>Alias（別名）</span><span>{account.alias ?? "—"}</span></div>
            <div className="am-detail-row"><span>External Ref（外部参照）</span><span>{account.externalAccountRef ?? "—"}</span></div>
            <div className="am-detail-row"><span>Lifecycle（状態）</span><span className={`am-lifecycle-badge am-lifecycle-badge--${lifecycle.state.toLowerCase()}`}>{lifecycle.state}</span></div>
            <div className="am-detail-row"><span>Lifecycle Authority（状態の権威）</span><span>{lifecycle.authority}</span></div>
            <div className="am-detail-row"><span>Connection（接続）</span><span>{account.connectionState ?? "NOT_CONNECTED"}</span></div>
            <div className="am-detail-row"><span>Verified（検証）</span><span>{account.verified ? "VERIFIED" : "UNVERIFIED"}</span></div>
            <div className="am-detail-row"><span>Executable（実行対象）</span><span>{lifecycle.executable ? "ELIGIBLE" : "NOT ELIGIBLE"}</span></div>
        </div>
    );
}

function RegistrationForm({ formMode, onFormModeChange, draft, onDraftChange, operationsEnabled, isolatedPreview, busy, result, onClearResult, onSubmit }) {
    const programId = text(draft.programId) ?? "";
    const provider = PROP_CONTRACT_PROVIDERS[0];
    const program = provider.programs.find((p) => p.id === programId) ?? provider.programs[0];
    const versionId = text(draft.versionId) ?? "";
    const version = program.versions.find((v) => v.id === versionId) ?? program.versions[0];
    const sizes = program.sizes;
    const phases = version?.phases ?? program.versions[0]?.phases ?? [];

    const setField = (field, value) => onDraftChange({ ...draft, [field]: value });

    return (
        <div className="am-registration-form" data-testid="am-registration-form">
            <div className="am-form-mode" data-testid="am-form-mode">
                <button type="button" className={`am-mode-option${formMode === FREE_TRIAL ? " am-mode-option--selected" : ""}`} onClick={() => onFormModeChange(FREE_TRIAL)} data-testid="am-mode-free-trial">FREE TRIAL</button>
                <button type="button" className={`am-mode-option${formMode === PAID_CHALLENGE ? " am-mode-option--selected" : ""}`} onClick={() => onFormModeChange(PAID_CHALLENGE)} data-testid="am-mode-paid-challenge">PAID CHALLENGE</button>
            </div>

            {formMode === PAID_CHALLENGE && (
                <div className="am-form-catalog" data-testid="am-form-catalog">
                    <label className="am-form-field">
                        <span>CHALLENGE PROGRAM（プログラム）</span>
                        <select value={programId} onChange={(e) => onDraftChange({ ...draft, programId: e.target.value, versionId: "", accountSize: "", phaseId: "" })} data-testid="am-program-input">
                            {provider.programs.map((p) => <option key={p.id} value={p.id}>{p.label}{p.status === "DISCONTINUED" ? " · DISCONTINUED" : ""}</option>)}
                        </select>
                    </label>
                    <label className="am-form-field">
                        <span>CONTRACT VERSION（契約バージョン）</span>
                        <select value={versionId} onChange={(e) => onDraftChange({ ...draft, versionId: e.target.value, phaseId: "" })} data-testid="am-version-input">
                            {program.versions.map((v) => <option key={v.id} value={v.id}>{v.label}</option>)}
                        </select>
                    </label>
                    <label className="am-form-field">
                        <span>ACCOUNT SIZE（口座サイズ）</span>
                        <select value={draft.accountSize ?? ""} onChange={(e) => onDraftChange({ ...draft, accountSize: e.target.value === "" ? "" : Number(e.target.value) })} data-testid="am-size-input">
                            {sizes.map((s) => <option key={s.amount} value={s.amount}>{Number(s.amount).toLocaleString("en-US")}</option>)}
                        </select>
                    </label>
                    <label className="am-form-field">
                        <span>PHASE（フェーズ）</span>
                        <select value={draft.phaseId ?? ""} onChange={(e) => setField("phaseId", e.target.value)} data-testid="am-phase-input">
                            {phases.map((p) => <option key={p.id} value={p.id}>{p.label}</option>)}
                        </select>
                    </label>
                </div>
            )}

            <label className="am-form-field">
                <span>EXTERNAL ACCOUNT REFERENCE（外部口座参照）</span>
                <input type="text" value={draft.externalAccountRef ?? ""} onChange={(e) => setField("externalAccountRef", e.target.value)} placeholder="challenge-…" data-testid="am-external-ref-input" />
            </label>
            <label className="am-form-field">
                <span>ACCOUNT ALIAS（別名・任意）</span>
                <input type="text" value={draft.accountAlias ?? ""} onChange={(e) => setField("accountAlias", e.target.value)} placeholder="New Trial" data-testid="am-alias-input" />
            </label>

            <div className="am-form-note" data-testid="am-form-note">
                入力は「主張された登録コンテキスト」であり、正規の検証済み口座ではありません。
            </div>

            <button
                type="button"
                className="am-submit"
                disabled={busy || !operationsEnabled}
                onClick={onSubmit}
                data-testid="am-submit"
            >
                {isolatedPreview
                    ? "REGISTER（プレビュー・フィクスチャ）"
                    : "REGISTER（正規エンドポイント）"}
            </button>

            {result && (
                <div className="am-result" data-testid="am-registration-result">
                    <span className={`am-result-status am-result-status--${result.status.toLowerCase()}`} data-testid="am-registration-status">{result.status}</span>
                    <button type="button" className="am-result-clear" onClick={onClearResult} data-testid="am-result-clear">×</button>
                </div>
            )}
            {busy && <span className="am-busy" data-testid="am-busy">登録処理中…</span>}
        </div>
    );
}

export default function PropAccountManagementPanel({
    accounts = [],
    onAccountsChange = () => {},
    onSelectAccount = () => {},
    client = accountManagementClient,
    isolatedPreview = false,
}) {
    const [filter, setFilter] = useState("ACTIVE");
    const [formMode, setFormMode] = useState(FREE_TRIAL);
    const [draft, setDraft] = useState(EMPTY_REGISTRATION_INPUT);
    const [result, setResult] = useState(null);
    const [busy, setBusy] = useState(false);
    const [selectedAccountId, setSelectedAccountId] = useState(null);
    const [discoveryState, setDiscoveryState] = useState("NOT_ATTEMPTED");
    const [verifyState, setVerifyState] = useState(null);
    const [refreshState, setRefreshState] = useState(null);
    const [lifecycleState, setLifecycleState] = useState(null);
    const [universeState, setUniverseState] = useState(null);

    useEffect(() => {
        // Read-only account listing is safe in BOTH preview and production:
        // it is a GET against the operator-session-authenticated registry and
        // never mutates state or grants execution authority. Only the
        // mutation / verification / refresh / discovery actions remain gated
        // behind isolatedPreview. The listing fails closed to an empty list
        // when the canonical registry endpoint is not yet reachable.
        if (accounts.length > 0) return undefined;
        let active = true;
        client.listAccounts().then((res) => {
            if (active && res.ok && Array.isArray(res.accounts)) onAccountsChange(res.accounts);
        });
        return () => { active = false; };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    const normalized = useMemo(
        () => listManagementAccounts(accounts, { activeOnly: false }),
        [accounts],
    );
    const filtered = normalized.filter((account) => accountFilterMatch(account, filter));
    const selectedAccount = normalized.find((a) => a.accountId === selectedAccountId) ?? null;
    const catalogPrograms = PROP_CONTRACT_PROVIDERS[0].programs;

    const runDiscovery = async () => {
        setDiscoveryState("CHECKING");
        const res = await client.discover();
        setDiscoveryState(res.ok ? "AVAILABLE" : "UNAVAILABLE");
    };

    const selectAccount = (id) => {
        setSelectedAccountId(id);
        // Account-scoped results must not leak across account switches.
        setVerifyState(null);
        setRefreshState(null);
        setUniverseState(null);
        onSelectAccount(id);
    };

    const runVerify = async () => {
        if (!selectedAccountId) return;
        setVerifyState({ status: VERIFICATION_STATUS.UNKNOWN });
        const res = await client.verify(selectedAccountId);
        setVerifyState({
            status: classifyVerificationResult(res),
            detail: res.code ?? null,
        });
    };

    const runRefresh = async () => {
        if (!selectedAccountId) return;
        setRefreshState({ status: "CHECKING" });
        const res = await client.refresh(selectedAccountId);
        setRefreshState({
            status: res.freshness ?? (res.ok ? "NO_OBSERVATION" : "UNAVAILABLE"),
            observation: res.observation ?? null,
            detail: res.code ?? null,
        });
        const uni = await client.universe(selectedAccountId);
        setUniverseState(normalizeUniverse(uni?.universe));
    };

    const runLifecycle = async (action) => {
        if (!selectedAccountId) return;
        setLifecycleState({ status: "PENDING", action });
        const res = await client.lifecycle(selectedAccountId, action);
        setLifecycleState({
            status: res.ok ? (res.state ?? res.lifecycleState ?? "APPLIED") : "UNAVAILABLE",
            action,
            detail: res.code ?? null,
        });
    };

    const submitRegistration = async () => {
        setResult(null);
        const validation = validateRegistrationInput(
            { ...draft, accountType: formMode },
            { catalogPrograms: formMode === PAID_CHALLENGE ? catalogPrograms : null },
        );
        if (!validation.valid) {
            setResult({ status: REGISTRATION_STATUS.REGISTRATION_FAILED, detail: validation.errors.join(", ") });
            return;
        }
        setBusy(true);
        try {
            const request = buildRegistrationRequest(validation.draft, {
                registrationRequestId: buildRegistrationRequestId(),
            });
            const res = await client.register(request);
            setResult({
                status: res.classification ?? REGISTRATION_STATUS.REGISTRATION_FAILED,
                detail: res.code ?? null,
                identity: res.identity ?? null,
            });
            if (res.ok && res.identity?.account_id) {
                // Append the newly claimed account to the list (fixture only).
                const newAccount = {
                    accountSummary: {
                        accountId: res.identity.account_id,
                        label: validation.draft.accountAlias ?? "HyroTrader Registered",
                        accountType: "PROP",
                        program: "HYROTRADER",
                        planId: formMode === FREE_TRIAL ? "free-trial" : text(draft.programId) ?? "one-step",
                        phase: formMode === FREE_TRIAL ? "FREE_TRIAL" : (res.identity.prop_phase ?? "CHALLENGE"),
                        currency: "USDT",
                        platform: formMode === FREE_TRIAL ? "HYRO_MCP" : "BYBIT_DEMO",
                        environment: "EXTERNAL_SIMULATION",
                        externalAccountRef: validation.draft.externalAccountRef,
                        alias: validation.draft.accountAlias,
                    },
                    connection: { state: "NOT_CONNECTED" },
                    lifecycleState: "REGISTERED",
                    lifecycle: { state: "ACTIVE", authority: "OPERATOR_SUPPLIED", observedAt: null },
                    verified: false,
                    historical: false,
                };
                onAccountsChange([...accounts, newAccount]);
            }
        } finally {
            setBusy(false);
        }
    };

    return (
        <div className="am-panel" data-testid="am-panel">
            <div className="am-toolbar" data-testid="am-toolbar">
                <div className="am-filters" data-testid="am-filters">
                    {FILTERS.map((entry) => (
                        <button key={entry.id} type="button" className={`am-filter${filter === entry.id ? " am-filter--selected" : ""}`} onClick={() => setFilter(entry.id)} data-testid={`am-filter-${entry.id.toLowerCase()}`}>
                            {entry.label}
                        </button>
                    ))}
                </div>
                <button type="button" className="am-refresh" disabled={!selectedAccountId} onClick={() => runVerify()} data-testid="am-verify">
                    VERIFY{isolatedPreview ? "（fixture・unavailable）" : ""}
                </button>
                <button type="button" className="am-refresh" disabled={!selectedAccountId} onClick={() => runRefresh()} data-testid="am-refresh">
                    REFRESH{isolatedPreview ? "（fixture transport）" : "（観測の再読込）"}
                </button>
                <button
                    type="button"
                    className="am-refresh"
                    disabled={!selectedAccountId}
                    onClick={() => runLifecycle(selectedAccount?.historical ? "ENABLE" : "RETIRE")}
                    data-testid="am-lifecycle"
                >
                    {selectedAccount?.historical ? "RESTORE（有効化）" : "ARCHIVE（履歴化）"}
                </button>
                <button type="button" className="am-refresh" disabled={!isolatedPreview} onClick={() => runDiscovery()} data-testid="am-discovery">
                    DISCOVER — provider capability unverified
                </button>
            </div>

            <div className="am-body">
                <div className="am-list-column">
                    <div className="am-list" data-testid="am-account-list">
                        {filtered.length === 0 ? (
                            <p className="am-empty" data-testid="am-list-empty">登録口座がありません。</p>
                        ) : filtered.map((account) => (
                            <AccountRow key={account.accountId} account={account} selected={selectedAccountId === account.accountId} onSelect={selectAccount} />
                        ))}
                    </div>
                </div>

                <div className="am-detail-column">
                    <AccountDetail account={selectedAccount} />
                    <div className="am-action-status" data-testid="am-action-status">
                        {verifyState && (
                            <div data-testid="am-verify-state">
                                Verify（検証）: {verifyState.status}{verifyState.detail ? ` — ${verifyState.detail}` : ""}
                            </div>
                        )}
                        {refreshState && (
                            <div data-testid="am-refresh-state">
                                Refresh（更新）: {refreshState.status}{refreshState.observation?.observedAt ? ` — observed ${refreshState.observation.observedAt}` : ""}
                            </div>
                        )}
                        {universeState && (
                            <div data-testid="am-universe-state">
                                Universe（公式ユニバース）: {universeState.completeness}{universeState.actionable ? " · actionable" : " · not actionable"}{universeState.symbols.length > 0 ? ` (${universeState.symbols.join(", ")})` : " (no confirmed symbols)"}
                            </div>
                        )}
                        {lifecycleState && (
                            <div data-testid="am-lifecycle-state">
                                Lifecycle（{lifecycleState.action}）: {lifecycleState.status}
                                {lifecycleState.detail ? ` — ${lifecycleState.detail}` : ""}
                            </div>
                        )}
                    </div>
                </div>

                <div className="am-registration-column">
                    <RegistrationForm
                        formMode={formMode}
                        onFormModeChange={(mode) => { setFormMode(mode); setResult(null); }}
                        draft={draft}
                        onDraftChange={setDraft}
                        operationsEnabled
                        isolatedPreview={isolatedPreview}
                        busy={busy}
                        result={result}
                        onClearResult={() => setResult(null)}
                        onSubmit={submitRegistration}
                    />
                </div>
            </div>

            <div className="am-discovery-note" data-testid="am-discovery-state">
                Discovery: {discoveryState} — provider capability unverified.
            </div>
        </div>
    );
}
