import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// ISOLATED PREVIEW build. Produces a self-contained static bundle under
// dist-preview/ that includes BOTH the main app (index.html) and the
// dev-only PROP CHALLENGE preview harness (preview-prop-challenge.html).
// This config is never used by `npm run build` (production) and its output
// is served only by the isolated local preview server, never deployed.

// Phase A root-cause fix (PREVIEW_CONFIGURATION_ONLY): the NORMAL/PROP
// account selector (`AccountSwitch`) and the PROP/HyroTrader market view are
// gated behind the HyroTrial operator feature flag. The production build sets
// `VITE_HYRO_TRIAL_OPERATOR_ENABLED=true`, but the isolated preview build did
// not, so the operator provider rendered `enabled=false` and `AccountSwitch`
// returned null (selector hidden). Set the isolated-preview flag here so the
// selector renders display-only, and so `HYRO_TRIAL_OPERATOR_ISOLATED_PREVIEW`
// suppresses the WebSocket runtime (no live socket in the loopback preview).
// This changes preview configuration only; production logic is untouched.
// (Vite configs execute under Node, so `process` is available here.)
// eslint-disable-next-line no-undef
process.env.VITE_HYRO_TRIAL_OPERATOR_PREVIEW_ENABLED = "true";

export default defineConfig({
    plugins: [react()],

    build: {
        outDir: "dist-preview",
        emptyOutDir: true,
        rollupOptions: {
            input: {
                main: "index.html",
                preview: "preview-prop-challenge.html",
            },
        },
    },
});
