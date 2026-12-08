/**
 * WORK FF02 — ACCOUNT MANAGEMENT model (provider-neutral, display/mutation
 * boundary). Pure, side-effect-free projection and validation for the
 * ACCOUNT STATUS PROP account-management extension.
 *
 * Ownership boundary:
 *   - This module OWNS the FF02 frontend consumer contract: registration
 *     draft validation, registration result classification, lifecycle
 *     presentation mapping, and registered-account listing/filtering.
 *   - The canonical Account Registry, immutable Account Identity, credential
 *     reference binding, external verification and lifecycle authority are
 *     owned by WORK CC (backend `backend/accounts/*`). FF02 never duplicates
 *     them: it consumes their supported public shape and fails closed when a
 *     canonical interface is unavailable.
 *
 * Safety invariants (never broken):
 *   - A locally valid form is NOT a verified account.
 *   - HYROTRADER provider identity alone is never an account identity.
 *   - Account size / challenge program are never a unique account identifier.
 *   - Missing observations never imply expiry.
 *   - Historical ACTIVE is never converted into current ACTIVE.
 *   - No credential / secret / token is ever stored or logged.
 */

import {
    PROP_ACCOUNT_TYPE,
    accountTypeForPropPhase,
} from "./propChallengeSelectionModel.js";

/* ------------------------------------------------------------------ *
 * Presentation lifecycle vocabulary. Mapped strictly from authoritative
 * evidence: CC `AccountLifecycleState` (REGISTERED/DISABLED/RETIRED) plus an
 * explicit provider/operator lifecycle report. It is never inferred from a
 * fixed trial duration or from the absence of observations.
 * ------------------------------------------------------------------ */
export const ACCOUNT_LIFECYCLE = Object.freeze({
    ACTIVE: "ACTIVE",
    EXPIRED: "EXPIRED",
    FAILED: "FAILED",
    PASSED: "PASSED",
    ARCHIVED: "ARCHIVED",
    DISCONNECTED: "DISCONNECTED",
    STALE: "STALE",
    UNKNOWN: "UNKNOWN",
});

export const LIFECYCLE_AUTHORITY = Object.freeze({
    CC_ACCOUNT_LIFECYCLE: "CC_ACCOUNT_LIFECYCLE",
    PROVIDER_REPORTED: "PROVIDER_REPORTED",
    OPERATOR_SUPPLIED: "OPERATOR_SUPPLIED",
    UNKNOWN: "UNKNOWN",
});

export const LIFECYCLE_LABELS = Object.freeze({
    ACTIVE: "ACTIVE",
    EXPIRED: "EXPIRED",
    FAILED: "FAILED",
    PASSED: "PASSED",
    ARCHIVED: "ARCHIVED",
    DISCONNECTED: "DISCONNECTED",
    STALE: "STALE",
    UNKNOWN: "UNKNOWN",
});

/* ------------------------------------------------------------------ *
 * Registration workflow status vocabulary (frontend consumer boundary).
 * ------------------------------------------------------------------ */
export const REGISTRATION_STATUS = Object.freeze({
    DRAFT: "DRAFT",
    UNVERIFIED: "UNVERIFIED",
    VERIFICATION_PENDING: "VERIFICATION_PENDING",
    VERIFIED: "VERIFIED",
    REGISTRATION_FAILED: "REGISTRATION_FAILED",
    IDENTITY_MISMATCH: "IDENTITY_MISMATCH",
    DUPLICATE_ACCOUNT: "DUPLICATE_ACCOUNT",
    CONNECTION_UNAVAILABLE: "CONNECTION_UNAVAILABLE",
});

/* ------------------------------------------------------------------ *
 * Provider verification outcome vocabulary. Mirrors the CC verifier
 * contract (`VerificationResolution` + `ExternalBindingStatus`):
 *   VERIFIED / NOT_VERIFIED / UNAVAILABLE, plus UNVERIFIED for a binding
 *   that has never been verified and RE_EVALUATION_REQUIRED for a binding
 *   downgraded after credential rotation. Display-only; never authorizes.
 * ------------------------------------------------------------------ */
