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

export function protectionDraftScope(selection) {
    return JSON.stringify([selection.providerId, selection.programId, selection.versionId, selection.accountSize, selection.phaseId]);
}

function validRecord(record) {
    return record?.selection && validDraft(record.draft) && Number.isSafeInteger(record.revision)
        && record.revision > 0 && typeof record.fingerprint === "string"
        && typeof record.policyVersion === "string" && typeof record.savedAt === "string";
}

function validRecords(records, activeKey) {
    return records && typeof records === "object" && !Array.isArray(records)
        && (activeKey === null || Object.hasOwn(records, activeKey)) && Object.values(records).every(validRecord);
}

export function readPropProtectionStore(storage) {
    const payload = storage.getItem(PROP_PROTECTION_STORAGE_KEY);
    if (payload === null) return { version: 1, activeScope: null, profiles: {}, activeDraftScope: null, drafts: {} };
    const store = JSON.parse(payload);
    // Task 3 records lack draft slots and have no status. Preserve their settings and revision.
    const drafts = store?.drafts ?? {};
    const activeDraftScope = store?.activeDraftScope ?? null;
    if (store?.version !== 1 || !validRecords(store.profiles, store.activeScope)
        || !validRecords(drafts, activeDraftScope)
        || Object.values(drafts).some((record) => record.status !== "DRAFT")) {
        throw new Error("INVALID_PROTECTION_STORAGE");
    }
    return { ...store, drafts, activeDraftScope };
}

export function savePropProtection(storage, selection, draft, revision, draftRevision = 0) {
    return saveRecord(storage, selection, draft, revision, draftRevision, "VALIDATED");
}

export function savePropProtectionDraft(storage, selection, draft, draftRevision) {
    return saveRecord(storage, selection, draft, 0, draftRevision, "DRAFT");
}

function saveRecord(storage, selection, draft, revision, draftRevision, status) {
    if (!validDraft(draft)) throw new Error("INVALID_PROTECTION_CONFIGURATION");
    const normalized = updatePropContractSelection(selection, {});
    const protection = buildPropProtection(buildPropContractView(normalized), draft);
    const asDraft = status === "DRAFT";
    if (asDraft ? !protection.draftOnly : !protection.valid) throw new Error("INVALID_PROTECTION_CONFIGURATION");

    const store = readPropProtectionStore(storage);
    const draftScope = protectionDraftScope(normalized);
    if ((store.drafts[draftScope]?.revision ?? 0) !== draftRevision
        || (!asDraft && (store.profiles[protection.scope]?.revision ?? 0) !== revision)) {
        throw new Error("PROTECTION_REVISION_CONFLICT");
    }
    const record = {
        selection: normalized,
        draft,
        revision: (asDraft ? draftRevision : revision) + 1,
        policyVersion: PROP_PROTECTION_POLICY.version,
        fingerprint: protection.fingerprint,
        savedAt: new Date().toISOString(),
        status,
    };
    if (asDraft) {
        store.drafts[draftScope] = record;
        store.activeDraftScope = draftScope;
    } else {
        store.profiles[protection.scope] = record;
        store.activeScope = protection.scope;
        delete store.drafts[draftScope];
        store.activeDraftScope = null;
    }
    storage.setItem(PROP_PROTECTION_STORAGE_KEY, JSON.stringify(store));
    return record;
}

export function protectionRulesChanged(record, protection) {
    return Boolean(record && (record.fingerprint !== protection.fingerprint || record.policyVersion !== PROP_PROTECTION_POLICY.version));
}
