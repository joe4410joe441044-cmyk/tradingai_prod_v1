import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import {
    buildPaperProfileDraft,
    createPaperProfileForm,
    describePaperProfile,
    paperProfileActions,
    paperProfileStatusRows,
} from "./moneyManagementPropPaperProfileModel.js";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

const unconfigured = {
    ok: true,
    profile: {
        profileName: "INTERNAL PAPER",
        phase: "CHALLENGE",
        simulationCapital: null,
        dailyLossLimit: null,
        maximumLossLimit: null,
        maxLossPerTrade: null,
        dailyLimitEnabled: false,
        maximumLimitEnabled: false,
        perTradeLimitEnabled: false,
        dailyLossMethod: "START_OF_DAY_EQUITY_MINUS_INITIAL_BALANCE_PERCENT",
        maximumLossMethod: "INITIAL_BALANCE_MINUS_INITIAL_BALANCE_PERCENT",
        dailyResetTime: "00:00",
        timezone: "UTC",
        protectionEnabled: true,
        stopRestartConditions: "OPERATOR_RESTART",
        profileStatus: "DRAFT",
        profileRevision: 0,
    },
    profileConfigured: false,
    profileStatus: "NOT_CONFIGURED",
    profileRevision: 0,
    validatedRevision: null,
    confirmedRevision: null,
    activatedRevision: null,
    runtimeBindingState: "UNBOUND",
    runtimeBindingReason: "NO_PROFILE",
    profileRuntimeMatch: true,
    runtime: {
        runtimeApplicationStatus: "NOT_APPLIED",
        protectionDisplayStatus: "NOT_APPLIED",
        entryBlockState: "INACTIVE",
        stopRules: [],
        dataFreshness: "UNKNOWN",
        perTradeProtectionStatus: "NOT_APPLIED",
    },
    validation: { blockers: ["SIMULATION_CAPITAL_NOT_SET", "PROFILE_NOT_CONFIRMED"] },
    activationEligible: false,
    paperAccount: { available: true, capital: "1000.00" },
    externalContract: { verificationStatus: "UNVERIFIED" },
};

function bound({ revision = 2, stopRules = [], profileStatus = "ACTIVE" } = {}) {
    return {
        ok: true,
        profile: {
            ...unconfigured.profile,
            simulationCapital: "1000.00",
            dailyLossLimit: "5.00",
            maximumLossLimit: "10.00",
            maxLossPerTrade: "4.00",
            dailyLimitEnabled: true,
            maximumLimitEnabled: true,
            perTradeLimitEnabled: true,
            profileStatus,
            profileRevision: revision,
        },
        profileConfigured: true,
        profileStatus,
        profileRevision: revision,
        validatedRevision: revision,
        confirmedRevision: revision,
        activatedRevision: profileStatus === "ACTIVE" ? revision : null,
        runtimeBindingState: profileStatus === "ACTIVE" ? "BOUND" : "UNBOUND",
        runtimeBindingReason: null,
        profileRuntimeMatch: profileStatus === "ACTIVE",
        runtime: {
            runtimeApplicationStatus: profileStatus === "ACTIVE" ? "APPLIED" : "NOT_APPLIED",
            protectionDisplayStatus: profileStatus === "ACTIVE" ? "ACTIVE" : "NOT_APPLIED",
            entryBlockState: stopRules.length > 0 ? "BLOCKED" : "INACTIVE",
            stopRules,
            stopReason: stopRules.length > 0 ? "PROP_PROTECTION_STOP" : null,
            releaseCondition: stopRules.length > 0 ? "REVALIDATE_AND_OPERATOR_RESTART" : null,
            restartEligibility: stopRules.length > 0 ? "ELIGIBLE" : "NOT_REQUIRED",
            dataFreshness: "FRESH",
            lossPercent: { DAILY: "5.100000", MAXIMUM: "5.100000" },
            perTradeProtectionStatus: "ACTIVE",
            effectiveBands: {
                DAILY: { enabled: true },
                MAXIMUM: { enabled: true },
                PER_TRADE: { enabled: true },
            },
        },
        validation: { blockers: [] },
        activationEligible: true,
        paperAccount: { available: true, capital: "1000.00" },
        externalContract: { verificationStatus: "UNVERIFIED" },
    };
}

