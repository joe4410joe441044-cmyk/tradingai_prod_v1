/**
 * PROP CHALLENGE SELECTION — display-only account selection model.
 *
 * This module extends the FF02 ACCOUNT STATUS PROP view from a single-entry
 * Free Trial button into a structured selection hierarchy:
 *
 *   PROVIDER -> ACCOUNT_TYPE -> CHALLENGE_PROGRAM -> CONTRACT_VERSION
 *   -> ACCOUNT_SIZE -> PHASE -> REGISTERED_ACCOUNT
 *
 * It is a pure, side-effect-free projection. Selecting a challenge MUST NOT:
 *   - change the runtime execution account,
 *   - change the actual challenge phase,
 *   - activate a provider connection,
 *   - start a trading cycle,
 *   - grant execution authority,
 *   - modify account configuration.
 *
 * Four authority classes are kept strictly separate:
 *   A. OFFICIAL_CONTRACT_RULE   (WORK_DD public catalog)
 *   B. USER_CONFIGURED_PROTECTION (browser-local, outside this module)
 *   C. RUNTIME_EFFECTIVE_PROTECTION (WORK_DD runtime read API, outside)
 *   D. ACCOUNT_RUNTIME_STATE      (observation / saved snapshot)
 *
 * The immutable account identity contract reused here is the WORK_DD/WORK_CC
 * `AccountIdentity` shape (account_id `acc_<uuid4 hex>`, account_type,
 * prop_program, prop_phase). It is mirrored on the frontend by the existing
 * `propAccountsViewModel.normalizeAccount` accountSummary shape.
 */

import {
    PROP_CONTRACT_PROVIDERS,
} from "./hyroContractCatalog.js";
import {
    buildPropContractView,
} from "./propContractSelection.js";

/* ------------------------------------------------------------------ *
 * Account type classification
 * ------------------------------------------------------------------ */

export const PROP_ACCOUNT_TYPE = Object.freeze({
    FREE_TRIAL: "FREE_TRIAL",
    PAID_CHALLENGE: "PAID_CHALLENGE",
});

export const PROP_ACCOUNT_TYPE_LABELS = Object.freeze({
    FREE_TRIAL: "FREE TRIAL",
    PAID_CHALLENGE: "PAID CHALLENGE",
});

/**
 * Map the immutable account identity `prop_phase` (WORK_DD `PropPhase`) into
 * the FF02 ACCOUNT STATUS account-type bucket. `FREE_TRIAL` is its own phase;
 * the evaluation/funded phases belong to a PAID CHALLENGE.
 */
export function accountTypeForPropPhase(propPhase) {
    if (propPhase === "FREE_TRIAL") return PROP_ACCOUNT_TYPE.FREE_TRIAL;
    if (propPhase === "CHALLENGE" || propPhase === "VERIFICATION" || propPhase === "FUNDED") {
        return PROP_ACCOUNT_TYPE.PAID_CHALLENGE;
    }
    return null;
}

/**
 * The single FREE TRIAL "program" is not a purchased catalog program. It is
 * the provider's free trial, which the observation read model scopes as
 * `CURRENT_TRIAL_ONLY`. It has no contract-version / size / phase catalog
 * hierarchy of its own.
 */
export const FREE_TRIAL_PROGRAM_ID = "free-trial";

const FREE_TRIAL_PROGRAM = Object.freeze({
    id: FREE_TRIAL_PROGRAM_ID,
    label: "HyroTrader Free Trial",
    status: "CURRENT",
    accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL,
    note: "公式無料トライアル。個別の購入契約・バージョン・口座サイズはありません。",
});

export const listAccountTypes = () => Object.freeze([
    Object.freeze({ id: PROP_ACCOUNT_TYPE.FREE_TRIAL, label: PROP_ACCOUNT_TYPE_LABELS.FREE_TRIAL }),
    Object.freeze({ id: PROP_ACCOUNT_TYPE.PAID_CHALLENGE, label: PROP_ACCOUNT_TYPE_LABELS.PAID_CHALLENGE }),
]);

/**
 * Programs available for an account type. FREE TRIAL exposes exactly one
 * pseudo-program; PAID CHALLENGE exposes the WORK_DD catalog programs.
 */
