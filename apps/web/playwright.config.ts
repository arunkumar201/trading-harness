import { defineConfig } from "@playwright/test";

const executablePath = process.env.CHROMIUM_PATH;
const port = process.env.E2E_PORT ?? "3100";
const url = `http://localhost:${port}`;

/**
 * Sets of tests on production builds and sample data, with no key: `sample` is the web app alone, and
 * `stack` is the web app served by the real backend, which needs scripts/setup.sh. `speed` is one
 * measurement on the same backend: `playwright test --project speed --no-deps` runs it alone.
 */
export default defineConfig({
  testDir: "./tests",
  globalSetup: "./tests/stack/build.ts",
  projects: [
    { name: "sample", testMatch: ["workspace.spec.ts", "site.spec.ts"] },
    // Each test starts a backend of its own, which is slow on a busy machine.
    { name: "stack", testMatch: "stack/*.spec.ts", timeout: 90_000 },
    // After the others, so that they don't share the processors with it.
    {
      name: "speed",
      testMatch: "speed/*.spec.ts",
      timeout: 120_000,
      dependencies: ["sample", "stack"],
    },
  ],
  timeout: 30_000,
  expect: { timeout: 15_000 },
  fullyParallel: true,
  workers: 2,
  reporter: "list",
  use: {
    baseURL: url,
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    launchOptions: executablePath ? { executablePath, args: ["--no-sandbox"] } : {},
  },
  webServer: {
    command: `pnpm build && pnpm preview --port ${port}`,
    url,
    env: { VITE_DATA_SOURCE: "sample" },
    // Never test a server that something else started: it could be another build.
    reuseExistingServer: false,
  },
});