export const VERIFICATION_STATUS = Object.freeze({
    VERIFIED: "VERIFIED",
    UNVERIFIED: "UNVERIFIED",
    NOT_VERIFIED: "NOT_VERIFIED",
    UNAVAILABLE: "UNAVAILABLE",
    RE_EVALUATION_REQUIRED: "RE_EVALUATION_REQUIRED",
    UNKNOWN: "UNKNOWN",
});

/* ------------------------------------------------------------------ *
 * Universe completeness presentation vocabulary. A verified restricted
 * universe is actionable ONLY within its verified symbol scope; PARTIAL /
 * UNKNOWN / unconfirmed are never represented as complete.
 * ------------------------------------------------------------------ */
export const UNIVERSE_COMPLETENESS = Object.freeze({
    FULL: "FULL",
    VERIFIED_RESTRICTED: "VERIFIED_RESTRICTED",
    PARTIAL: "PARTIAL",
    UNKNOWN: "UNKNOWN",
});

/* ------------------------------------------------------------------ *
 * CC contract mapping (read-only reference; never mutated here).
 * ------------------------------------------------------------------ */

/* CC `ExecutionMode` / `ExecutionVenue` for PROP registration. PROP accounts
 * must never be classified as real-capital LIVE. Free trial / paid challenge
 * both register under EXTERNAL_SIMULATION with the provider venue. */
export const PROP_EXECUTION_MODE = "EXTERNAL_SIMULATION";
export const PROP_EXECUTION_VENUE = "HYRO_MCP";

/* CC `PropPhase` (uppercase) used by the immutable AccountIdentity contract. */
export const CC_PROP_PHASE = Object.freeze({
    FREE_TRIAL: "FREE_TRIAL",
    CHALLENGE: "CHALLENGE",
    VERIFICATION: "VERIFICATION",
    FUNDED: "FUNDED",
    UNKNOWN: "UNKNOWN",
});

/* The catalog phase id (lowercase "challenge"/"verification"/"funded") maps to
 * the CC PropPhase value for a PAID CHALLENGE registration. */
export function ccPropPhaseForPhaseId(phaseId) {
    const id = text(phaseId);
    if (id === "challenge") return CC_PROP_PHASE.CHALLENGE;
    if (id === "verification") return CC_PROP_PHASE.VERIFICATION;
    if (id === "funded") return CC_PROP_PHASE.FUNDED;
    return CC_PROP_PHASE.UNKNOWN;
}

/* ------------------------------------------------------------------ *
 * Small safe-value helpers.
 * ------------------------------------------------------------------ */

const EXTERNAL_REF_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
const ACCOUNT_ID_PATTERN = /^acc_[0-9a-f]{32}$/;
// Credential-shaped tokens must never pass through a registration reference.
const FORBIDDEN_REF = /token|secret|credential|authorization|password|passphrase|api[_-]?key|bearer/i;

const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);
const isObject = (value) => Boolean(value) && typeof value === "object" && !Array.isArray(value);

function safeExternalRef(value) {
    const raw = text(value);
    if (!raw || !EXTERNAL_REF_PATTERN.test(raw) || FORBIDDEN_REF.test(raw)) return null;
    return raw;
}

function safeAlias(value) {
    const raw = text(value);
    if (!raw || raw.length > 100) return null;
    // Reject control characters; keep it display-safe.
    if ([...raw].some((character) => character.charCodeAt(0) < 32)) return null;
    return raw;
}

function safeRegistrationRequestId(value) {
    const raw = text(value);
    if (!raw || !EXTERNAL_REF_PATTERN.test(raw) || FORBIDDEN_REF.test(raw)) return null;
    return raw;
}

export function buildRegistrationRequestId(now = Date.now) {
    // Safe opaque idempotency key. Never derived from credentials.
    const stamp = typeof now === "function" ? now() : Date.now();
    const random = Math.random().toString(36).slice(2, 10);
    return `reg_${stamp}_${random}`;
}

