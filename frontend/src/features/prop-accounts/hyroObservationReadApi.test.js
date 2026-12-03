import assert from "node:assert/strict";
import test from "node:test";

import {
    HYRO_OBSERVATION_READ_MODEL_PATH,
    readHyroObservationReadModel,
    validateHyroObservationReadModel,
} from "./hyroObservationReadApi.js";
import { buildHyroObservationView } from "./hyroObservationViewModel.js";

function baseModel() {
    return {
        schemaVersion: "hyro-observation-read-model/v1",
        readKind: "SAVED_SNAPSHOT",
        notLiveObservation: true,
        observedAt: "2026-11-28T01:13:46.830056Z",
        ageSeconds: 120,
        stale: false,
        freshness: "FRESH",
        source: { provider: "HYRO_OFFICIAL_MCP_READ_ONLY", observationVersion: "v0.1" },
        target: {
            provider: "HYRO", executionVenue: "HYRO_MCP", accountScope: "CURRENT_TRIAL_ONLY",
            challengeStatus: "active", stagePresent: true, stageType: "evaluation",
            identityVerified: true, opaqueKey: "2fd1a9aa347b5ee5", binding: "BOUND",
        },
        account: {
            complete: true, targetActive: true, equity: "24999.8", currentLoss: "0.16",
            violationCount: 0, positionCount: 0, openOrderCount: 0,
            completeness: {
                positions: "COMPLETE", openOrders: "COMPLETE",
                conditionalOpenOrders: "UNCONFIRMED_NOT_CALLED",
                flatClaim: "FLAT_CONFIRMED", positionsPages: 1, openOrdersPages: 1,
            },
        },
        universe: {
            accountEligibilityIsNotListing: true, symbolOmittedAccepted: false,
            btcPresentInProviderList: false, btcPresentInRegisteredList: true,
            scopeNote: "note",
            providerScope: {
                status: "UNKNOWN_UNIVERSE", complete: false, providerComplete: false,
                pages: 0, symbols: [], notes: [], instruments: [],
            },
            registeredScope: {
                status: "RESTRICTED_REGISTERED_UNIVERSE", complete: true, providerComplete: false,
                pages: 1, symbols: ["BTCUSDT"], notes: [],
                instruments: [{ symbol: "BTCUSDT", contractType: "LinearPerpetual", venue: "HYRO_MCP" }],
            },
        },
        marketData: {
            dataVenue: "UNKNOWN", executionVenue: "HYRO_MCP", liveEligibility: "UNKNOWN_BLOCKED",
            officialReadOnlyMarketFeedConfirmed: false, liveObservationProducerImplemented: false,
            producerKindsImplemented: ["SYNTHETIC", "SAVED_REPLAY"], snapshotTaken: false,
            reason: "NO_CONFIRMED_LIVE_MARKET_FEED_FOR_HYRO_UNIVERSE",
        },
        decisionOnly: {
            status: "DATA_UNAVAILABLE", reason: "NO_RANKABLE_MARKET",
            selectionStatus: "NO_RANKABLE_MARKET", orderSent: false, signal: null, sizing: null,
        },
        ffContract: {
            atObservation: "ABSENT_PROPOSAL_ONLY",
            current: "PRESENT_ISOLATED_CANDIDATE_NOT_INTEGRATED",
            orderAuthority: false, contractVersion: "work-ff-02-provider-selection/v1",
            referenceCommit: "2d593b1", contractSha256: "85aef",
        },
        readiness: {
            autopilotReady: false, liveMarketFeedConnected: false,
            liveEligibility: "UNKNOWN_BLOCKED", microEdgeMM: "SYNTHETIC_ONLY_NOT_LIVE_READY",
            reason: "NO_CONFIRMED_LIVE_MARKET_FEED_FOR_HYRO_UNIVERSE",
        },
        safety: {
            productionImpact: "NONE", mutationCallCount: 0, orderCallCount: 0,
            previewCallCount: 0, cancelCallCount: 0, closeCallCount: 0,
            leverageChangeCount: 0, protectionCallCount: 0, rawPayloadStored: false,
        },
        blockers: ["NO_CONFIRMED_LIVE_MARKET_FEED"],
        limits: { maxToolCalls: 48 },
    };
}

function response(body, { ok = true, status = 200 } = {}) {
    return { ok, status, json: async () => body };
}

test("validates and freezes a well-formed read model", () => {
    const validated = validateHyroObservationReadModel(baseModel());
    assert.ok(validated);
    assert.equal(validated.notLiveObservation, true);
    assert.throws(() => { "use strict"; validated.notLiveObservation = false; });
});

test("rejects live claims, order authority, mutation claims, and forbidden keys", () => {
    const live = baseModel();
    live.notLiveObservation = false;
    assert.equal(validateHyroObservationReadModel(live), null);

    const authority = baseModel();
    authority.ffContract.orderAuthority = true;
    assert.equal(validateHyroObservationReadModel(authority), null);

    const mutation = baseModel();
    mutation.safety.mutationCallCount = 1;
    assert.equal(validateHyroObservationReadModel(mutation), null);

    const leaked = baseModel();
    leaked.account.rawToken = "x";
    assert.equal(validateHyroObservationReadModel(leaked), null);
});

test("read success uses GET (no mutation) and returns the model", async () => {
    const calls = [];
    const result = await readHyroObservationReadModel({
        request: async (path, options) => {
            calls.push([path, options]);
            return response({ ok: true, readModel: baseModel() });
        },
    });
    assert.equal(result.ok, true);
    assert.equal(calls[0][0], HYRO_OBSERVATION_READ_MODEL_PATH);
    assert.equal(calls[0][1].method, "GET");
});

test("read failure surfaces safe error codes", async () => {
    const invalid = await readHyroObservationReadModel({
        request: async () => response({ ok: true, readModel: { ...baseModel(), readKind: "LIVE" } }),
    });
    assert.deepEqual(invalid, { ok: false, status: 200, code: "HYRO_OBSERVATION_INVALID_RESPONSE" });

    const failed = await readHyroObservationReadModel({
        request: async () => response({ ok: false, error: { code: "HYRO_OBSERVATION_STATE_NOT_FOUND" } }, { ok: false, status: 404 }),
    });
    assert.equal(failed.code, "HYRO_OBSERVATION_STATE_NOT_FOUND");

    const unauthorized = await readHyroObservationReadModel({
        request: async () => response({ ok: false, error: { code: "UNAUTHORIZED" } }, { ok: false, status: 401 }),
    });
    assert.deepEqual(unauthorized, { ok: false, status: 401, code: "HYRO_OBSERVATION_UNAUTHORIZED" });

    const network = await readHyroObservationReadModel({
        request: async () => { throw new Error("boom"); },
    });
    assert.equal(network.code, "HYRO_OBSERVATION_NETWORK_FAILED");
});

test("partial and unknown completeness never become an empty or zero claim", () => {
    const partial = baseModel();
    partial.account.completeness.positions = "PARTIAL";
    partial.account.completeness.conditionalOpenOrders = "UNKNOWN";
    partial.freshness = "STALE";
    partial.stale = true;
    const validated = validateHyroObservationReadModel(partial);
    assert.ok(validated);
    const view = buildHyroObservationView(validated);
    assert.equal(view.account.positionsState, "部分取得");
    assert.match(view.account.conditionalOrdersState, /不明/);
    assert.equal(view.stale, true);
    assert.match(view.freshnessText, /STALE/);
});
