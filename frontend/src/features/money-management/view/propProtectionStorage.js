import { buildPropContractView, updatePropContractSelection } from "./propContractSelection.js";
import { buildPropProtection, PROP_PROTECTION_POLICY, PROTECTION_FIELDS, PROTECTION_ROWS } from "./propProtectionModel.js";

export const PROP_PROTECTION_STORAGE_KEY = "tradingai.moneyManagement.propProtection.v1";

function validDraft(draft) {
    return Object.keys(PROTECTION_ROWS).every((id) => {
        const row = draft?.[id];
        return typeof row?.enabled === "boolean" && typeof row.warningEnabled === "boolean"
            && PROTECTION_FIELDS.every((key) => {
                const field = row[key];
                return ["AUTO", "CUSTOM"].includes(field?.mode) && typeof field.custom === "string";
            });
    });
}

export function readPropProtectionStore(storage) {
    const payload = storage.getItem(PROP_PROTECTION_STORAGE_KEY);
    if (payload === null) return { version: 1, activeScope: null, profiles: {} };
    const store = JSON.parse(payload);
    if (store?.version !== 1 || !store.profiles || typeof store.profiles !== "object" || Array.isArray(store.profiles)
        || (store.activeScope !== null && !Object.hasOwn(store.profiles, store.activeScope))
        || !Object.values(store.profiles).every((record) => record?.selection && validDraft(record.draft)
            && Number.isSafeInteger(record.revision) && record.revision > 0
            && typeof record.fingerprint === "string" && typeof record.policyVersion === "string"
            && typeof record.savedAt === "string")) {
        throw new Error("INVALID_PROTECTION_STORAGE");
    }
    return store;
}

export function savePropProtection(storage, selection, draft, revision) {
    if (!validDraft(draft)) throw new Error("INVALID_PROTECTION_CONFIGURATION");
    const normalized = updatePropContractSelection(selection, {});
    const protection = buildPropProtection(buildPropContractView(normalized), draft);
    if (!protection.valid) throw new Error("INVALID_PROTECTION_CONFIGURATION");
    const store = readPropProtectionStore(storage);
    const previous = store.profiles[protection.scope];
    if ((previous?.revision ?? 0) !== revision) throw new Error("PROTECTION_REVISION_CONFLICT");
    const record = {
        selection: normalized,
        draft,
        revision: revision + 1,
        policyVersion: PROP_PROTECTION_POLICY.version,
        fingerprint: protection.fingerprint,
        savedAt: new Date().toISOString(),
    };
    // Commit both the profile and active selection in a single localStorage write.
    storage.setItem(PROP_PROTECTION_STORAGE_KEY, JSON.stringify({
        version: 1,
        activeScope: protection.scope,
        profiles: { ...store.profiles, [protection.scope]: record },
    }));
    return record;
}

export function protectionRulesChanged(record, protection) {
    return Boolean(record && (record.fingerprint !== protection.fingerprint || record.policyVersion !== PROP_PROTECTION_POLICY.version));
}
