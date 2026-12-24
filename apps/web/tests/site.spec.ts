import { AxeBuilder } from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

import { FEATURES, SOLUTIONS } from "../src/features/site/catalog";

// The public pages on the sample build. `/status` and `/legal/*` belong to the workspace for anyone who
// is signed in, as everyone is here, and are tested with it.
const PAGES = [
  "/welcome",
  "/features",
  ...FEATURES.map(({ slug }) => `/features/${slug}`),
  ...SOLUTIONS.map(({ slug }) => `/solutions/${slug}`),
  "/integrations",
  "/pricing",
  "/security",
  "/about",
  "/contact",
  "/docs",
  "/changelog",
  "/signup",
  "/no-such-page",
];

const DESKTOP = { width: 1440, height: 900 };
const PHONE = { width: 390, height: 844 };

test.use({ contextOptions: { reducedMotion: "reduce" } });

const theme = (page: Page, name: "dark" | "light") =>
  page.addInitScript((chosen) => {
    localStorage.setItem(
      "harness.preferences",
      JSON.stringify({ state: { theme: chosen }, version: 1 }),
    );
  }, name);

const open = async (page: Page, path: string) => {
  await page.goto(path);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
};

/** What sticks out to the side. The shell clips it, so the page's own width wouldn't say. */
const tooWide = (page: Page) =>
  page.evaluate(() => {
    const width = document.documentElement.clientWidth;
    const shell = document.querySelector("main")?.parentElement;
    return [...document.querySelectorAll("body *")]
      .filter((element) => {
        const box = element.getBoundingClientRect();
        if (!box.width || box.right <= width + 1) return false;
        for (let up = element.parentElement; up && up !== shell; up = up.parentElement) {
          if (getComputedStyle(up).overflowX !== "visible") return false;
        }
        return true;
      })
      .map((element) => `${element.tagName} ${element.textContent?.slice(0, 40)}`);
  });

for (const path of PAGES) {
  for (const [name, viewport, colors] of [
    ["desktop, dark", DESKTOP, "dark"],
    ["phone, light", PHONE, "light"],
  ] as const) {
    test(`${path} fits and can be read on a ${name}`, async ({ page }) => {
      await page.setViewportSize(viewport);
      await theme(page, colors);
      await open(page, path);
      expect(await tooWide(page)).toEqual([]);
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(
        violations
          .filter(({ impact }) => impact === "serious" || impact === "critical")
          .map(({ id, nodes }) => `${id}: ${nodes.map((node) => node.target).join(", ")}`),
      ).toEqual([]);
    });
  }
}

test("goes to a page from the header menu", async ({ page }) => {
  await open(page, "/welcome");
  await page.getByRole("button", { name: "Product" }).click();
  await page.getByRole("menuitem", { name: /^All features/ }).click();
  await expect(page).toHaveURL(/\/features$/);
  await page
    .getByRole("navigation", { name: "Main" })
    .getByRole("link", { name: "Pricing" })
    .click();
  await expect(page).toHaveURL(/\/pricing$/);
  await expect(page.getByRole("heading", { level: 1, name: "Pricing" })).toBeVisible();
});

test("goes to a page from the menu and the bottom bar of a phone", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await open(page, "/welcome");
  await page.getByRole("button", { name: "Open the menu" }).click();
  await page.getByRole("dialog").getByRole("link", { name: "Security" }).click();
  await expect(page).toHaveURL(/\/security$/);
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const bar = page.getByRole("navigation", { name: "Quick links" });
  await bar.getByRole("link", { name: "Docs" }).click();
  await expect(page).toHaveURL(/\/docs$/);
  await expect(bar.getByRole("link", { name: "Docs" })).toHaveAttribute("aria-current", "page");
  await bar.getByRole("link", { name: "Workspace" }).click();
  await expect(page).toHaveURL(/\/workspace/);
});

test("the order preview sends on Confirm and refuses a quantity over the limit", async ({
  page,
}) => {
  await open(page, "/welcome");
  const preview = page.getByRole("figure", { name: /Paper order, preview/ });
  const confirm = preview.getByRole("button", { name: "Confirm" });
  await preview.getByRole("button", { name: "75" }).click();
  await expect(preview).toContainText("Refused by your risk limits");
  await expect(confirm).toBeDisabled();
  await preview.getByRole("button", { name: "10" }).click();
  await expect(preview).not.toContainText("Refused");
  await confirm.click();
  await expect(preview).toContainText("Sent to the practice account");
});

test("switches between dark and light, and keeps the choice", async ({ page }) => {
  await open(page, "/welcome");
  const root = page.locator("html");
  await expect(root).toHaveClass(/dark/);
  await page.getByRole("button", { name: "Use the light theme" }).click();
  await expect(root).not.toHaveClass(/dark/);
  await page.reload();
  await expect(page.getByRole("button", { name: "Use the dark theme" })).toBeVisible();
});
