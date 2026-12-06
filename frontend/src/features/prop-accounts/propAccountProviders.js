/* =================================================
   PROP account provider registry (provider-neutral).

   A single source of truth for which PROP providers can
   appear in the ACCOUNT VIEW = PROP presentation. Adding a
   future registered provider must NOT require another
   ACCOUNT STATUS redesign: register its capabilities here
   and provide a provider-neutral projection adapter.

   The registry is display-only. It never grants execution
   authority, never mutates accounts, and never issues
   external authenticated requests.
================================================= */

export const PROP_ACCOUNT_VIEW = "PROP";

export const PROP_PROVIDER_KINDS = Object.freeze({
    PRIMARY: "PRIMARY",
    TEST_ONLY: "TEST_ONLY",
});

/* Capability vocabulary shared by every provider so the
   provider-neutral ACCOUNT STATUS projection can decide what
   to render without knowing the provider. */
export const PROP_CAPABILITY = Object.freeze({
    FINANCIAL_STATUS: "financialStatus",
    CHALLENGE_STATUS: "challengeStatus",
    POSITION: "position",
    LAST_POSITION_EVENT: "lastPositionEvent",
    OPEN_ORDERS: "openOrders",
    CONDITIONAL_ORDERS: "conditionalOrders",
    RUNTIME_CONTEXT: "runtimeContext",
    PROP_RULE_AUTHORITY: "propRuleAuthority",
    ACCOUNT_TYPE_SELECTION: "accountTypeSelection",
    CHALLENGE_PROGRAM_SELECTION: "challengeProgramSelection",
    PROTECTION_STATUS: "protectionStatus",
});

/* Account-type vocabulary. FREE TRIAL and PAID CHALLENGE are distinct PROP
   account categories. Neither is a TradingAI NORMAL PAPER account. */
export const PROP_ACCOUNT_TYPES = Object.freeze({
    FREE_TRIAL: "FREE_TRIAL",
    PAID_CHALLENGE: "PAID_CHALLENGE",
});

export const PROP_ACCOUNT_TYPE_LABELS = Object.freeze({
    FREE_TRIAL: "FREE TRIAL",
    PAID_CHALLENGE: "PAID CHALLENGE",
});

const UNSUPPORTED_STATUSES = new Set(["UNAVAILABLE", "UNSUPPORTED"]);
const capability = (value) => Object.freeze({ status: value, supported: !UNSUPPORTED_STATUSES.has(value) });

/* =================================================
   Primary provider: HyroTrader.

   Reuses the existing read-only, authenticated observation
   read-model and saved-snapshot contracts. Values are
   HISTORICAL (never live executable capital).
================================================= */
export const PROP_ACCOUNT_PROVIDERS = Object.freeze({
    HYROTRADER: Object.freeze({
        id: "HYROTRADER",
        label: "HyroTrader",
        jpLabel: "HyroTrader",
        kind: PROP_PROVIDER_KINDS.PRIMARY,
        dataSource: "SAVED_SNAPSHOT",
        notLiveObservation: true,
        executionAuthority: "NONE",
        orderAuthority: false,
        observationReadModelPath: "/api/prop-accounts/hyro-trial/observation/read-model",
        savedSnapshotPath: "/api/prop-accounts/hyro-trial/saved-snapshot",
        accountTypes: Object.freeze([PROP_ACCOUNT_TYPES.FREE_TRIAL, PROP_ACCOUNT_TYPES.PAID_CHALLENGE]),
        /* WORK_DD Runtime protection read API. NOT deployed in the FF02 /
           production baseline; declared as a documented consumer dependency
           (TASK 5A / TASK 6). */
        protectionStatusReadPath: "/api/prop/paper-protection/status",
        capabilities: Object.freeze({
            [PROP_CAPABILITY.FINANCIAL_STATUS]: capability("HISTORICAL_ONLY"),
            [PROP_CAPABILITY.CHALLENGE_STATUS]: capability("HISTORICAL_ONLY"),
            [PROP_CAPABILITY.POSITION]: capability("HISTORICAL_ONLY"),
            [PROP_CAPABILITY.LAST_POSITION_EVENT]: capability("UNAVAILABLE"),
            [PROP_CAPABILITY.OPEN_ORDERS]: capability("HISTORICAL_ONLY"),
            [PROP_CAPABILITY.CONDITIONAL_ORDERS]: capability("PARTIAL"),
            [PROP_CAPABILITY.RUNTIME_CONTEXT]: capability("READ_ONLY"),
            [PROP_CAPABILITY.PROP_RULE_AUTHORITY]: capability("PROVIDER"),
            [PROP_CAPABILITY.ACCOUNT_TYPE_SELECTION]: capability("FREE_TRIAL_PAID_CHALLENGE"),
            [PROP_CAPABILITY.CHALLENGE_PROGRAM_SELECTION]: capability("WORK_DD_CATALOG"),
            [PROP_CAPABILITY.PROTECTION_STATUS]: capability("WORK_DD_RUNTIME_DEPENDENCY"),
        }),
    }),
});