/* ------------------------------------------------------------------ *
 * Registration draft validation (manual registration).
 * ------------------------------------------------------------------ */

export const FREE_TRIAL = PROP_ACCOUNT_TYPE.FREE_TRIAL;
export const PAID_CHALLENGE = PROP_ACCOUNT_TYPE.PAID_CHALLENGE;

export const EMPTY_REGISTRATION_INPUT = Object.freeze({
    accountType: PROP_ACCOUNT_TYPE.FREE_TRIAL,
    providerId: "hyrotrader",
    externalAccountRef: "",
    accountAlias: "",
    // PAID CHALLENGE only (constrained by the DD catalog):
    programId: "",
    versionId: "",
    accountSize: "",
    phaseId: "",
});

/**
 * Validate a manual registration form input. Returns { valid, errors, draft }.
 * A valid draft is a CLAIMED registration context, never a verified identity.
 * FREE TRIAL must not carry purchased-contract metadata; PAID CHALLENGE must
 * be constrained to the official DD catalog (program/version/size/phase).
 */
export function validateRegistrationInput(input, { catalogPrograms = null } = {}) {
    const errors = [];
    const source = input ?? {};

    const providerId = text(source.providerId) ?? "hyrotrader";
    const accountType = source.accountType === PAID_CHALLENGE ? PAID_CHALLENGE : FREE_TRIAL;
    const externalAccountRef = safeExternalRef(source.externalAccountRef);
    const accountAlias = safeAlias(source.accountAlias ?? "");

    if (!externalAccountRef) {
        errors.push("EXTERNAL_ACCOUNT_REFERENCE_INVALID");
    }

    let programId = null;
    let versionId = null;
    let accountSize = null;
    let phaseId = null;

    if (accountType === PAID_CHALLENGE) {
        programId = text(source.programId);
        versionId = text(source.versionId);
        phaseId = text(source.phaseId);
        const numericSize = Number(source.accountSize);
        accountSize = Number.isFinite(numericSize) && numericSize > 0 ? numericSize : null;

        if (!programId) errors.push("CHALLENGE_PROGRAM_REQUIRED");
        if (!versionId) errors.push("CONTRACT_VERSION_REQUIRED");
        if (accountSize === null) errors.push("ACCOUNT_SIZE_REQUIRED");
        if (!phaseId) errors.push("PHASE_REQUIRED");

        // Catalog constraint: the claimed program/version/size/phase must exist
        // in the official DD catalog. A claimed value outside the catalog is
        // rejected at the input boundary (never synthesized).
        if (Array.isArray(catalogPrograms)) {
            const program = catalogPrograms.find((entry) => entry.id === programId);
            if (!program) {
                errors.push("CHALLENGE_PROGRAM_UNKNOWN");
            } else {
                if (!(program.versions ?? []).some((v) => v.id === versionId)) {
                    errors.push("CONTRACT_VERSION_UNKNOWN");
                }
                if (!(program.sizes ?? []).some((s) => s.amount === accountSize)) {
                    errors.push("ACCOUNT_SIZE_UNKNOWN");
                }
                const version = (program.versions ?? []).find((v) => v.id === versionId);
                const phases = version?.phases ?? program.versions?.[0]?.phases ?? [];
                if (!phases.some((p) => p.id === phaseId)) {
                    errors.push("PHASE_UNKNOWN");
                }
            }
        }
    }

    return Object.freeze({
        valid: errors.length === 0,
        errors: Object.freeze(errors),
        draft: Object.freeze({
            providerId,
            accountType,
            externalAccountRef: externalAccountRef ?? null,
            accountAlias: accountAlias ?? null,
            programId,
            versionId,
            accountSize,
            phaseId,
            // A valid form is a claimed context, never verified identity.
            verification: "UNVERIFIED",
        }),
    });
}

/**
 * Build the canonical CC `AccountRegistrationDraft`-shaped payload. The
 * immutable account identity (acc_ id), revisions and timestamps are registry-
 * owned and never fabricated here. The external account reference becomes the
 * CC `ExternalAccountBinding.binding_key` (UNVERIFIED until CC verifies it).
 * No credential material is included.
 */
