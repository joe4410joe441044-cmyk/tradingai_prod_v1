import { useEffect, useState } from "react";
import { authenticatedControlRequest } from "../../auth/operatorAuth.js";
import { readHyroObservationReadModel } from "../../prop-accounts/hyroObservationReadApi.js";
import { projectHyroHistory, projectPropRuntime, unknownPropRuntime } from "../view/propIntegration.js";

export function usePropIntegrationReads(isProp, isTrial) {
    const [history, setHistory] = useState(null);
    const [runtime, setRuntime] = useState(unknownPropRuntime);
    useEffect(() => {
        if (!isProp) return undefined;
        const controller = new AbortController();
        async function readRuntime() {
            try {
                const response = await authenticatedControlRequest("/api/prop/paper-protection/status", {
                    method: "GET", cache: "no-store", signal: controller.signal,
                });
                const observed = response.ok ? projectPropRuntime(await response.json()) : unknownPropRuntime;
                if (!controller.signal.aborted) setRuntime(observed);
            } catch {
                if (!controller.signal.aborted) setRuntime(unknownPropRuntime);
            }
        }
        void readRuntime();
        return () => controller.abort();
    }, [isProp]);
    useEffect(() => {
        if (!isProp || !isTrial) return undefined;
        const controller = new AbortController();
        readHyroObservationReadModel({ signal: controller.signal }).then((result) => {
            if (!controller.signal.aborted) setHistory(result.ok ? projectHyroHistory(result.readModel) : null);
        });
        return () => controller.abort();
    }, [isProp, isTrial]);
    return { history: isTrial ? history : null, runtime };
}
