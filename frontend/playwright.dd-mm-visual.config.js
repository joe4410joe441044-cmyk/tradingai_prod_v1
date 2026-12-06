import { defineConfig, devices } from "@playwright/test";

export default defineConfig({
    testDir: "./e2e",
    fullyParallel: false,
    workers: 1,
    timeout: 90_000,
    expect: { timeout: 15_000 },
    reporter: "line",
    outputDir: "/tmp/tradingai-dd-mm-visual-playwright",
    use: {
        baseURL: "http://127.0.0.1:5177",
        trace: "retain-on-failure",
        screenshot: "only-on-failure",
    },
    projects: [{
        name: "chromium",
        use: { ...devices["Desktop Chrome"], channel: "chromium" },
    }],
});
