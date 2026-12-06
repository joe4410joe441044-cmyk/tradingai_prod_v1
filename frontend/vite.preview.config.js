import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// ISOLATED PREVIEW build. Produces a self-contained static bundle under
// dist-preview/ that includes BOTH the main app (index.html) and the
// dev-only PROP CHALLENGE preview harness (preview-prop-challenge.html).
// This config is never used by `npm run build` (production) and its output
// is served only by the isolated local preview server, never deployed.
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
