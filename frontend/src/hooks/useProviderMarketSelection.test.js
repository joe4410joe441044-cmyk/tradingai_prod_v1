import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const dataUrl = (code) => `data:text/javascript,${encodeURIComponent(code)}`;

test("provider hook rejects late responses after switching, unmounting and remounting", async () => {
    const slots = [];
    let cursor = 0;
    let effect;
    let cleanup;
    let dependencies;
    let changed = false;
    const pending = [];
    const harness = {
        operator: { enabled: true, accountMode: "HYRO" },
        useState(initial) {
            const index = cursor++;
            if (!(index in slots)) slots[index] = typeof initial === "function" ? initial() : initial;
            return [slots[index], (value) => { slots[index] = value; changed = true; }];
        },
        useRef(initial) {
            const index = cursor++;
            if (!(index in slots)) slots[index] = { current: initial };
            return slots[index];
        },
        useEffect(callback, deps) {
            if (!dependencies || deps.some((value, index) => value !== dependencies[index])) {
                effect = callback;
                dependencies = deps;
            }
        },
        fetch(options) {
            return new Promise((resolve) => pending.push({ resolve, signal: options.signal }));
        },
    };
    globalThis.__ff02HookHarness = harness;
    let source = await readFile(new URL("./useProviderMarketSelection.js", import.meta.url), "utf8");
    source = source.replace('from "react";', `from "${dataUrl("const h=globalThis.__ff02HookHarness;export const useState=h.useState;export const useEffect=h.useEffect;export const useRef=h.useRef;")}";`)
        .replace('from "../state/hyro-trial/HyroTrialOperatorContext.jsx";', `from "${dataUrl("export const useOptionalHyroTrialOperator=()=>globalThis.__ff02HookHarness.operator;")}";`)
        .replace('from "../features/prop-accounts/hyroSavedSnapshotApi.js";', `from "${dataUrl("export const fetchHyroSavedSnapshot=(options)=>globalThis.__ff02HookHarness.fetch(options);")}";`)
        .replace('from "../features/prop-accounts/hyroSavedSnapshot.js";', `from "${dataUrl("export const snapshotToAmsStatus=snapshot=>snapshot.status;")}";`)
        .replace('from "../features/market-selection/providerMarketSelection.js";', `from "${new URL("../features/market-selection/providerMarketSelection.js", import.meta.url).href}";`)
        // FF03-R1: the PROP card context is a real module, so the harness must
        // resolve it by URL instead of inlining a stub.
        .replace('from "../features/market-selection/propSelectionContext.js";', `from "${new URL("../features/market-selection/propSelectionContext.js", import.meta.url).href}";`);
    const { useProviderMarketSelection: runHook } = await import(dataUrl(source));
    const normal = {
        activeSymbol: "NORMAL_ONLY",
        providerResolution: {
            provider: "KUCOIN_FUTURES",
            registry: {
                providers: [
                    { providerId: "KUCOIN_FUTURES", displayName: "KuCoin Futures" },
                ],
            },
        },
    };
    const render = () => {
        let result;
        do {
            changed = false; cursor = 0;
            result = runHook(normal);
        } while (changed);
        if (effect) { cleanup?.(); const callback = effect; effect = null; cleanup = callback(); }
        return result;
    };
    const flush = () => new Promise((resolve) => globalThis.setImmediate(resolve));
    try {
        assert.equal(render().loading, true); await flush();
        harness.operator.accountMode = "KUCOIN";
        // R1-10: the NORMAL label follows the resolved capability registration,
        // not a hard-coded "KuCoin" assumption.
        const normalResult = render();
        assert.equal(normalResult.status, normal);
        assert.equal(normalResult.providerLabel, "KuCoin Futures");
        assert.equal(normalResult.accountContextLabel, "NORMAL / KuCoin Futures");
        assert.equal(normalResult.isProp, false);
        assert.equal(normalResult.registration?.displayName, "KuCoin Futures");
        assert.equal(pending[0].signal.aborted, true);
        pending[0].resolve({ ok: true, snapshot: { status: { activeSymbol: "STALE_PROP" } } });
        await flush(); assert.equal(render().status, normal);
        harness.operator.accountMode = "HYRO";
        // FF03-R1: an unavailable PROP account keeps a structured status so the
        // same card renders its real blockers instead of collapsing to null.
        const waitingProp = render().status;
        assert.notEqual(waitingProp, normal);
        assert.equal(waitingProp.availability, "UNAVAILABLE");
        assert.equal(waitingProp.activeSymbol, null);
        assert.equal(waitingProp.executionEligibility.selectedSymbol, null);
        await flush();
        pending[1].resolve({ ok: true, snapshot: { status: { activeSymbol: "CURRENT_PROP" } } });
        await flush(); assert.equal(render().status.activeSymbol, "CURRENT_PROP");
        harness.operator.accountMode = "KUCOIN"; render();
        harness.operator.accountMode = "HYRO"; render(); await flush();
        cleanup();
        pending[2].resolve({ ok: true, snapshot: { status: { activeSymbol: "AFTER_UNMOUNT" } } });
        await flush();
        // A late response after unmount must never reach the card.
        assert.notEqual(render().status.activeSymbol, "AFTER_UNMOUNT");

        // R1-10: a PROP provider that is not HyroTrader is displayed as itself.
        // The registry entry wins; without one the evidence's own display name
        // is used rather than the HyroTrader account-mode default.
        normal.providerResolution.registry.providers.push({
            providerId: "FUTUREPROP", displayName: "Future PROP",
            executionVenues: ["FUTUREPROP_MCP"],
        });
        // Re-enter PROP so a fresh observation is requested for the new provider.
        harness.operator.accountMode = "KUCOIN"; render();
        harness.operator.accountMode = "HYRO"; render(); await flush();
        pending[3].resolve({
            ok: true,
            snapshot: { status: { activeSymbol: "FUTURE_ACTIVE", providerSelection: { provider: "FUTUREPROP" } } },
        });
        await flush();
        const futureProp = render();
        assert.equal(futureProp.providerLabel, "Future PROP");
        assert.equal(futureProp.accountContextLabel, "PROP / Future PROP");

        harness.operator.enabled = false;
        assert.equal(render().status, normal);
    } finally { cleanup?.(); delete globalThis.__ff02HookHarness; }
});