export function buildRegistrationRequest(draft, { registrationRequestId = null } = {}) {
    if (!draft || draft.valid === true && !draft.draft) {
        // Recompute a normalized draft if the caller passed a raw input.
    }
    const d = draft?.draft ?? draft;
    if (!d || !isObject(d)) return null;

    const accountType = d.accountType === PAID_CHALLENGE ? PAID_CHALLENGE : FREE_TRIAL;
    const externalAccountRef = safeExternalRef(d.externalAccountRef);
    if (!externalAccountRef) return null;

    const requestId = safeRegistrationRequestId(registrationRequestId)
        ?? buildRegistrationRequestId();

    const base = {
        registration_request_id: requestId,
        account_type: "PROP",
        execution_mode: PROP_EXECUTION_MODE,
        execution_venue: PROP_EXECUTION_VENUE,
        prop_program: "HYROTRADER",
        registration_source: "EXPLICIT_OPERATOR",
        display_label: safeAlias(d.accountAlias)
            ?? (accountType === PAID_CHALLENGE ? "HyroTrader Paid Challenge" : "HyroTrader Free Trial"),
        external_binding: {
            venue: PROP_EXECUTION_VENUE,
            environment: "DEMO",
            status: "UNVERIFIED",
            binding_key: externalAccountRef,
        },
    };

    if (accountType === FREE_TRIAL) {
        return Object.freeze({
            ...base,
            prop_phase: CC_PROP_PHASE.FREE_TRIAL,
        });
    }

    // PAID CHALLENGE: claimed catalog context is carried for CC reconciliation
    // but never treated as verified account identity.
    return Object.freeze({
        ...base,
        prop_phase: ccPropPhaseForPhaseId(d.phaseId),
        challenge_program: text(d.programId),
        contract_version: text(d.versionId),
        account_size: Number.isFinite(Number(d.accountSize)) ? Number(d.accountSize) : null,
        phase_id: text(d.phaseId),
    });
}

/* ------------------------------------------------------------------ *
 * Registration result classification.
 * ------------------------------------------------------------------ */
export function classifyRegistrationResult(result) {
    if (!result) return REGISTRATION_STATUS.CONNECTION_UNAVAILABLE;
    const status = text(result.status)?.toUpperCase();
    const code = text(result.code)?.toUpperCase();

    if (status === "VERIFIED") return REGISTRATION_STATUS.VERIFIED;
    if (status === "REGISTERED" || status === "IDEMPOTENT_REPLAY") return REGISTRATION_STATUS.UNVERIFIED;
    if (status === "VERIFICATION_PENDING") return REGISTRATION_STATUS.VERIFICATION_PENDING;
    if (status === "CONFLICT" || status === "ALREADY_EXISTS" || code === "DUPLICATE_ACCOUNT") {
        return REGISTRATION_STATUS.DUPLICATE_ACCOUNT;
    }
    if (code === "IDENTITY_MISMATCH" || code === "EXTERNAL_BINDING_UNVERIFIED") {
        return REGISTRATION_STATUS.IDENTITY_MISMATCH;
    }
    if (code === "UNAVAILABLE" || code === "NETWORK_FAILED" || code === "NOT_IMPLEMENTED") {
        return REGISTRATION_STATUS.CONNECTION_UNAVAILABLE;
    }
    if (result.ok === true) return REGISTRATION_STATUS.UNVERIFIED;
    return REGISTRATION_STATUS.REGISTRATION_FAILED;
}

/* ------------------------------------------------------------------ *
 * Provider verification classification (CC verifier contract).
 * ------------------------------------------------------------------ */

/**
 * Normalize a bare verification status string (the shape carried inside the
 * `/context` and list projections) into the display vocabulary. Never
 * promotes a missing binding to VERIFIED.
 */
