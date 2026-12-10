import assert from "node:assert/strict";
import test from "node:test";

import { validateHyroAutomationStatus, validateManualEntryReadiness } from "./hyroAutomationApi.js";

const status = () => ({
    runtimeState: "STOPPED",
    executionVenue: "HYRO_MCP",
    executionMode: "EXTERNAL_SIMULATION",
    newOrderAllowed: false,
    entryAllowed: false,
    targetIdentityVerified: false,
    submittedOrderCount: 0,
    unresolvedOrderCount: 0,
    stopEpoch: 0,
    lastSafeCode: "AUTOMATION_STOPPED",
    stopPolicy: "BLOCK_NEW_ONLY_EXISTING_ORDERS_AND_POSITIONS_UNCHANGED",
    configured: false,
    automationEnabled: false,
    browserOrderSubmissionAllowed: false,
    fillReconciliationStatus: "UNCONFIRMED_OUTPUT_CONTRACT",
    botManagerBinding: "UNBOUND",
    botLifecycleState: "UNBOUND",
    botLoopState: "UNBOUND",
    botExecutionAuthority: "DISABLED",
    trialRulesState: "UNCONFIRMED",
    trialRulesCode: "HYRO_RISK_METRICS_UNCONFIRMED",
    core25kReferenceState: "UNCONFIRMED",
    core25kReferenceCode: "HYRO_RISK_METRICS_UNCONFIRMED",
    riskObservedAt: null,
    riskSourceTimestamp: null,
    riskSourceFreshness: "SOURCE_TIMESTAMP_UNCONFIRMED",
    readWriteSeparation: "SEPARATE_TOKEN_REFERENCES",
    orderLinkIdSupport: "UNCONFIRMED_MCP_SCHEMA",
    haltedReduceOnlyPolicy: "NO_AUTOMATIC_REDUCE_ONLY_UNCONFIRMED",
    blockers: ["HYRO_AUTOMATION_NOT_RUNNING"],
});

test("automation status accepts the bounded external-simulation projection", () => {
    const accepted = validateHyroAutomationStatus(status());
    assert.equal(accepted?.runtimeState, "STOPPED");
    assert.deepEqual(accepted.blockers, ["HYRO_AUTOMATION_NOT_RUNNING"]);
    assert.equal(Object.isFrozen(accepted.blockers), true);
});

test("automation status rejects browser order authority and malformed counts", () => {
    assert.equal(validateHyroAutomationStatus({ ...status(), browserOrderSubmissionAllowed: true }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), submittedOrderCount: -1 }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), unresolvedOrderCount: 1.5 }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), stopEpoch: -1 }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), executionVenue: "KUCOIN_FUTURES" }), null);
});

test("automation status rejects unknown blockers and unconfirmed-contract drift", () => {
    assert.equal(validateHyroAutomationStatus({ ...status(), blockers: [1] }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), blockers: "none" }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), fillReconciliationStatus: undefined }), null);
    assert.equal(validateHyroAutomationStatus({ ...status(), trialRulesState: undefined }), null);
});

test("manual readiness is validated and can never self-grant authority", () => {
    const projection = {
        available: false,
        grantsAuthority: true,
        checks: [
            { name: "availableMargin", state: "BLOCKED", code: "HYRO_AVAILABLE_MARGIN_UNCONFIRMED" },
            { name: "propRules", state: "UNCONFIRMED", code: "HYRO_PROP_RULES_UNCONFIRMED" },
            { name: "unexpectedCheck", state: "READY", code: null },
        ],
        blockers: ["HYRO_AVAILABLE_MARGIN_UNCONFIRMED", "HYRO_PROP_RULES_UNCONFIRMED"],
    };
    const accepted = validateManualEntryReadiness(projection);
    assert.equal(accepted.available, false);
    assert.equal(accepted.grantsAuthority, false);
    assert.equal(accepted.checks.length, 2);
    assert.equal(Object.isFrozen(accepted.blockers), true);
    assert.deepEqual(
        accepted.blockers,
        ["HYRO_AVAILABLE_MARGIN_UNCONFIRMED", "HYRO_PROP_RULES_UNCONFIRMED"],
    );
});

test("manual readiness rejects malformed or missing projections", () => {
    assert.equal(validateManualEntryReadiness(null), null);
    assert.equal(validateManualEntryReadiness([]), null);
    assert.equal(validateManualEntryReadiness({ available: "yes", checks: [], blockers: [] }), null);
    assert.equal(validateManualEntryReadiness({ available: false, checks: {}, blockers: [] }), null);
    assert.equal(validateManualEntryReadiness({ available: false, checks: [], blockers: "none" }), null);
});