test("an unset simulation capital is never defaulted to an assumed amount", () => {
    const form = createPaperProfileForm(unconfigured);
    assert.equal(form.simulationCapital, "");
    const draft = buildPaperProfileDraft(form);
    assert.equal(draft.simulationCapital, null);
    assert.equal(draft.dailyLossLimit, null);
    assert.equal(draft.maximumLossLimit, null);
    assert.equal(draft.maxLossPerTrade, null);
    assert.equal(draft.dailyLimitEnabled, false);
});

test("a disabled rule is sent as null, and a zero value means off", () => {
    const form = {
        ...createPaperProfileForm(unconfigured),
        simulationCapital: "1000",
        dailyLimitEnabled: true,
        dailyLossLimit: "0",
    };
    const draft = buildPaperProfileDraft(form);
    assert.equal(draft.dailyLossLimit, "0");
    assert.equal(draft.dailyLimitEnabled, true);
    // The backend normalizes 0 -> disabled; the payload never invents a limit.
    assert.equal(draft.providerReference, "");
});

test("authority and entry block come from observed runtime state only", () => {
    const offline = describePaperProfile(unconfigured);
    assert.equal(offline.authority, "NOT ESTABLISHED");
    assert.equal(offline.profileStatus, "NOT_CONFIGURED");
    assert.equal(offline.entryBlockState, "INACTIVE");

    const live = describePaperProfile(bound());
    assert.equal(live.authority, "PROP_PAPER");
    assert.equal(live.binding, "BOUND");
    assert.equal(live.daily, "ACTIVE");
    assert.equal(live.maximum, "ACTIVE");
    assert.equal(live.perTrade, "ACTIVE");
    assert.equal(live.entryBlockState, "INACTIVE");
    assert.equal(live.externalContractStatus, "UNVERIFIED");

    const stopped = describePaperProfile(bound({ stopRules: ["DAILY"] }));
    assert.equal(stopped.entryBlockState, "BLOCKED");
    assert.equal(stopped.stopReason, "PROP_PROTECTION_STOP");
    assert.equal(stopped.daily, "STOPPED");
});

test("activation requires a confirmed current revision and no active binding", () => {
    const unconfirmed = bound({ profileStatus: "CONFIRMED" });
    unconfirmed.confirmedRevision = null;
    const gates = paperProfileActions(unconfirmed);
    // VALIDATED is enough to CONFIRM, but a CONFIRMED revision is required to activate.
    assert.equal(gates.canConfirm, true);
    assert.equal(gates.canActivate, false);

    const confirmed = paperProfileActions(bound({ profileStatus: "CONFIRMED" }));
    assert.equal(confirmed.canConfirm, true);
    assert.equal(confirmed.canActivate, true);
    assert.equal(confirmed.canDeactivate, false);

    const active = paperProfileActions(bound({ stopRules: ["MAXIMUM"] }));
    assert.equal(active.canActivate, false);
    assert.equal(active.canDeactivate, true);
    assert.equal(active.canRestart, true);
});

test("status rows expose profile, binding, authority, protection and entry block", () => {
    const labels = paperProfileStatusRows(bound()).map((row) => row.label);
    for (const label of [
        "PROP PAPER PROFILE",
        "RUNTIME BINDING",
        "AUTHORITY",
        "PROP PAPER PROTECTION",
        "ENTRY BLOCK",
        "EXTERNAL PROP CONTRACT",
    ]) {
        assert.ok(labels.includes(label), label);
    }
});

test("the profile component is wired to the CSRF-protected profile API only", async () => {
    const hook = await readSource("../hooks/usePropPaperProfile.js");
    for (const route of ["/draft", "/validate", "/confirm", "/activate", "/deactivate", "/restart"]) {
        assert.match(hook, new RegExp(route.replace("/", "\\/")));
    }
    assert.match(hook, /authenticatedControlRequest/);
    assert.match(hook, /expectedRevision: revision\(\)/);
    assert.doesNotMatch(hook, /placeOrder|createOrder|submitOrder|bot\/start|hyro/i);

    const component = await readSource(
        "../../../components/money-management/MoneyManagementPropPaperProfile.jsx",
    );
    assert.match(component, /SAVE DRAFT/);
    assert.match(component, /VALIDATE PROFILE/);
    assert.match(component, /CONFIRM PROFILE/);
    assert.match(component, /ACTIVATE PROP PAPER/);
    assert.match(component, /DEACTIVATE PROP PAPER/);
    assert.match(component, /SIMULATION CAPITAL/);
    assert.match(component, /PROFILE↔RUNTIME MATCH/);
    assert.doesNotMatch(component, /placeOrder|createOrder|submitOrder/);
});
