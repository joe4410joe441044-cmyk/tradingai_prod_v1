import { useState } from "react";
import { buildPropContractView, INITIAL_PROP_CONTRACT_SELECTION, updatePropContractSelection } from "../view/propContractSelection.js";
import { buildPropProtection, createProtectionDraft, protectionScope } from "../view/propProtectionModel.js";
import { PROP_PROTECTION_STORAGE_KEY, protectionDraftScope, protectionRulesChanged, readPropProtectionStore, savePropProtection, savePropProtectionDraft } from "../view/propProtectionStorage.js";

function openEditor(selection = null, preferDraft = true) {
    try {
        const store = readPropProtectionStore(window.localStorage);
        const active = store.drafts[store.activeDraftScope] ?? store.profiles[store.activeScope];
        const next = updatePropContractSelection(selection ?? active?.selection ?? INITIAL_PROP_CONTRACT_SELECTION, {});
        const saved = store.profiles[protectionScope(buildPropContractView(next))] ?? null;
        const savedDraft = store.drafts[protectionDraftScope(next)] ?? null;
        const baseline = preferDraft ? savedDraft ?? saved : saved ?? savedDraft;
        return { selection: baseline?.selection ?? next, saved, savedDraft, baseline, draft: baseline?.draft ?? createProtectionDraft(), message: null };
    } catch {
        return {
            selection: updatePropContractSelection(selection ?? INITIAL_PROP_CONTRACT_SELECTION, {}),
            saved: null,
            savedDraft: null,
            baseline: null,
            draft: createProtectionDraft(),
            message: "ブラウザ内の保護設定を読み込めませんでした。",
        };
    }
}

export function usePropProtection() {
    const [editor, setEditor] = useState(() => openEditor());
    const [pending, setPending] = useState(null);
    const [saving, setSaving] = useState(false);
    const contract = buildPropContractView(editor.selection);
    const protection = buildPropProtection(contract, editor.draft);
    const dirty = JSON.stringify(editor.draft) !== JSON.stringify(editor.baseline?.draft ?? createProtectionDraft());
    const selectionChanged = Boolean(editor.baseline && editor.selection.purchaseDate !== editor.baseline.selection.purchaseDate);
    const rulesChanged = protectionRulesChanged(editor.saved, protection);

    function select(changes) {
        if (saving || pending) return;
        const next = updatePropContractSelection(editor.selection, changes);
        const scopeChanged = protectionDraftScope(next) !== protectionDraftScope(editor.selection);
        // Purchase date changes applicability in-place. Program/version/size/phase changes load a new editor.
        if (!scopeChanged) {
            setEditor({ ...editor, selection: next });
        } else if (dirty || selectionChanged) {
            setPending(next);
        } else {
            setEditor(openEditor(next));
        }
    }

    function edit(id, changes) {
        if (saving || pending) return;
        setEditor((current) => ({
            ...current, message: null, draft: { ...current.draft, [id]: { ...current.draft[id], ...changes } },
        }));
    }

    function reset() {
        if (saving || pending) return;
        setEditor(openEditor(editor.saved?.selection ?? editor.selection, false));
    }

    function discard() {
        if (saving || pending) return;
        setEditor((current) => ({
            ...current,
            selection: current.baseline?.selection ?? current.selection,
            draft: current.baseline?.draft ?? createProtectionDraft(),
            message: null,
        }));
    }

    async function save(nextSelection = null) {
        if (saving || (!protection.valid && !protection.draftOnly)) return;
        setSaving(true);
        try {
            const commit = () => {
                const draftRevision = editor.savedDraft?.revision ?? 0;
                return protection.draftOnly
                    ? savePropProtectionDraft(window.localStorage, editor.selection, editor.draft, draftRevision)
                    : savePropProtection(window.localStorage, editor.selection, editor.draft, editor.saved?.revision ?? 0, draftRevision);
            };
            if (globalThis.navigator?.locks) await navigator.locks.request(PROP_PROTECTION_STORAGE_KEY, commit);
            else commit();
            setEditor(openEditor(nextSelection ?? editor.selection));
            setPending(null);
        } catch (error) {
            const message = error.message === "PROTECTION_REVISION_CONFLICT"
                ? "別のタブで保存値が更新されました。RESET TO SAVEDで再読込できます。"
                : "ブラウザ内に保存できませんでした。";
            setEditor((current) => ({ ...current, message }));
        } finally {
            setSaving(false);
        }
    }

    function discardAndSelect() {
        if (saving || !pending) return;
        setEditor(openEditor(pending));
        setPending(null);
    }

    return {
        ...editor, contract, protection, dirty: dirty || selectionChanged, rulesChanged, pending, saving,
        select, edit, reset, discard, save, discardAndSelect, cancelSelect: () => setPending(null),
    };
}
