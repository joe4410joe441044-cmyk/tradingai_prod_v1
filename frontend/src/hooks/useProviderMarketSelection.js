import { useEffect, useRef, useState } from "react";

import { useOptionalHyroTrialOperator } from "../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { fetchHyroSavedSnapshot } from "../features/prop-accounts/hyroSavedSnapshotApi.js";
import { snapshotToAmsStatus } from "../features/prop-accounts/hyroSavedSnapshot.js";
import {
    ACCOUNT_MODE,
    resolveProviderContext,
} from "../features/market-selection/providerMarketSelection.js";
import {
    buildPropUnavailableStatus,
    findProviderRegistration,
    PROP_PROVIDER_ID,
} from "../features/market-selection/propSelectionContext.js";

// The NORMAL provider id is the registered KuCoin futures provider; the
// capability matrix is the authority for its display name.
const KUCOIN_PROVIDER_ID = "KUCOIN_FUTURES";

// Contract default for a PROP account whose registration cannot be resolved.
const PROP_DEFAULT_EXECUTION_VENUE = "HYRO_MCP";

const EMPTY_PROP_STATE = Object.freeze({
    phase: "IDLE",
    status: null,
    snapshot: null,
    error: null,
});

/**
 * Selection status for the displayed account.
 *
 * NORMAL reads the live runtime payload. PROP reads the same card contract from
 * two possible sources, in order:
 *
 *   1. the saved Hyro snapshot, when the operator has produced one;
 *   2. an explicit, capability-derived unavailable status that keeps every
 *      section present and explains the real blocker.
 *
 * The PROP branch never falls back to NORMAL runtime evidence: an account
 * switch must not leave the previous account's selection on screen.
 */
export function useProviderMarketSelection(normalStatus = null) {
    const operator = useOptionalHyroTrialOperator();
    const accountMode = operator?.enabled === true && operator?.accountMode === ACCOUNT_MODE.PROP
        ? ACCOUNT_MODE.PROP
        : ACCOUNT_MODE.NORMAL;
    const isProp = accountMode === ACCOUNT_MODE.PROP;
    const context = resolveProviderContext(accountMode);
    const [propState, setPropState] = useState(() => ({
        ...EMPTY_PROP_STATE, accountMode, phase: isProp ? "LOADING" : "IDLE",
    }));
    // Reset before rendering a different provider, so its previous response is never displayed.
    if (propState.accountMode !== accountMode) {
        setPropState({ ...EMPTY_PROP_STATE, accountMode, phase: isProp ? "LOADING" : "IDLE" });
    }
    const generation = useRef(0);

    const registry = normalStatus?.providerResolution?.registry
        || normalStatus?.providerSelection?.providerResolution?.registry
        || null;
    // R1-10: the displayed provider name follows the resolved account context,
    // for NORMAL and PROP alike.  The capability registration is authoritative
    // when it resolves; the static account-mode label is only the fallback for
    // an unregistered provider.
    //
    // PROP is not assumed to be HyroTrader: a PROP selection report that names
    // its own provider wins, and the registered capabilities supply the venue.
    // ``PROP_PROVIDER_ID`` is the account-mode default only.
    const propEvidenceProvider = propState.status?.providerSelection?.provider
        || propState.status?.providerResolution?.providerId
        || null;
    const providerId = isProp
        ? String(propEvidenceProvider || PROP_PROVIDER_ID).trim().toUpperCase()
        : (normalStatus?.providerResolution?.provider
            || normalStatus?.providerSelection?.provider
            || KUCOIN_PROVIDER_ID);
    const registration = findProviderRegistration(registry, providerId);
    // Precedence: the resolved capability registration, then the provider name
    // carried by the account's own selection evidence, then the account-mode
    // label.  A PROP account never inherits another provider's brand.
    const propEvidenceLabel = propState.status?.providerSelection?.providerDisplayName
        || propState.status?.providerUniverse?.providerDisplayName
        || null;
    const providerLabel = (typeof registration?.displayName === "string" && registration.displayName.trim())
        ? registration.displayName.trim()
        : (typeof propEvidenceLabel === "string" && propEvidenceLabel.trim()
            ? propEvidenceLabel.trim()
            : context.providerLabel);
    const accountContextLabel = `${context.mode} / ${providerLabel}`;
    // The execution venue comes from the account context evidence itself.  It is
    // never taken from registration order (a registration may declare several
    // venues, and the first is not this account's venue), and the provider is
    // never assumed to be a particular brand.
    const executionVenue = propState.status?.providerSelection?.accountContext?.executionVenue
        || propState.status?.providerContext?.executionVenue
        || PROP_DEFAULT_EXECUTION_VENUE;

    useEffect(() => {
        generation.current += 1;
        const currentGeneration = generation.current;
        if (!isProp) return undefined;
        const controller = typeof AbortController === "function"
            ? new AbortController()
            : null;
        Promise.resolve()
            .then(() => fetchHyroSavedSnapshot({ signal: controller?.signal }))
            .then((result) => {
                if (currentGeneration !== generation.current) return;
                if (result?.ok && result.snapshot) {
                    setPropState({
                        accountMode,
                        phase: "READY",
                        status: snapshotToAmsStatus(result.snapshot),
                        snapshot: result.snapshot,
                        error: null,
                    });
                    return;
                }
                setPropState({
                    accountMode,
                    phase: "UNAVAILABLE",
                    status: null,
                    snapshot: null,
                    error: result?.code || "HYRO_SNAPSHOT_UNAVAILABLE",
                });
            })
            .catch(() => {
                if (currentGeneration !== generation.current) return;
                setPropState({
                    accountMode,
                    phase: "UNAVAILABLE",
                    status: null,
                    snapshot: null,
                    error: "HYRO_SNAPSHOT_NETWORK_FAILED",
                });
            });
        return () => {
            generation.current += 1;
            controller?.abort();
        };
    }, [isProp, accountMode]);

    if (!isProp) {
        return {
            accountMode,
            ...context,
            providerLabel,
            accountContextLabel,
            isProp: false,
            phase: "LIVE",
            loading: false,
            unavailable: false,
            error: null,
            snapshot: null,
            status: normalStatus,
            dataSource: "LIVE_RUNTIME",
            registration,
            propPhase: "IDLE",
        };
    }

    const snapshotStatus = propState.phase === "READY" ? propState.status : null;
    const status = snapshotStatus || buildPropUnavailableStatus({
        registration,
        providerLabel,
        snapshotReason: propState.error,
        accountContext: {
            accountType: "PROP",
            providerId,
            identitySource: "UNAVAILABLE",
            identityVerified: false,
            executionMode: "EXTERNAL_SIMULATION",
            executionVenue,
        },
    });

    return {
        accountMode,
        ...context,
        providerLabel,
        accountContextLabel,
        isProp: true,
        phase: propState.phase,
        loading: propState.phase === "LOADING",
        // Kept for callers that gate on availability; the card itself renders a
        // structured unavailable state rather than an empty panel.
        unavailable: propState.phase === "UNAVAILABLE",
        error: propState.error,
        snapshot: propState.snapshot,
        status,
        dataSource: snapshotStatus ? "SAVED_SNAPSHOT" : "PROVIDER_CONTEXT",
        registration,
        propPhase: propState.phase,
    };
}