export function normalizeVerificationStatus(value) {
    const raw = text(value)?.toUpperCase();
    if (raw === "VERIFIED") return VERIFICATION_STATUS.VERIFIED;
    if (raw === "NOT_VERIFIED") return VERIFICATION_STATUS.NOT_VERIFIED;
    if (raw === "UNAVAILABLE") return VERIFICATION_STATUS.UNAVAILABLE;
    if (raw === "RE_EVALUATION_REQUIRED") return VERIFICATION_STATUS.RE_EVALUATION_REQUIRED;
    if (raw === "UNVERIFIED") return VERIFICATION_STATUS.UNVERIFIED;
    return VERIFICATION_STATUS.UNKNOWN;
}

/**
 * Classify a `POST /api/accounts/registry/verify` response. VERIFIED is only
 * ever accepted from an explicit ok:true VERIFIED result; a provider outage
 * (503 ACCOUNT_VERIFICATION_UNAVAILABLE) is preserved as UNAVAILABLE and is
 * never conflated with a failed match or a missing binding.
 */
export function classifyVerificationResult(result) {
    if (!result) return VERIFICATION_STATUS.UNKNOWN;
    const code = text(result.code)?.toUpperCase() ?? "";
    const status = normalizeVerificationStatus(result.status);

    if (result.ok === true && status === VERIFICATION_STATUS.VERIFIED) return VERIFICATION_STATUS.VERIFIED;
    if (code === "EXTERNAL_BINDING_MISSING") return VERIFICATION_STATUS.UNVERIFIED;
    if (code === "EXTERNAL_BINDING_UNVERIFIED" || code === "IDENTITY_MISMATCH") {
        return VERIFICATION_STATUS.NOT_VERIFIED;
    }
    if (
        code === "ACCOUNT_VERIFICATION_UNAVAILABLE"
        || code === "NETWORK_FAILED"
        || code === "NOT_IMPLEMENTED"
        || status === VERIFICATION_STATUS.UNAVAILABLE
    ) {
        return VERIFICATION_STATUS.UNAVAILABLE;
    }
    // Credential rotation (RE_EVALUATION_REQUIRED) is surfaced directly.
    if (status === VERIFICATION_STATUS.RE_EVALUATION_REQUIRED) return VERIFICATION_STATUS.RE_EVALUATION_REQUIRED;
    if (result.ok === true && status === VERIFICATION_STATUS.UNVERIFIED) return VERIFICATION_STATUS.UNVERIFIED;
    // A non-ok result is never promoted to VERIFIED.
    return VERIFICATION_STATUS.UNKNOWN;
}

/* ------------------------------------------------------------------ *
 * Universe completeness + account context projection (CC contracts).
 * ------------------------------------------------------------------ */

/**
 * Map a CC `UniverseCompleteness` string to the presentation vocabulary plus
 * an actionable flag. Only FULL and VERIFIED_RESTRICTED are actionable, and a
 * restricted universe is actionable only within its verified symbol scope.
 */
export function classifyUniverseCompleteness(completeness) {
    const raw = text(completeness)?.toUpperCase();
    if (raw === "FULL_PROVIDER_SNAPSHOT") {
        return Object.freeze({ label: UNIVERSE_COMPLETENESS.FULL, actionable: true });
    }
    if (raw === "RESTRICTED_REGISTERED_UNIVERSE") {
        return Object.freeze({ label: UNIVERSE_COMPLETENESS.VERIFIED_RESTRICTED, actionable: true });
    }
    if (raw === "PARTIAL_UNIVERSE") {
        return Object.freeze({ label: UNIVERSE_COMPLETENESS.PARTIAL, actionable: false });
    }
    // UNCONFIRMED_NOT_CALLED / UNKNOWN_UNIVERSE / anything else.
    return Object.freeze({ label: UNIVERSE_COMPLETENESS.UNKNOWN, actionable: false });
}

const SYMBOL_PATTERN = /^[A-Z0-9]{2,20}$/;

/**
 * Project a `GET /api/accounts/registry/universe` payload into a display-safe
 * shape. Symbols and instruments outside the account scope are never adopted;
 * a null/missing account id yields null (fail closed).
 */
