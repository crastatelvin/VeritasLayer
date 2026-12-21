import { defineConfig, devices } from "@playwright/test";

/**
 * E2E runs against the real API + local Postgres + Vite dev server.
 *
 * Prerequisites: `make db && make migrate && make db-roles` (Postgres on 55432).
 * Playwright starts both servers unless they are already running.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: "http://127.0.0.1:5173",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "bash -c 'cd ../.. && uv run uvicorn veritas_api.main:app --host 127.0.0.1 --port 8000'",
      url: "http://127.0.0.1:8000/healthz",
      reuseExistingServer: true,
      timeout: 60_000,
    },
    {
      command: "npm run dev -- --host 127.0.0.1 --port 5173",
      url: "http://127.0.0.1:5173",
      reuseExistingServer: true,
      timeout: 60_000,
    },
  ],
});
