import { useEffect, useRef, useState } from "react";

import { useOptionalHyroTrialOperator } from "../state/hyro-trial/HyroTrialOperatorContext.jsx";
import { fetchHyroSavedSnapshot } from "../features/prop-accounts/hyroSavedSnapshotApi.js";
import { snapshotToAmsStatus } from "../features/prop-accounts/hyroSavedSnapshot.js";
import {
    ACCOUNT_MODE,
    resolveProviderContext,
} from "../features/market-selection/providerMarketSelection.js";

const EMPTY_PROP_STATE = Object.freeze({
    phase: "IDLE",
    status: null,
    snapshot: null,
    error: null,
});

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

    return {
        accountMode,
        ...context,
        isProp,
        phase: isProp ? propState.phase : "LIVE",
        loading: isProp && propState.phase === "LOADING",
        unavailable: isProp && (propState.phase === "UNAVAILABLE" || propState.status === null),
        error: isProp ? propState.error : null,
        snapshot: isProp ? propState.snapshot : null,
        status: isProp ? propState.status : normalStatus,
        dataSource: isProp ? "SAVED_SNAPSHOT" : "LIVE_RUNTIME",
    };
}
