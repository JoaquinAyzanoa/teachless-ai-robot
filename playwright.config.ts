import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests/e2e",
  use: { baseURL: "http://127.0.0.1:5173" },
  webServer: {
    command: "./scripts/test-web",
    url: "http://127.0.0.1:5173/api/v1/health",
    timeout: 45_000,
    gracefulShutdown: { signal: "SIGTERM", timeout: 12_000 },
  },
});
