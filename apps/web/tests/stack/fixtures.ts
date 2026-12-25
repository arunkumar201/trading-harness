import { AxeBuilder } from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";
import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir } from "node:fs/promises";
import { createServer } from "node:net";
import { resolve } from "node:path";

export const PASSWORD = "browser-test-password";

// Playwright runs from apps/web, and uv keeps one environment at the root.
const PYTHON = resolve("../../.venv/bin/python");

export interface Stack {
  url: string;
  /** See server.py for the commands. */
  command: (name: "next-session" | "expire" | "idle") => Promise<void>;
  stop: () => Promise<void>;
}

const freePort = () =>
  new Promise<number>((done) => {
    const probe = createServer().listen(0, "127.0.0.1", () => {
      const address = probe.address();
      probe.close(() => done(typeof address === "object" && address ? address.port : 0));
    });
  });

/** A backend of its own for each test: its own port, database and so paper account. */
export const test = base.extend<{
  stack: Stack;
  liveTicks: number;
  /** More environment variables for the backend. */
  settings: Record<string, string>;
}>({
  /** Simulated live prices, in ticks a second over all stocks. Without them this is a closed market. */
  liveTicks: [0, { option: true }],
  settings: [{}, { option: true }],
  // The question to make the first admin has tests of its own, in auth.spec.ts.
  page: async ({ page }, provide) => {
    await page.addInitScript(() => localStorage.setItem("harness.setup-skipped", "yes"));
    await provide(page);
  },
  stack: async ({ liveTicks, settings }, provide, testInfo) => {
    if (!existsSync(PYTHON)) throw new Error("No Python environment. Run scripts/setup.sh first.");
    const folder = testInfo.outputPath();
    await mkdir(folder, { recursive: true });
    const port = await freePort();
    // Run from an empty folder with a bare environment, so that no .env and no key is read.
    const server = spawn(
      PYTHON,
      [resolve("tests/stack/server.py"), String(port), resolve(folder, "harness.db")],
      {
        cwd: folder,
        // A process group of its own, so that its backtest workers can be stopped with it.
        detached: true,
        env: {
          PATH: process.env.PATH,
          HARNESS_PASSWORD: PASSWORD,
          WEB_DIST_DIR: resolve("node_modules/.e2e-stack"),
          // So that the next session's close is served as soon as a test asks for it.
          MARKET_CACHE_SECONDS: "0",
          // Each test would pay to start it, so only those that need live prices ask for it.
          LIVE_SAMPLE_TICKS_PER_SECOND: String(liveTicks),
          BACKTEST_WORKERS: "1",
          ...settings,
        },
      },
    );
    let log = "";
    server.stdout.on("data", (chunk) => (log += chunk));
    server.stderr.on("data", (chunk) => (log += chunk));
    const exited = new Promise<void>((done) => server.once("exit", () => done()));
    const stop = async () => {
      try {
        if (server.pid) process.kill(-server.pid, "SIGKILL");
      } catch {
        // The test stopped it already.
      }
      await exited;
    };
    const url = `http://127.0.0.1:${port}`;
    try {
      await expect
        .poll(
          () =>
            fetch(`${url}/readyz`).then(
              (answer) => answer.ok,
              () => false,
            ),
          // Making the history of hundreds of stocks takes a while.
          { message: "the backend starts", timeout: settings.STOCKS ? 90_000 : 20_000 },
        )
        .toBe(true);
      await provide({
        url,
        stop,
        command: async (name) => {
          const seen = log.length;
          server.stdin.write(`${name}\n`);
          await expect.poll(() => log.slice(seen)).toContain(`done ${name}`);
        },
      });
    } finally {
      await stop();
      if (testInfo.status !== testInfo.expectedStatus) {
        await testInfo.attach("backend.log", { body: log, contentType: "text/plain" });
      }
    }
  },
  baseURL: async ({ stack }, provide) => provide(stack.url),
});

export const banner = (page: Page) => page.getByRole("banner");

/** As the owner, or as someone with an account. Navigates from the landing page if needed. */
export async function signIn(page: Page, name = "", password = PASSWORD) {
  const passwordField = page.getByLabel("Password");
  const signInLink = page.getByRole("link", { name: "Sign in", exact: true }).first();
  // The page may not be drawn yet, so wait for one of the two before choosing.
  await expect(passwordField.or(signInLink).first()).toBeVisible();
  if (!(await passwordField.isVisible())) await signInLink.click();
  await page.getByLabel("Name").fill(name);
  await passwordField.fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
}

/** Signs in and waits for the prices and the chart. */
export async function open(page: Page) {
  await page.goto("/");
  await signIn(page);
  await expect(banner(page)).toContainText("Prices delayed");
  await expect(page.locator("canvas").first()).toBeVisible();
}

export async function say(page: Page, message: string) {
  const chat = await showTab(page, "Chat");
  const box = chat.getByRole("combobox").or(chat.getByRole("textbox")).first();
  await box.fill(message);
  await box.press("Escape");
  await box.press("Enter");
}

export async function buy(page: Page, quantity: number) {
  const ticket = page.getByRole("region", { name: "Trade" });
  await ticket.getByRole("textbox", { name: /Quantity/ }).fill(String(quantity));
  await ticket.getByRole("button", { name: "Review order" }).click();
  await ticket.getByRole("button", { name: new RegExp(`^Buy ${quantity} `) }).click();
}

export async function showTab(page: Page, name: string) {
  const tab = page.getByRole("tab", { name });
  const more = page.getByRole("button", { name: "More", exact: true });
  // Both come with the workspace, which may still be loading.
  await expect(tab.or(more).first()).toBeVisible();
  if (await tab.count()) {
    await tab.click();
  } else {
    // The tabs that are not for every day: in a menu, or on a phone in a place of their own.
    await more.click();
    await page.getByRole("menuitem", { name }).or(tab).click();
  }
  const panel = page.getByRole("tabpanel", { name });
  await expect(panel).toBeVisible();
  return panel;
}

/** Dark is the usual theme, whatever the device says. So a test of the other one chooses it. */
export const chooseTheme = (page: Page, theme: "dark" | "light") =>
  page.addInitScript((value) => {
    const kept = JSON.stringify({ state: { theme: value }, version: 1 });
    if (!localStorage.getItem("harness.preferences")) {
      localStorage.setItem("harness.preferences", kept);
    }
  }, theme);

export async function checkAccessibility(page: Page) {
  await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes[0]?.html])).toEqual([]);
}