export function listProgramsForAccountType(accountType, providers = PROP_CONTRACT_PROVIDERS) {
    if (accountType === PROP_ACCOUNT_TYPE.FREE_TRIAL) {
        return Object.freeze([FREE_TRIAL_PROGRAM]);
    }
    if (accountType === PROP_ACCOUNT_TYPE.PAID_CHALLENGE) {
        const provider = providers[0];
        return Object.freeze(provider.programs.map((program) => Object.freeze({
            id: program.id,
            label: program.label,
            status: program.status,
            accountType: PROP_ACCOUNT_TYPE.PAID_CHALLENGE,
            versions: Object.freeze(program.versions.map((version) => Object.freeze({
                id: version.id,
                label: version.label,
            }))),
            sizes: Object.freeze(program.sizes.map((size) => Object.freeze({
                amount: size.amount,
                denomination: size.denomination,
            }))),
        })));
    }
    return Object.freeze([]);
}

/* ------------------------------------------------------------------ *
 * Registered account normalization
 * ------------------------------------------------------------------ */

const ACCOUNT_ID_PATTERN = /^acc_[0-9a-f]{32}$/;
const CURRENCY_PATTERN = /^[A-Z0-9]{3,12}$/;
const PHASES = new Set(["FREE_TRIAL", "CHALLENGE", "VERIFICATION", "FUNDED", "UNKNOWN"]);
const CONNECTION_STATES = new Set([
    "NOT_CONFIGURED",
    "EXTERNAL_REQUIREMENT_PENDING",
    "CREDENTIAL_REFERENCE_MISSING",
    "NOT_CONNECTED",
    "CONNECTED_READ_ONLY",
    "AUTH_FAILED",
    "SCOPE_MISMATCH",
]);

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);

/**
 * Normalize a registered-account entry into a safe, secret-free record.
 * Returns null when the entry is not a usable account. Never synthesizes an
 * account from a catalog program: a catalog entry is not a purchased account.
 */
export function normalizeRegisteredAccount(value) {
    if (!value || typeof value !== "object") return null;
    const summary = value.accountSummary ?? value;
    const accountId = text(summary.accountId);
    const label = text(summary.label) ?? text(summary.displayLabel);
    const accountType = text(summary.accountType);
    const program = text(summary.program) ?? text(summary.propProgram) ?? text(summary.platform);
    const planId = text(summary.planId) ?? text(summary.plan) ?? null;
    const phase = text(summary.phase) ?? text(summary.propPhase);
    const currency = text(summary.currency);
    const platform = text(summary.platform);
    if (!accountId || !ACCOUNT_ID_PATTERN.test(accountId) || !label || accountType !== "PROP" || !platform) {
        return null;
    }
    if (!phase || !PHASES.has(phase)) return null;
    if (currency && !CURRENCY_PATTERN.test(currency)) return null;

    const connectionState = text(value.connection?.state) ?? "NOT_CONNECTED";
    const verified = value.verified === true
        || value.externalBinding?.status === "VERIFIED"
        || value.connection?.state === "CONNECTED_READ_ONLY";
    const historical = value.historical === true || value.observation?.freshness === "STALE";

    return Object.freeze({
        accountId,
        label,
        accountType,
        program,
        planId,
        phase,
        currency: currency ?? null,
        platform,
        environment: text(summary.environment) ?? null,
        contractVersion: text(summary.contractVersion) ?? text(summary.contractVersionId) ?? null,
        accountSize: summary.accountSize ?? summary.accountSizeAmount ?? null,
        connectionState: CONNECTION_STATES.has(connectionState) ? connectionState : "NOT_CONNECTED",
        verified,
        historical,
        verifiedExternalBinding: value.externalBinding?.status === "VERIFIED",
    });
}

/* ------------------------------------------------------------------ *
 * Challenge selection builder
 * ------------------------------------------------------------------ */

export const DEFAULT_PROVIDER_ID = "hyrotrader";
export const DEFAULT_CHALLENGE_SELECTION = Object.freeze({
    providerId: DEFAULT_PROVIDER_ID,
    accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL,
    programId: FREE_TRIAL_PROGRAM_ID,
    versionId: "",
    accountSize: "",
    phaseId: "",
    accountId: null,
});

/**
 * Normalize a loose selection object into a canonical selection. Missing
 * downstream fields are filled from the catalog (fail-closed: never invents
 * an account, never substitutes a different account).
 */
