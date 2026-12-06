import assert from "node:assert/strict";
import test from "node:test";
import {
    buildPropContractView,
    formatContractRule,
    INITIAL_PROP_CONTRACT_SELECTION,
    updatePropContractSelection,
} from "./propContractSelection.js";

test("public programs expose bounded account sizes and phase counts", () => {
    const expected = {
        core: [6, 1, 3, 5],
        "one-step": [6, 1, 4, 8],
        "two-step": [6, 2, 5, 10],
        instant: [5, 0, 3, 5],
        "zero-step": [5, 1, 3, 5],
    };
    for (const [programId, [sizeCount, phaseCount, daily, maximum]] of Object.entries(expected)) {
        const selection = updatePropContractSelection(INITIAL_PROP_CONTRACT_SELECTION, { providerId: "hyrotrader", programId });
        const view = buildPropContractView(selection);
        assert.equal(view.provider.id, "hyrotrader");
        assert.equal(view.program.status, programId === "zero-step" ? "DISCONTINUED" : "CURRENT");
        assert.equal(view.program.sizes.length, sizeCount);
        assert.equal(view.program.evaluationPhaseCount, phaseCount);
        assert.equal(view.rules.dailyLoss.value, daily);
        assert.equal(view.rules.maximumLoss.value, maximum);
    }
});

test("Two-Step maps its USD list price and updates evaluated profit target by phase", () => {
    const selection = updatePropContractSelection(INITIAL_PROP_CONTRACT_SELECTION, {
        programId: "two-step", accountSize: 50000,
    });
    const challenge = buildPropContractView(selection);
    const verification = buildPropContractView(updatePropContractSelection(selection, { phaseId: "verification" }));
    assert.equal(challenge.price.listPrice, 379);
    assert.equal(challenge.price.actualPurchasePrice, null);
    assert.equal(challenge.price.checkoutPrice, null);
    assert.equal(challenge.rules.dailyLoss.referenceAmount, "2500.00");
    assert.equal(challenge.rules.maximumLoss.referenceAmount, "5000.00");
    assert.equal(challenge.rules.dailyLoss.resetTimezone, "UTC");
    assert.equal(challenge.rules.profitTarget.value, 10);
    assert.equal(verification.rules.profitTarget.value, 5);
    assert.equal(verification.rules.minimumDays.value, 4);
    assert.equal(verification.contractStatus, "UNVERIFIED");
    assert.equal(verification.rules.dailyLoss.status, "VERIFIED");
    assert.ok(verification.rules.dailyLoss.verifiedAt);
    assert.ok(verification.rules.dailyLoss.evidence.every(({ url, type }) => url.startsWith("https://www.hyrotrader.com/") && type));
});

test("program changes discard unsupported sizes and phases while preserving compatible sizes", () => {
    const two = updatePropContractSelection(INITIAL_PROP_CONTRACT_SELECTION, {
        programId: "two-step", accountSize: 200000, phaseId: "verification",
    });
    const instant = updatePropContractSelection(two, { programId: "instant" });
    assert.equal(instant.accountSize, "");
    assert.equal(instant.phaseId, "funded");
    const view = buildPropContractView(instant);
    assert.equal(view.price, null);
    assert.equal(view.rules.dailyLoss.referenceAmount, null);
    assert.equal(formatContractRule(view.rules.profitTarget), "NOT_APPLICABLE");
    assert.equal(view.rules.firstPayoutDays.value, 3);
    assert.equal(view.rules.maximumLossPerTrade.value, 2);
    const withSize = updatePropContractSelection(instant, { accountSize: 100000 });
    assert.equal(updatePropContractSelection(withSize, { programId: "one-step" }).accountSize, 100000);
});

test("historical conditions retain conflicts and unknown terms without substituting a live price", () => {
    const one = updatePropContractSelection(INITIAL_PROP_CONTRACT_SELECTION, { programId: "one-step", accountSize: 50000 });
    const old = buildPropContractView(updatePropContractSelection(one, {
        versionId: "one-october", purchaseDate: "2026-10-15",
    }));
    assert.equal(old.rules.maximumLoss.value, 6);
    assert.equal(old.rules.minimumDays.value, null);
    assert.equal(old.rules.minimumDays.status, "CONFLICT");
    assert.equal(old.rules.minimumDays.evidence.length, 2);
    assert.ok(old.rules.minimumDays.evidence.some(({ status }) => status === "OUTDATED"));
    assert.equal(old.price.listPrice, null);
    assert.equal(old.price.historicalListPrice, 499);
    assert.equal(old.price.status, "OUTDATED");

    const pending = buildPropContractView(updatePropContractSelection(one, { versionId: "" }));
    assert.equal(pending.version, null);
    assert.equal(pending.rules.maximumLoss.status, "UNKNOWN");
    assert.equal(pending.rules.maximumLoss.referenceAmount, null);
    assert.equal(pending.price, null);
    assert.ok(pending.scopeWarning);

    const mismatch = buildPropContractView(updatePropContractSelection(one, { purchaseDate: "2026-10-15" }));
    assert.ok(mismatch.scopeWarning);
    assert.equal(mismatch.contractStatus, "UNVERIFIED");
});