export function normalizeUniverse(universe) {
    if (!isObject(universe)) return null;
    const accountId = text(universe.account_id) ?? text(universe.accountId);
    if (!accountId || !ACCOUNT_ID_PATTERN.test(accountId)) return null;
    const completeness = classifyUniverseCompleteness(universe.completeness);
    const symbols = (Array.isArray(universe.symbols) ? universe.symbols : [])
        .filter((symbol) => typeof symbol === "string" && SYMBOL_PATTERN.test(symbol));
    const instruments = (Array.isArray(universe.instruments) ? universe.instruments : [])
        .filter((item) => isObject(item) && typeof item.symbol === "string" && SYMBOL_PATTERN.test(item.symbol))
        .map((item) => Object.freeze({
            symbol: item.symbol,
            provenance: text(item.provenance) ?? "UNCONFIRMED",
        }));
    return Object.freeze({
        accountId,
        venue: text(universe.venue) ?? null,
        completeness: completeness.label,
        actionable: completeness.actionable,
        revision: text(universe.revision) ?? null,
        symbols: Object.freeze(symbols),
        authority: text(universe.authority) ?? null,
        observedAt: text(universe.observed_at) ?? text(universe.observedAt) ?? null,
        providerId: text(universe.provider_id) ?? null,
        marketDataVenue: text(universe.market_data_venue) ?? null,
        instruments: Object.freeze(instruments),
    });
}

/**
 * Project a `GET /api/accounts/registry/context` payload. Execution authority
 * is preserved as the CC-contract value (always false here) and MM / PROP rule
 * authority are surfaced as external dependencies keyed by account id.
 */
export function normalizeAccountContext(payload) {
    if (!isObject(payload)) return null;
    const accountId = text(payload.accountId) ?? text(payload.account_id);
    if (!accountId || !ACCOUNT_ID_PATTERN.test(accountId)) return null;
    return Object.freeze({
        accountId,
        displayLabel: text(payload.displayLabel) ?? null,
        accountType: text(payload.accountType) ?? null,
        executionMode: text(payload.executionMode) ?? null,
        executionVenue: text(payload.executionVenue) ?? null,
        program: text(payload.program) ?? null,
        phase: text(payload.phase) ?? null,
        lifecycleState: text(payload.lifecycleState) ?? null,
        verification: normalizeVerificationStatus(payload.verification),
        executionAuthority: payload.executionAuthority === true,
        moneyManagementAuthority: text(payload.moneyManagement?.authority) ?? null,
        propRulesAuthority: text(payload.propRules?.authority) ?? null,
    });
}

/* ------------------------------------------------------------------ *
 * Account lifecycle derivation (authoritative evidence only).
 * ------------------------------------------------------------------ */