export function normalizeChallengeSelection(selection, providers = PROP_CONTRACT_PROVIDERS) {
    const source = selection ?? {};
    const accountType = source.accountType === PROP_ACCOUNT_TYPE.PAID_CHALLENGE
        ? PROP_ACCOUNT_TYPE.PAID_CHALLENGE
        : PROP_ACCOUNT_TYPE.FREE_TRIAL;

    if (accountType === PROP_ACCOUNT_TYPE.FREE_TRIAL) {
        return Object.freeze({
            providerId: source.providerId ?? DEFAULT_PROVIDER_ID,
            accountType,
            programId: FREE_TRIAL_PROGRAM_ID,
            versionId: "",
            accountSize: "",
            phaseId: "",
            accountId: text(source.accountId) ?? null,
        });
    }

    const provider = providers[0] ?? null;
    const catalogProgram = provider?.programs.find(({ id }) => id === source.programId)
        ?? provider?.programs[0]
        ?? null;
    const version = catalogProgram?.versions.find(({ id }) => id === source.versionId)
        ?? catalogProgram?.versions[0]
        ?? null;
    const size = catalogProgram?.sizes.find(({ amount }) => amount === source.accountSize)
        ?? catalogProgram?.sizes[0]
        ?? null;
    const phases = version?.phases ?? catalogProgram?.versions[0]?.phases ?? [];
    const phase = phases.find(({ id }) => id === source.phaseId) ?? phases[0] ?? null;

    return Object.freeze({
        providerId: source.providerId ?? DEFAULT_PROVIDER_ID,
        accountType,
        programId: catalogProgram?.id ?? "",
        versionId: version?.id ?? "",
        accountSize: size?.amount ?? "",
        phaseId: phase?.id ?? "",
        accountId: text(source.accountId) ?? null,
    });
}

/**
 * Build the full challenge-selection view: catalog context (authority A),
 * the available registered accounts, and the selected/verified identity
 * binding. All authority classes remain separate; the runtime execution
 * account is never derived here.
 */
export function buildChallengeSelectionView(
    selection,
    { accounts = [], verifiedIdentity = null } = {},
    providers = PROP_CONTRACT_PROVIDERS,
) {
    const normalized = normalizeChallengeSelection(selection, providers);
    const accountType = normalized.accountType;
    const programs = listProgramsForAccountType(accountType, providers);
    const selectedProgram = programs.find(({ id }) => id === normalized.programId) ?? programs[0];

    const contractView = accountType === PROP_ACCOUNT_TYPE.PAID_CHALLENGE
        ? buildPropContractView(normalized, providers)
        : null;

    const selectedVersion = contractView?.version ?? null;
    const selectedSize = contractView?.size ?? null;
    const selectedPhase = contractView?.phase ?? null;

    // Registered accounts are scoped to the selected account type: FREE TRIAL
    // and PAID CHALLENGE never cross-list each other's accounts. An account
    // whose phase cannot be classified is excluded (fail-closed).
    const registeredAccounts = (Array.isArray(accounts) ? accounts : [])
        .map(normalizeRegisteredAccount)
        .filter((account) => account && accountTypeForPropPhase(account.phase) === accountType);

    // An account can only be selected if it is actually present in the list.
    // Do not fall back to another account when the selected id is unknown.
    const selectedAccount = normalized.accountId
        ? (registeredAccounts.find(({ accountId }) => accountId === normalized.accountId) ?? null)
        : null;

    const accountAssociation = resolveAccountAssociation({
        accountType,
        selectedAccount,
        registeredAccounts,
        verifiedIdentity,
    });

    const identityBinding = buildIdentityBinding({ normalized, selectedAccount, verifiedIdentity });

    return Object.freeze({
        provider: providers[0],
        accountType,
        accountTypeLabel: PROP_ACCOUNT_TYPE_LABELS[accountType],
        programs: Object.freeze(programs),
        selectedProgram: selectedProgram ?? null,
        selectedVersion,
        selectedSize,
        selectedPhase,
        phases: contractView?.phases ?? null,
        contractRules: contractView?.rules ?? null,
        contractStatus: contractView?.contractStatus ?? "UNVERIFIED",
        registeredAccounts: Object.freeze(registeredAccounts),
        selectedAccount,
        accountAssociation,
        identityBinding,
        // Authority classes are labelled, never merged.
        authorities: Object.freeze({
            officialContractRule: contractView
                ? "WORK_DD_PUBLIC_CATALOG"
                : (accountType === PROP_ACCOUNT_TYPE.FREE_TRIAL ? "PROVIDER_FREE_TRIAL" : "UNAVAILABLE"),
            userConfiguredProtection: "OUTSIDE_ACCOUNT_STATUS",
            runtimeEffectiveProtection: "OUTSIDE_ACCOUNT_STATUS",
            accountRuntimeState: verifiedIdentity?.identityVerified === true
                ? "OBSERVATION_READ_MODEL"
                : "UNAVAILABLE",
        }),
    });
}

