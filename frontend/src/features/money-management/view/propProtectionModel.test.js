import assert from "node:assert/strict";
import test from "node:test";
import { buildPropContractView, updatePropContractSelection } from "./propContractSelection.js";
import { buildPropProtection, createProtectionDraft, protectionPoints } from "./propProtectionModel.js";
import { protectionRulesChanged, readPropProtectionStore, savePropProtection, savePropProtectionDraft } from "./propProtectionStorage.js";

const selection = { providerId: "hyrotrader", programId: "two-step", versionId: "public-current", accountSize: 50000, phaseId: "challenge" };
const view = (changes = {}) => buildPropContractView(updatePropContractSelection(selection, changes));
const custom = (value) => ({ mode: "CUSTOM", custom: value });

test("AUTO protection is a reference on the contract basis and all controls default OFF", () => {
    const contract = view();
    const result = buildPropProtection(contract, createProtectionDraft());
    assert.equal(contract.contractStatus, "UNVERIFIED");
    assert.equal(result.valid, true);
    assert.deepEqual(result.rows.dailyLoss.auto, { stop: 450, warning: 405, buffer: 50 });
    assert.deepEqual(result.rows.maximumLoss.auto, { stop: 900, warning: 810, buffer: 100 });
    assert.equal(result.rows.dailyLoss.settings.enabled, false);
    assert.equal(result.rows.dailyLoss.settings.warningEnabled, false);
    assert.equal(result.rows.maximumLossPerTrade, undefined);
    const instant = buildPropProtection(view({ programId: "instant" }), createProtectionDraft());
    assert.equal(instant.rows.maximumLossPerTrade.auto.stop, 180);
});

test("missing and conflicting rules and unsupported methods withhold AUTO", () => {
    for (const contract of [
        view({ accountSize: "" }),
        view({ versionId: "" }),
        view({ purchaseDate: "2026-10-15" }),
        buildPropContractView({ ...selection, programId: "one-step", versionId: "one-october" }),
    ]) {
        const result = buildPropProtection(contract, createProtectionDraft());
        assert.equal(result.valid, false);
        assert.equal(result.rows.dailyLoss.auto.stop, undefined);
    }
    for (const changes of [{ status: "UNKNOWN" }, { calculationMethod: "TRAILING" }]) {
        const contract = view();
        Object.assign(contract.rules.dailyLoss, changes);
        const result = buildPropProtection(contract, createProtectionDraft());
        assert.equal(result.valid, false);
        assert.equal(result.rows.dailyLoss.auto.stop, undefined);
    }
});

test("strict input checks enforce STOP, warning, and buffer relationships", () => {
    for (const input of ["NaN", "Infinity", "-1", "1e2", "5.001", "4x", ""]) assert.equal(protectionPoints(input), null);
    const draft = createProtectionDraft();
    draft.dailyLoss.stop = custom("5");
    draft.dailyLoss.warning = custom("5");
    draft.dailyLoss.buffer = custom("0");
    assert.deepEqual(Object.keys(buildPropProtection(view(), draft).rows.dailyLoss.errors).sort(), ["buffer", "stop", "warning"]);
    draft.dailyLoss.stop = custom("4.75");
    draft.dailyLoss.buffer = custom("0.20");
    draft.dailyLoss.warning = custom("4.60");
    let result = buildPropProtection(view(), draft);
    assert.equal(result.valid, true);
    assert.equal(result.rows.dailyLoss.remaining, 25);
    assert.equal(result.rows.dailyLoss.narrowBuffer, true);
    draft.dailyLoss.stop.mode = "AUTO";
    draft.dailyLoss.warning.mode = "AUTO";
    result = buildPropProtection(view(), draft);
    assert.deepEqual(result.rows.dailyLoss.selected, { stop: 480, warning: 432, buffer: 20 });
    assert.equal(view().rules.dailyLoss.value, 5);
});

