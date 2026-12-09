import assert from "node:assert/strict";
import test from "node:test";
import { buildPropContractView } from "./propContractSelection.js";
import { buildPropProtection, createProtectionDraft } from "./propProtectionModel.js";
import {
    createPropIntegration, projectHyroHistory, projectPropRuntime, PROP_ACCOUNT_TYPES, simulatePropScenario, paperProtectionStatus, hyroConnectionStatus,
} from "./propIntegration.js";

const contract = () => buildPropContractView({
    providerId: "hyrotrader", programId: "two-step", versionId: "public-current",
    accountSize: 50000, phaseId: "verification",
});
const observation = {
    readKind: "SAVED_SNAPSHOT", notLiveObservation: true, stale: true,
    observedAt: "2026-11-28T01:13:46Z",
    source: { provider: "HYRO_OFFICIAL_MCP_READ_ONLY" },
    decisionOnly: { orderSent: false },
    target: { provider: "HYRO", executionVenue: "HYRO_MCP", stagePresent: true, accountScope: "CURRENT_TRIAL_ONLY", binding: "BOUND", identityVerified: true,
        stageType: "evaluation", opaqueKey: "never-project-this" },
    account: { equity: "24999.8", currentLoss: "0.16" },
};

test("historical Trial evidence and isolated PAPER runtime cannot supply current PROP authority", () => {
    const now = Date.parse("2026-12-06T00:00:00Z");
    const history = projectHyroHistory(observation, now);
    assert.equal(history.freshness, "STALE");
    assert.equal(projectHyroHistory({ ...observation, notLiveObservation: false }, now), null);
    assert.equal(projectHyroHistory({ ...observation, source: { provider: "SYNTHETIC" } }, now), null);
    assert.equal(projectHyroHistory({ ...observation, decisionOnly: { orderSent: true } }, now), null);
    assert.equal(projectPropRuntime({ runtimeApplicationStatus: "APPLIED", accountId: "paper-fixture", entryBlockState: "BLOCKED" }).status, "UNKNOWN");

    const source = { paidContract: contract(), history, runtime: projectPropRuntime({ runtimeApplicationStatus: "NOT_APPLIED" }), scenario: "entry" };
    const trial = createPropIntegration({ ...source, accountType: PROP_ACCOUNT_TYPES.TRIAL });
    assert.equal(trial.selection.propAccountId, null);
    assert.equal(trial.selection.contractVersionId, null);
    assert.equal(trial.selection.accountSize, null);
    assert.equal(trial.history.equity, "24999.8");
    assert.equal(trial.currentAccountData.equity, null);
    assert.equal(trial.runtimeEffectiveContext, null);
    assert.equal(trial.runtimeApplicationStatus, "NOT_APPLIED");
    assert.equal(trial.entryBlockState, "UNKNOWN");
    assert.doesNotMatch(JSON.stringify(trial), /never-project-this/);
    const paid = createPropIntegration({ ...source, accountType: PROP_ACCOUNT_TYPES.PAID });
    assert.equal(paid.history, null);
    assert.equal(paid.lastSuccessfulRead, null);
    assert.equal(paid.selection.accountSize, 50000);
    assert.equal(paid.selection.phaseId, "verification");
    assert.equal(trial.selectedContractContext, trial.selection);
    assert.equal(trial.selectedContractContext.accountType, PROP_ACCOUNT_TYPES.TRIAL);
    assert.equal(trial.dataQuality, "STALE");
    assert.equal(trial.configurationStatus, "UNVERIFIABLE · DRAFT ONLY");
    assert.equal(trial.savedLocally, false);
    assert.equal(trial.runtimeApplied, false);
    assert.equal(trial.referenceLimits, null);
    assert.equal(trial.verifiedAccountContext.current, false);
    assert.equal(trial.currentAccountData.currency, null);
    assert.equal(paid.selectedContractContext.challengeId, "two-step");
    assert.equal(paid.accountDataStatus, "UNVERIFIED");
    assert.equal(paid.verifiedAccountContext, null);
    assert.equal(paid.referenceLimits, null);
    const saved = createPropIntegration({
        ...source, accountType: PROP_ACCOUNT_TYPES.PAID, protection: buildPropProtection(contract(), createProtectionDraft()),
        configuration: { saved: true, dirty: false, rulesChanged: false, validation: "VALID" },
    });
    assert.equal(saved.configurationStatus, "SAVED LOCALLY");
    assert.equal(saved.validated, true);
    assert.equal(saved.runtimeApplied, false);
    assert.equal(saved.referenceLimits.authority, "PUBLIC_REFERENCE");
    assert.equal(saved.referenceLimits.appliedToAccount, false);
    assert.ok(saved.referenceLimits.dailyLoss > 0);
});

