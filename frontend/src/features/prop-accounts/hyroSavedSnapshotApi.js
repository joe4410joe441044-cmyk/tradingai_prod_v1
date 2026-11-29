import { authenticatedControlRequest } from "../auth/operatorAuth.js";
import { buildHyroSavedSnapshotModel } from "./hyroSavedSnapshot.js";

export const HYRO_SAVED_SNAPSHOT_PATH = "/api/prop-accounts/hyro-trial/saved-snapshot";

export async function fetchHyroSavedSnapshot({ signal } = {}) {
    try {
        const response = await authenticatedControlRequest(HYRO_SAVED_SNAPSHOT_PATH, {
            method: "GET",
            headers: { Accept: "application/json" },
            signal,
        });
        let body = null;
        try {
            body = await response.json();
        } catch {
            body = null;
        }
        if (response.ok && body?.ok === true) {
            const model = buildHyroSavedSnapshotModel(body.snapshot);
            if (model.availability === "AVAILABLE") return { ok: true, snapshot: model };
            return { ok: false, status: response.status, code: model.reason || "SNAPSHOT_INVALID" };
        }
        return {
            ok: false,
            status: response.status,
            code: typeof body?.error?.code === "string" ? body.error.code : "HYRO_SNAPSHOT_UNAVAILABLE",
        };
    } catch {
        return { ok: false, status: 0, code: "HYRO_SNAPSHOT_NETWORK_FAILED" };
    }
}