function resolveAccountAssociation({ selectedAccount, registeredAccounts }) {
    const hasAccounts = registeredAccounts.length > 0;
    if (!hasAccounts) {
        return Object.freeze({
            status: "UNAVAILABLE",
            label: "口座関連付けが利用できません（正式な登録口座リストがありません）",
            code: "ACCOUNT_ASSOCIATION_UNAVAILABLE",
        });
    }
    if (selectedAccount) {
        const status = selectedAccount.verified
            ? "VERIFIED"
            : (selectedAccount.historical ? "HISTORICAL" : "UNVERIFIED");
        return Object.freeze({
            status,
            label: selectedAccount.verified
                ? "検証済み接続口座"
                : (selectedAccount.historical ? "過去口座（観測のみ）" : "未検証の口座関連付け"),
            code: status === "VERIFIED"
                ? "ACCOUNT_VERIFIED"
                : (status === "HISTORICAL" ? "ACCOUNT_HISTORICAL" : "ACCOUNT_UNVERIFIED"),
        });
    }
    return Object.freeze({
        status: "NOT_SELECTED",
        label: "口座を選択してください",
        code: "ACCOUNT_NOT_SELECTED",
    });
}

function buildIdentityBinding({ normalized, selectedAccount, verifiedIdentity }) {
    const verifiedAccountId = text(verifiedIdentity?.accountId) ?? null;
    const verifiedPhase = text(verifiedIdentity?.propPhase) ?? null;
    const identityVerified = verifiedIdentity?.identityVerified === true;
    const accountScope = text(verifiedIdentity?.accountScope) ?? null;
    // Fail-closed: only an account that actually resolves from the registered
    // list may participate in identity binding. An unknown raw id is NOT a
    // selected account and must not fall back to anything.
    const selectedAccountId = selectedAccount?.accountId ?? null;
    const accountType = normalized.accountType;

    // Account-level match requires an immutable acc_ id on both sides.
    const accountIdMatches = selectedAccountId && verifiedAccountId
        ? selectedAccountId === verifiedAccountId
        : null;

    // Observation acceptance is fail-closed:
    //   1. identity not verified -> reject.
    //   2. verified acc_ id present -> accept only on exact account match.
    //   3. no acc_ id but identityVerified and single-trial FREE TRIAL scope
    //      -> accept, but ONLY when no explicit NEW (non-historical) trial
    //      account is selected. The historical CURRENT_TRIAL_ONLY observation
    //      belongs to the trial that was current at observation time; a NEW,
    //      active trial (created after the observation) must never inherit the
    //      expired trial's historical equity / PNL / rules / progress.
    //   4. otherwise (e.g. paid challenge with no account binding) -> reject.
    let observationAccepted = false;
    if (identityVerified) {
        if (accountIdMatches === true) {
            observationAccepted = true;
        } else if (
            verifiedAccountId === null
            && accountType === PROP_ACCOUNT_TYPE.FREE_TRIAL
            && accountScope === "CURRENT_TRIAL_ONLY"
            && (!selectedAccount || selectedAccount.historical === true)
        ) {
            // The verified current-trial observation IS the historical free
            // trial. A NEW active trial is a distinct identity and must be
            // rejected (its own observation is not yet available).
            observationAccepted = true;
        }
    }

    return Object.freeze({
        selectedAccountId: selectedAccountId ?? null,
        verifiedAccountId,
        verifiedPhase,
        selectedPhase: selectedAccount?.phase ?? null,
        identityMatches: accountIdMatches,
        identityVerified,
        accountScope,
        verificationStatus: verifiedAccountId
            ? "VERIFIED_ACCOUNT_ID_PRESENT"
            : (identityVerified ? "VERIFIED_OBSERVATION_IDENTITY" : "NO_VERIFIED_IDENTITY"),
        observationAccepted,
    });
}