test("save restores selection and isolates account size, phase, program and version", () => {
    const backing = new Map();
    const storage = {
        getItem: (key) => backing.get(key) ?? null,
        setItem: (key, value) => backing.set(key, value),
    };
    const cases = [
        selection,
        { ...selection, accountSize: 100000 },
        { ...selection, phaseId: "verification" },
        { ...selection, versionId: "two-october" },
        { ...selection, programId: "one-step" },
    ];
    const savedValues = ["4.20", "4.30", "4.40", "4.50", "3.40"];
    for (const [index, item] of cases.entries()) {
        const draft = createProtectionDraft();
        draft.dailyLoss.stop = custom(savedValues[index]);
        const saved = savePropProtection(storage, item, draft, 0);
        assert.equal(saved.revision, 1);
        assert.equal(saved.selection.programId, item.programId);
        assert.equal(saved.policyVersion, "protection-preview-v1");
        assert.equal(saved.draft.dailyLoss.stop.custom, savedValues[index]);
        assert.equal(saved.selection.price, undefined);
        assert.match(saved.fingerprint, /^v1-[a-f0-9]{16}$/);
    }
    const store = readPropProtectionStore(storage);
    assert.equal(Object.keys(store.profiles).length, 5);
    assert.equal(store.profiles[store.activeScope].selection.programId, "one-step");
    const protection = buildPropProtection(view(), createProtectionDraft());
    const original = store.profiles[protection.scope];
    assert.equal(original.draft.dailyLoss.stop.custom, "4.20");
    assert.equal(protectionRulesChanged(original, protection), false);
    const updatedRule = view();
    updatedRule.rules.dailyLoss.value = 4;
    assert.equal(protectionRulesChanged(original, buildPropProtection(updatedRule, original.draft)), true);
    assert.equal(protectionRulesChanged({ ...original, policyVersion: "old" }, protection), true);
    assert.throws(() => savePropProtection(storage, selection, original.draft, 0), /REVISION_CONFLICT/);
    assert.throws(() => savePropProtection(storage, { ...selection, versionId: "" }, original.draft, 1), /INVALID_PROTECTION/);
    const failureStorage = { ...storage, setItem: () => { throw new Error("quota"); } };
    assert.throws(() => savePropProtection(failureStorage, selection, original.draft, 1), /quota/);
    assert.deepEqual(readPropProtectionStore(storage), store);
});

test("validation classifies valid, narrow warning, invalid and unverified values", () => {
    const draft = createProtectionDraft();
    draft.dailyLoss.warning = custom("0");
    assert.equal(buildPropProtection(view(), draft).validation, "VALID");
    draft.dailyLoss.warning = custom("4.49");
    let protection = buildPropProtection(view(), draft);
    assert.equal(protection.validation, "WARNING");
    assert.equal(protection.rows.dailyLoss.warningGap, 1);
    assert.equal(protection.rows.dailyLoss.narrowWarningGap, true);
    assert.equal(protection.valid, true);
    draft.dailyLoss.warning = custom("4.50");
    assert.equal(buildPropProtection(view(), draft).validation, "INVALID");
    assert.equal(buildPropProtection(view({ versionId: "" }), draft).validation, "UNVERIFIABLE");
    draft.dailyLoss.warning = custom("-1");
    assert.equal(buildPropProtection(view({ versionId: "" }), draft).validation, "INVALID");

    const stale = view();
    stale.rules.dailyLoss.status = "OUTDATED";
    protection = buildPropProtection(stale, createProtectionDraft());
    assert.equal(protection.outdated, true);
    assert.equal(protection.draftOnly, true);
    assert.equal(protection.rows.dailyLoss.auto.stop, undefined);
});

test("unverifiable drafts stay distinct from legacy validated profiles and can be promoted explicitly", () => {
    let payload = null;
    const storage = {
        getItem: () => payload,
        setItem: (_key, value) => { payload = value; },
    };
    const first = createProtectionDraft();
    first.dailyLoss.stop = custom("4.25");
    const saved = savePropProtection(storage, selection, first, 0);
    // A Task 3 envelope did not have draft metadata or a status field.
    const legacy = JSON.parse(payload);
    delete legacy.activeDraftScope;
    delete legacy.drafts;
    delete legacy.profiles[legacy.activeScope].status;
    payload = JSON.stringify(legacy);
    const unresolved = { ...selection, purchaseDate: "2026-10-01" };
    const draft = createProtectionDraft();
    draft.dailyLoss.stop = custom("4.30");
    assert.throws(() => savePropProtection(storage, unresolved, draft, 1), /INVALID_PROTECTION/);
    assert.throws(() => savePropProtectionDraft(storage, selection, draft, 0), /INVALID_PROTECTION/);
    const pending = savePropProtectionDraft(storage, unresolved, draft, 0);
    let store = readPropProtectionStore(storage);
    assert.equal(pending.status, "DRAFT");
    assert.equal(store.drafts[store.activeDraftScope].draft.dailyLoss.stop.custom, "4.30");
    assert.equal(store.profiles[store.activeScope].draft.dailyLoss.stop.custom, "4.25");
    assert.equal(store.profiles[store.activeScope].revision, saved.revision);
    assert.throws(() => savePropProtection(storage, selection, draft, 1, 0), /REVISION_CONFLICT/);
    const reviewed = savePropProtection(storage, selection, draft, 1, 1);
    store = readPropProtectionStore(storage);
    assert.equal(store.activeDraftScope, null);
    assert.deepEqual(store.drafts, {});
    assert.equal(reviewed.status, "VALIDATED");
    assert.equal(reviewed.revision, 2);
    assert.equal(reviewed.draft.dailyLoss.stop.custom, "4.30");
});
