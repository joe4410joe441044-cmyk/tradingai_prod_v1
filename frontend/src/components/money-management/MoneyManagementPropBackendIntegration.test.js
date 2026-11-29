import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const readSource = (name) =>
    readFile(new URL(`./${name}`, import.meta.url), "utf8");

test("PROP workspace connects to the backend configuration authority", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    for (const expected of [
        "usePropConfiguration",
        "SAVE CONFIGURATION (BACKEND)",
        "MIGRATE LOCAL PREVIEW TO BACKEND",
        "CONFIGURATION REVISION",
        "CONTRACT VERIFICATION",
        "BACKEND AUTHORITY",
    ]) {
        assert.match(source, new RegExp(expected.replace(/[()]/g, "\\$&")));
    }
    assert.match(source, /data-backend-state=\{backendConfigurationStatus\}/);
    assert.doesNotMatch(source, /placeOrder|createOrder|submitOrder|fetch\(/);
    assert.doesNotMatch(source, /updateMoneyManagementConfiguration/);
});

test("PROP workspace keeps local preview and migration explicit, never automatic", async () => {
    const source = await readSource("MoneyManagementPropChallengeWorkspace.jsx");
    assert.match(source, /readLegacyPropConfiguration/);
    assert.match(source, /createLegacyMigrationCandidate/);
    assert.match(source, /migration && !backendPersisted && backendAvailable/);
    assert.match(source, /SAVE LOCAL PREVIEW/);
    assert.match(source, /SAVED ≠ RUNTIME APPLIED/);
});

test("PROP hook keeps selection isolation and backend revision handling", async () => {
    const source = await readFile(
        new URL("../../features/money-management/hooks/usePropConfiguration.js", import.meta.url),
        "utf8",
    );
    for (const expected of [
        "challengesByProvider",
        "phasesByChallenge",
        "createBackendWritePayload",
        "REVISION_CONFLICT",
        "runtimeConnection",
        "accountId",
    ]) {
        assert.match(source, new RegExp(expected));
    }
    assert.doesNotMatch(source, /placeOrder|createOrder|submitOrder/);
});