/* =================================================
   Test-only secondary provider fixture.

   Demonstrates provider-neutral extensibility without any
   external dependency. It is clearly labeled as fixture data
   and never offered in production routing.
================================================= */
export const TEST_ONLY_PROP_ACCOUNT_PROVIDERS = Object.freeze({
    DEMO_PROP_FIXTURE: Object.freeze({
        id: "DEMO_PROP_FIXTURE",
        label: "Demo Prop",
        jpLabel: "デモPROP（検証用フィクスチャ）",
        kind: PROP_PROVIDER_KINDS.TEST_ONLY,
        dataSource: "IN_MEMORY_FIXTURE",
        notLiveObservation: true,
        executionAuthority: "NONE",
        orderAuthority: false,
        fixture: true,
        capabilities: Object.freeze({
            [PROP_CAPABILITY.FINANCIAL_STATUS]: capability("FIXTURE_ONLY"),
            [PROP_CAPABILITY.CHALLENGE_STATUS]: capability("FIXTURE_ONLY"),
            [PROP_CAPABILITY.POSITION]: capability("FIXTURE_ONLY"),
            [PROP_CAPABILITY.LAST_POSITION_EVENT]: capability("UNAVAILABLE"),
            [PROP_CAPABILITY.OPEN_ORDERS]: capability("FIXTURE_ONLY"),
            [PROP_CAPABILITY.CONDITIONAL_ORDERS]: capability("UNAVAILABLE"),
            [PROP_CAPABILITY.RUNTIME_CONTEXT]: capability("FIXTURE_ONLY"),
            [PROP_CAPABILITY.PROP_RULE_AUTHORITY]: capability("FIXTURE_ONLY"),
        }),
    }),
});

const ALL_PROVIDERS = Object.freeze({
    ...PROP_ACCOUNT_PROVIDERS,
    ...TEST_ONLY_PROP_ACCOUNT_PROVIDERS,
});

export function resolvePropAccountProvider(providerId) {
    if (typeof providerId !== "string") return null;
    return ALL_PROVIDERS[providerId] ?? null;
}

export function isTestOnlyProvider(providerId) {
    const provider = resolvePropAccountProvider(providerId);
    return Boolean(provider?.kind === PROP_PROVIDER_KINDS.TEST_ONLY);
}

export function providerSupports(providerId, capabilityName) {
    const provider = resolvePropAccountProvider(providerId);
    if (!provider || !provider.capabilities) return false;
    const entry = provider.capabilities[capabilityName];
    return Boolean(entry && entry.supported);
}

export function listPropAccountProviders({ includeTestOnly = false } = {}) {
    const entries = Object.values(PROP_ACCOUNT_PROVIDERS);
    if (includeTestOnly) {
        entries.push(...Object.values(TEST_ONLY_PROP_ACCOUNT_PROVIDERS));
    }
    return Object.freeze(entries);
}

export function listProviderAccountTypes(providerId) {
    const provider = resolvePropAccountProvider(providerId);
    if (!provider || !Array.isArray(provider.accountTypes)) return Object.freeze([]);
    return Object.freeze(provider.accountTypes.map((id) => Object.freeze({
        id,
        label: PROP_ACCOUNT_TYPE_LABELS[id] ?? id,
    })));
}