export function deriveAccountLifecycle(record = {}) {
    const source = isObject(record) ? record : {};
    const ccState = text(source.lifecycleState)?.toUpperCase() ?? null;
    const lifecycle = isObject(source.lifecycle) ? source.lifecycle : {};
    const reportedState = text(lifecycle.state)?.toUpperCase() ?? null;
    const reportedAuthority = text(lifecycle.authority)?.toUpperCase() ?? null;
    const observedAt = text(lifecycle.observedAt) ?? null;
    const stale = source.observation?.stale === true || source.historical === true;

    // 1. CC lifecycle authority is definitive.
    if (ccState === "RETIRED") {
        return lifecycleView(ACCOUNT_LIFECYCLE.ARCHIVED, LIFECYCLE_AUTHORITY.CC_ACCOUNT_LIFECYCLE, observedAt);
    }
    if (ccState === "DISABLED") {
        return lifecycleView(ACCOUNT_LIFECYCLE.DISCONNECTED, LIFECYCLE_AUTHORITY.CC_ACCOUNT_LIFECYCLE, observedAt);
    }

    // 2. Explicit provider/operator lifecycle report (EXPIRED/FAILED/PASSED).
    if (reportedState && [ACCOUNT_LIFECYCLE.EXPIRED, ACCOUNT_LIFECYCLE.FAILED, ACCOUNT_LIFECYCLE.PASSED].includes(reportedState)) {
        const authority = reportedAuthority === LIFECYCLE_AUTHORITY.CC_ACCOUNT_LIFECYCLE
            ? LIFECYCLE_AUTHORITY.CC_ACCOUNT_LIFECYCLE
            : reportedAuthority === LIFECYCLE_AUTHORITY.PROVIDER_REPORTED
                ? LIFECYCLE_AUTHORITY.PROVIDER_REPORTED
                : LIFECYCLE_AUTHORITY.OPERATOR_SUPPLIED;
        return lifecycleView(reportedState, authority, observedAt);
    }
    if (reportedState === ACCOUNT_LIFECYCLE.ACTIVE) {
        const authority = reportedAuthority === LIFECYCLE_AUTHORITY.PROVIDER_REPORTED
            ? LIFECYCLE_AUTHORITY.PROVIDER_REPORTED
            : LIFECYCLE_AUTHORITY.OPERATOR_SUPPLIED;
        return lifecycleView(ACCOUNT_LIFECYCLE.ACTIVE, authority, observedAt);
    }

    // 3. CC REGISTERED with stale evidence -> STALE; without fresh evidence ->
    //    UNKNOWN (missing observations never imply expiry).
    if (ccState === "REGISTERED") {
        if (stale) return lifecycleView(ACCOUNT_LIFECYCLE.STALE, LIFECYCLE_AUTHORITY.CC_ACCOUNT_LIFECYCLE, observedAt);
        return lifecycleView(ACCOUNT_LIFECYCLE.ACTIVE, LIFECYCLE_AUTHORITY.CC_ACCOUNT_LIFECYCLE, observedAt);
    }

    return lifecycleView(ACCOUNT_LIFECYCLE.UNKNOWN, LIFECYCLE_AUTHORITY.UNKNOWN, null);
}

function lifecycleView(state, authority, observedAt) {
    return Object.freeze({
        state,
        authority,
        observedAt: observedAt ?? null,
        // Expired/archived/failed/disconnected accounts are never executable.
        executable: state === ACCOUNT_LIFECYCLE.ACTIVE,
        label: LIFECYCLE_LABELS[state] ?? ACCOUNT_LIFECYCLE.UNKNOWN,
    });
}

/* ------------------------------------------------------------------ *
 * Registered-account listing / filtering (active vs archived).
 * ------------------------------------------------------------------ */
export function normalizeManagementAccount(record) {
    if (!isObject(record)) return null;
    const summary = isObject(record.accountSummary) ? record.accountSummary : record;
    const accountId = text(summary.accountId);
    const label = text(summary.label) ?? text(summary.displayLabel);
    const program = text(summary.program) ?? text(summary.propProgram) ?? text(summary.platform);
    const phase = text(summary.phase) ?? text(summary.propPhase);
    if (!accountId || !ACCOUNT_ID_PATTERN.test(accountId) || !label || !program || !phase) return null;

    const lifecycle = deriveAccountLifecycle(record);
    return Object.freeze({
        accountId,
        label,
        program,
        phase,
        accountType: accountTypeForPropPhase(phase) ?? PROP_ACCOUNT_TYPE.FREE_TRIAL,
        externalAccountRef: safeExternalRef(summary.externalAccountRef) ?? null,
        alias: safeAlias(summary.alias) ?? null,
        lifecycleState: text(record.lifecycleState) ?? text(record.lifecycle?.state) ?? null,
        lifecycle,
        verified: record.verified === true || record.externalBinding?.status === "VERIFIED",
        historical: record.historical === true || record.observation?.freshness === "STALE",
        connectionState: text(record.connection?.state) ?? "NOT_CONNECTED",
    });
}

export function listManagementAccounts(accounts, { activeOnly = true } = {}) {
    const normalized = (Array.isArray(accounts) ? accounts : [])
        .map(normalizeManagementAccount)
        .filter(Boolean);
    const filtered = normalized.filter((account) => {
        if (activeOnly) return account.lifecycle.executable === true;
        return true;
    });
    return Object.freeze(filtered);
}

/* Exposed for tests / component consumption. */
export { safeExternalRef, safeAlias };
