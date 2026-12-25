import { expect, type Page } from "@playwright/test";

import { buy, checkAccessibility, chooseTheme, open, showTab, signIn, test } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

const list = (page: Page) => page.getByRole("list", { name: "Watchlist" });
/** How far a section stands from the left edge of the desk, which begins beside the sidebar. */
const left = async (page: Page, name: string) => {
  const edge = await page.getByRole("main").boundingBox();
  const section = await page.getByRole("region", { name }).boundingBox();
  return edge && section ? section.x - edge.x : null;
};
const saved = (page: Page) =>
  page.waitForResponse(
    (answer) =>
      answer.url().endsWith("/preferences/workspace") &&
      answer.request().method() === "POST" &&
      answer.ok(),
  );

async function newList(page: Page, name: string) {
  await page.getByRole("button", { name: /^Watchlist: / }).click();
  await page.getByRole("menuitem", { name: "New watchlist" }).click();
  await page.getByRole("dialog").getByLabel("Name").fill(name);
  await page.getByRole("dialog").getByRole("button", { name: "Add" }).click();
  await expect(page.getByText("Your watchlist is empty")).toBeVisible();
}

test("a watchlist, a saved screen and the sections follow a person to another computer", async ({
  page,
  browser,
  stack,
}) => {
  await open(page);
  await newList(page, "Software");
  await page.getByRole("combobox", { name: /Add a symbol/ }).fill("NIMBRASK");
  // The matches come from the server.
  await expect(page.getByRole("option", { name: /^NIMBRASK NSE/ })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(list(page).getByRole("listitem")).toHaveCount(1);
  await expect(page).toHaveURL(/list=Software/);

  // The ticket goes from the right to a place above the movers.
  await page.locator('[data-grip="trade"]').hover();
  await page.mouse.down();
  const movers = await page.getByRole("region", { name: "Movers" }).boundingBox();
  if (!movers) throw new Error("No movers on the screen");
  await page.mouse.move(movers.x + 80, movers.y + 30, { steps: 6 });
  await expect(page.locator('[data-drop="Above Movers and sectors"]')).toBeVisible();
  await page.mouse.move(movers.x + 80, movers.y + 40, { steps: 2 });
  await page.mouse.up();
  await expect.poll(() => left(page, "Trade")).toBe(0);

  await showTab(page, "Screener");
  await page.getByRole("button", { name: "Above SMA 50" }).click();
  await page.getByRole("button", { name: "Saved screens" }).click();
  await page.getByLabel("Save the filters shown now as").fill("Strong");
  const kept = saved(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await kept;
  await checkAccessibility(page);

  const other = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await other.addInitScript(() => localStorage.setItem("harness.setup-skipped", "yes"));
  const second = await other.newPage();
  await second.goto(stack.url);
  await signIn(second);
  await second.getByRole("button", { name: /^Watchlist: Main/ }).click();
  await second.getByRole("menuitemradio", { name: /^Software/ }).click();
  await expect(list(second).getByRole("button", { name: /^NIMBRASK/ })).toBeVisible();
  await expect.poll(() => left(second, "Trade")).toBe(0);
  await showTab(second, "Screener");
  await second.getByRole("button", { name: "Saved screens" }).click();
  await second.getByRole("button", { name: "Strong", exact: true }).click();
  await expect(second.getByRole("button", { name: "Above SMA 50" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await other.close();
});

for (const theme of ["dark", "light"] as const) {
  test(`changes a waiting order, sorts what is held and chooses columns, ${theme}`, async ({
    page,
    stack,
  }) => {
    await chooseTheme(page, theme);
    await open(page);
    await buy(page, 4);
    await showTab(page, "Orders");
    await page.getByRole("button", { name: /^Change Buy 4/ }).click();
    const form = page.getByRole("dialog", { name: /^Change Buy 4/ });
    await form.getByRole("textbox", { name: /Quantity/ }).fill("6");
    await checkAccessibility(page);
    await form.getByRole("button", { name: "Change order" }).click();
    await expect(form).toBeHidden();
    await expect(page.getByRole("button", { name: /^Change Buy 6/ })).toBeVisible();
    await expect(page.getByRole("radio", { name: "Waiting 1" })).toBeVisible();

    await stack.command("next-session");
    await page.reload();
    await showTab(page, "Positions");
    const holdings = page.getByRole("tabpanel", { name: "Positions" });
    await expect(holdings.getByRole("row", { name: /ZELQORA/ })).toBeVisible();
    await holdings.getByRole("button", { name: "P&L" }).click();
    await expect(page).toHaveURL(/holdings_sort=pnl/);
    await holdings.getByRole("button", { name: "Choose columns" }).click();
    await page.getByRole("menuitemcheckbox", { name: "Day %" }).click();
    await page.keyboard.press("Escape");
    await expect(holdings.getByRole("columnheader", { name: "Day %" })).toBeVisible();
    await checkAccessibility(page);
    await page.screenshot({ path: `test-results/holdings-${theme}.png` });
  });
}
