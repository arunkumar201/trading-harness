import { defineConfig } from "@playwright/test";

const executablePath = process.env.CHROMIUM_PATH;

/** Runs against the production build on sample data. No backend or key is needed. */
export default defineConfig({
  testDir: "./tests",
  timeout: 30_000,
  fullyParallel: true,
  workers: 2,
  reporter: "list",
  use: {
    baseURL: "http://localhost:3100",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    launchOptions: executablePath ? { executablePath, args: ["--no-sandbox"] } : {},
  },
  webServer: {
    command: "pnpm build && pnpm preview",
    url: "http://localhost:3100",
    env: { VITE_DATA_SOURCE: "sample" },
    reuseExistingServer: !process.env.CI,
  },
});
