import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Isolated UI preview: deliberately no /api proxy. Any mutating request stays on
// the preview origin and fails closed instead of reaching Production.
export default defineConfig({
    plugins: [react()],
    server: {
        host: "127.0.0.1",
        port: 5176,
        strictPort: true,
    },
});