test("scenarios follow editable thresholds and OFF states, and keep cash notional hypothetical", () => {
    const selected = contract();
    const draft = createProtectionDraft();
    let protection = buildPropProtection(selected, draft);
    assert.equal(simulatePropScenario(selected, protection, "entry").entry, "NO OPTIONAL BLOCK");
    draft.dailyLoss.enabled = true;
    draft.dailyLoss.warningEnabled = true;
    draft.dailyLoss.stop = { mode: "CUSTOM", custom: "4.25" };
    draft.maximumLoss.enabled = true;
    protection = buildPropProtection(selected, draft);
    assert.equal(simulatePropScenario(selected, protection, "normal").warning, "INACTIVE");
    assert.equal(simulatePropScenario(selected, protection, "warning").warning, "ACTIVE");
    assert.equal(simulatePropScenario(selected, protection, "warning").entry, "NO OPTIONAL BLOCK");
    const atStop = simulatePropScenario(selected, protection, "entry");
    assert.equal(atStop.loss, "4.25%");
    assert.equal(atStop.referenceAmount, "2125.00");
    assert.equal(atStop.entry, "BLOCKED");
    assert.equal(simulatePropScenario(selected, protection, "position").position, "ACTION REQUIRED");
    assert.equal(simulatePropScenario(selected, protection, "dailyReset").entry, "NO OPTIONAL BLOCK");
    assert.equal(simulatePropScenario(selected, protection, "maximum").entry, "BLOCKED");
    assert.equal(simulatePropScenario(selected, protection, "unknown").loss, null);
    assert.equal(simulatePropScenario(selected, protection, "unknown").entry, "SIMULATED FAIL-CLOSED");
    assert.equal(simulatePropScenario(null, null, "entry").entry, "UNKNOWN");
});

test("paper-bound runtime is visible only as isolated PAPER protection", () => {
    const applied = projectPropRuntime({
        tradingMode: "PAPER", accountContext: "PROP_CHALLENGE", runtimeApplicationStatus: "APPLIED",
        entryBlockState: "INACTIVE", warningState: "INACTIVE", positionProtectionState: "INACTIVE",
        releaseCondition: null, restartEligibility: "NOT_REQUIRED", lastEvaluatedAt: "2026-12-08T00:00:00Z",
    });
    assert.equal(applied.status, "RUNTIME_APPLIED");
    assert.equal(applied.scope, "PAPER");
    const blocked = projectPropRuntime({
        tradingMode: "PAPER", accountContext: "PROP_CHALLENGE", runtimeApplicationStatus: "APPLIED", entryBlockState: "BLOCKED",
    });
    assert.equal(blocked.status, "RUNTIME_BLOCKED");
    const live = projectPropRuntime({ tradingMode: "LIVE", accountContext: "PROP_CHALLENGE", runtimeApplicationStatus: "APPLIED" });
    assert.equal(live.status, "UNKNOWN");
    const view = createPropIntegration({
        accountType: PROP_ACCOUNT_TYPES.PAID, paidContract: contract(), protection: null, history: null, runtime: applied, scenario: "normal", configuration: null,
    });
    assert.equal(view.connectionStatus, "NOT_CONNECTED");
    assert.equal(view.runtimeApplied, true);
    assert.equal(view.runtimeEffectiveContext.hyroLiveAccount, false);
    assert.equal(view.currentAccountData.equity, null);
    assert.equal(view.runtimeApplicationStatus, "RUNTIME_APPLIED");
});

test("paper protection, Hyro connection, and live protection stay independent", () => {
    const applied = projectPropRuntime({
        tradingMode: "PAPER", accountContext: "PROP_CHALLENGE", runtimeApplicationStatus: "APPLIED",
        protectionEnabled: true, entryBlockState: "INACTIVE",
    });
    assert.equal(paperProtectionStatus(applied), "ACTIVE");
    const blocked = projectPropRuntime({
        tradingMode: "PAPER", accountContext: "PROP_CHALLENGE", runtimeApplicationStatus: "APPLIED",
        protectionEnabled: true, entryBlockState: "BLOCKED",
    });
    assert.equal(paperProtectionStatus(blocked), "BLOCKED");
    const disabled = projectPropRuntime({
        tradingMode: "PAPER", accountContext: "PROP_CHALLENGE", runtimeApplicationStatus: "APPLIED",
        protectionEnabled: false, entryBlockState: "INACTIVE",
    });
    assert.equal(paperProtectionStatus(disabled), "INACTIVE");
    const view = createPropIntegration({
        accountType: PROP_ACCOUNT_TYPES.TRIAL, paidContract: null, protection: null,
        history: { freshness: "STALE", observedAt: "2026-11-28T00:00:00Z" }, runtime: applied, scenario: "normal", configuration: null,
    });
    assert.equal(view.paperProtectionStatus, "ACTIVE");
    assert.equal(view.hyroConnectionStatus, "HISTORICAL_ONLY");
    assert.equal(hyroConnectionStatus(PROP_ACCOUNT_TYPES.PAID, view.history), "UNVERIFIED");
    assert.equal(view.propLiveProtectionStatus, "NOT_APPLIED");
    assert.equal(view.perTradeProtectionStatus, "NOT_APPLIED");
    const perTrade = createPropIntegration({
        accountType: PROP_ACCOUNT_TYPES.PAID, paidContract: contract(), protection: null, history: null,
        runtime: { ...applied, perTradeProtectionStatus: "BLOCKED" }, scenario: "normal", configuration: null,
    });
    assert.equal(perTrade.perTradeProtectionStatus, "BLOCKED");
    assert.equal(perTrade.hyroConnectionStatus, "UNVERIFIED");
    assert.equal(perTrade.propLiveProtectionStatus, "NOT_APPLIED");
    assert.equal(view.connectionStatus, "NOT_CONNECTED");
    assert.equal(view.currentAccountData.equity, null);
});
