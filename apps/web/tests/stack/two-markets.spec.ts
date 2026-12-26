import { expect, type Page } from "@playwright/test";

import { banner, checkAccessibility, open, showTab, test } from "./fixtures";

/** The server has the made-up US market. Each company still has India alone until an admin asks. */
const SERVER = { US_SAMPLE_MARKET: "true" };

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

const picker = (page: Page) =>
  banner(page)
    .first()
    .getByRole("button", { name: /^Market:/ });
const ticket = (page: Page) => page.getByRole("region", { name: "Trade" });
const menuIsGone = (page: Page) => expect(page.getByRole("menu")).toHaveCount(0);

/** As an admin does it, on the page of the company's market. */
async function switchOn(page: Page) {
  await page.goto("/account/market");
  await page.getByRole("button", { name: "Switch US shares on" }).click();
  await expect(page.getByText(/^US shares are on\./)).toBeVisible();
}

test.describe("with India alone", () => {
  test.use({ settings: SERVER });

  test("there is no market to pick, and no word on dollars or opening hours", async ({ page }) => {
    await open(page);
    await expect(ticket(page).getByRole("button", { name: "Review order" })).toBeEnabled();
    await expect(picker(page)).toHaveCount(0);
    await expect(page).not.toHaveURL(/market=/);
    await expect(page.locator("body")).not.toContainText(/Open until|Market closed|\$|NYSE/);
    await ticket(page).getByRole("button", { name: "Review order" }).click();
    await expect(ticket(page)).not.toContainText("Paid in");
  });
});

test.describe("on Thanksgiving, with India open", () => {
  test.use({ settings: { ...SERVER, NOW: "2026-11-26T11:00" } });

  test("the screen names the holiday, and the market is picked by keyboard", async ({ page }) => {
    await open(page);
    await switchOn(page);
    await checkAccessibility(page);
    await page.goto("/workspace");
    await expect(picker(page)).toContainText("India, Open");
    await expect(ticket(page)).toContainText("NSE: Open until 26 Nov, 15:30 IST");

    await picker(page).focus();
    await page.keyboard.press("Enter");
    const us = page.getByRole("menuitemradio", { name: /^United States/ });
    await expect(us).toContainText("Market closed, Thanksgiving Day");
    await expect(page.getByRole("menuitemradio", { name: /^India/ })).toContainText("Open until");
    await page.keyboard.press("ArrowDown");
    await expect(us).toBeFocused();
    await page.keyboard.press("Enter");
    await menuIsGone(page);
    await expect(page).toHaveURL(/market=US/);
    await expect(picker(page)).toContainText("United States, Market closed, Thanksgiving Day");
    await expect(ticket(page)).toContainText("NYSE: Market closed, Thanksgiving Day.");
    await checkAccessibility(page);

    // A link keeps the market, and Back returns to the other one.
    await page.reload();
    await expect(picker(page)).toContainText("United States");
    await page.goBack();
    await expect(picker(page)).toContainText("India");
    await expect(page).not.toHaveURL(/market=/);

    await banner(page)
      .first()
      .getByRole("button", { name: /Prices delayed/ })
      .click();
    const markets = page.getByRole("list", { name: "Markets" }).getByRole("listitem");
    await expect(markets.filter({ hasText: "NSE" })).toContainText("Open until");
    await expect(markets.filter({ hasText: "NYSE" })).toContainText("Thanksgiving Day");
  });

  test("a phone has it under More actions, and nothing is wider than the screen", async ({
    page,
  }) => {
    await open(page);
    await switchOn(page);
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/workspace?panel=trade");
    await expect(page.getByText(/^NSE: Open until/)).toBeVisible();
    await expect(picker(page)).toBeHidden();
    await page.getByRole("button", { name: "More actions" }).click();
    await page.getByRole("menuitemradio", { name: /^United States/ }).click();
    await menuIsGone(page);
    await expect(page.getByText(/^NYSE: Market closed, Thanksgiving Day/)).toBeVisible();
    for (const panel of ["trade", "positions", "watchlist"]) {
      await page.goto(`/workspace?panel=${panel}&market=US`);
      await expect(
        banner(page).first().getByRole("button", { name: "Stop trading" }),
      ).toBeVisible();
      await checkAccessibility(page);
      const extra = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(extra, panel).toBe(0);
    }
  });
});

test.describe("on a day when both trade", () => {
  test.use({ settings: SERVER });

  test("a US share is found, bought in dollars, and held beside an Indian one", async ({
    page,
    stack,
  }) => {
    await open(page);
    await switchOn(page);
    await page.goto("/workspace");
    await page.getByRole("combobox", { name: "Add a symbol to the watchlist" }).fill("harbylux");
    const match = page.getByRole("option", { name: /HARBYLUX NYSE/ });
    await match.click();
    await expect(match).toHaveCount(0);
    const row = page.getByRole("tabpanel", { name: "Watchlist" }).getByRole("button", {
      name: /^HARBYLUX NYSE/,
    });
    await expect(row).toContainText(/\$\d/);
    await row.click();

    const form = ticket(page);
    await form.getByRole("textbox", { name: /Quantity/ }).fill("10");
    await expect(form).toContainText(/\$[\d,.]+ ≈ ₹/);
    await form.getByRole("button", { name: "Review order" }).click();
    await expect(form.getByRole("region", { name: "Review paper order" })).toContainText(
      "US Dollar (USD)",
    );
    await form.getByRole("button", { name: /^About ₹/ }).click();
    await expect(page.getByRole("dialog", { name: "Exchange rate" })).toContainText("$1.00 is ₹");
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await form.getByRole("button", { name: /^Buy 10 HARBYLUX NYSE/ }).click();
    await expect(form).toContainText("Waiting: Buy 10 HARBYLUX NYSE");

    await stack.command("next-session");
    await page.reload();
    const orders = await showTab(page, "Orders");
    const order = orders.getByRole("row", { name: /HARBYLUX NYSE/ });
    await expect(order).toContainText("Filled");
    await expect(order).toContainText("$");
    await expect(order).not.toContainText("₹");
    const positions = await showTab(page, "Positions");
    const held = positions.getByRole("row", { name: /HARBYLUX NYSE/ });
    await expect(held).toContainText("$");
    await expect(held).not.toContainText("₹");
    await expect(page.getByRole("region", { name: "Account figures" })).toContainText(
      /₹[\d,]+ \+ \$[\d,]+ ≈ ₹[\d,]+/,
    );
    await checkAccessibility(page);

    // Switched off again, what is held stays, and there is no market to pick.
    await page.goto("/account/market");
    await page.getByRole("button", { name: "Switch US shares off" }).click();
    await expect(page.getByText("US shares are off.")).toBeVisible();
    await page.goto("/workspace");
    await expect(ticket(page).getByRole("button", { name: "Review order" })).toBeEnabled();
    await expect(picker(page)).toHaveCount(0);
  });
});
