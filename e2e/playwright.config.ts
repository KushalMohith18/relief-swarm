import { defineConfig, devices } from "@playwright/test";

const PORT = 8766;
export default defineConfig({
  testDir: "./tests",
  workers: 1, // one shared in-memory backend: tests reset state and must not interleave
  fullyParallel: false,
  retries: 1,
  timeout: 45_000,
  expect: { timeout: 8_000 },
  reporter: [["list"], ["html", { open: "never" }]],
  use: { baseURL: `http://127.0.0.1:${PORT}`, trace: "on-first-retry", screenshot: "only-on-failure" },
  webServer: {
    command: ".venv\\Scripts\\python -m uvicorn app.main:app --port 8766",
    cwd: "..",
    url: `http://127.0.0.1:${PORT}/api/health`,
    reuseExistingServer: false,
    timeout: 60_000,
    env: {
      FORCE_SIMULATED_AI: "1",
      // Lets each test present its own X-Forwarded-For so per-client rate limits do not leak between tests.
      TRUSTED_PROXY_HOPS: "1",
      PYTHONUNBUFFERED: "1",
    },
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], viewport: { width: 1280, height: 800 } }, testIgnore: /mobile\.spec/ },
    { name: "mobile", use: { ...devices["Desktop Chrome"], viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true }, testMatch: /mobile\.spec/ },
  ],
});
