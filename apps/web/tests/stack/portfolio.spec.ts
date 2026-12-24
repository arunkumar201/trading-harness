import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

import { banner, buy, checkAccessibility, open, showTab, signIn, test } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

const ticket = (page: Page) => page.getByRole("region", { name: "Trade" });
const view = (page: Page, name: string) =>
  page.getByRole("tabpanel", { name: "Positions" }).getByRole("radio", { name });
const figure = (page: Page, name: string) =>
  banner(page).locator("dl > div").filter({ hasText: name });

/** As the web app does it: the session's cookie, and the page's own origin. */
const post = (page: Page, path: string, data: object) =>
  page.request.post(path, { data, headers: { Origin: new URL(page.url()).origin } });

/** The top bar has no heading on a phone, so the page has none of the first level. That is its job. */
async function checkOnPhone(page: Page) {
  await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
  const { violations } = await new AxeBuilder({ page })
    .disableRules(["page-has-heading-one"])
    .analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes[0]?.html])).toEqual([]);
}

const rupees = (text: string | null) => Number((text ?? "").replaceAll(/[^\d.-]/g, ""));

test("day's profit: says why there is none on the first day, then counts from the last close", async ({
  page,
  stack,
}) => {
  await open(page);
  await expect(figure(page, "Day P&L")).toContainText("–");
  await expect(figure(page, "Day P&L")).toHaveAttribute(
    "title",
    "Starts after the first full session.",
  );
  await buy(page, 100);
  await expect(ticket(page)).toContainText("Waiting: Buy 100");
  await stack.command("next-session");
  await stack.command("next-session");
  await page.reload();
  await expect(figure(page, "Day P&L")).toContainText("₹");

  const [account, performance] = await Promise.all(
    ["account", "performance"].map(async (name) =>
      (await page.request.get(`/api/v1/paper/${name}`)).json(),
    ),
  );
  expect(performance.points.length).toBeGreaterThan(2);
  const day = Number(account.equity) - Number(performance.points.at(-2).equity);
  expect(day).not.toBe(0);
  const shown = await figure(page, "Day P&L").locator("dd span").first().textContent();
  expect(rupees((shown ?? "").split(" ")[0] ?? "")).toBeCloseTo(day, 2);
});

test("portfolio: opens each view, keeps it in the address and goes back", async ({
  page,
  stack,
}) => {
  await open(page);
  await buy(page, 4);
  await expect(ticket(page)).toContainText("Waiting: Buy 4");
  await stack.command("next-session");
  await page.reload();
  await expect(page.getByRole("row", { name: /ZELQORA/ })).toBeVisible();
  await checkAccessibility(page);
  await view(page, "Performance").click();
  await expect(
    page.getByRole("figure", { name: "Value of the paper account over time" }),
  ).toBeVisible();
  await expect(page).toHaveURL(/portfolio=performance/);
  await checkAccessibility(page);
  await view(page, "Limits").click();
  await expect(page.getByRole("meter", { name: "Loss this session" })).toBeVisible();
  await checkAccessibility(page);
  await page.reload();
  await expect(page.getByRole("meter", { name: "Loss this session" })).toBeVisible();
  await page.goBack();
  await expect(view(page, "Performance")).toBeChecked();
});

test("review: shows the limits before and after, and places only on its own button", async ({
  page,
}) => {
  await open(page);
  await ticket(page)
    .getByRole("textbox", { name: /Quantity/ })
    .fill("30");
  await ticket(page).getByRole("button", { name: "Review order" }).click();
  const review = page.getByRole("region", { name: "Review paper order" });
  await expect(review.getByRole("row", { name: /ZELQORA, of equity/ })).toContainText("25%");
  await expect(review.getByRole("row", { name: /All stocks, of equity/ })).toBeVisible();
  await expect(review.getByRole("row", { name: /Stocks held/ })).toBeInViewport();
  await checkAccessibility(page);
  const orders = async () =>
    (await (await page.request.get("/api/v1/paper/orders")).json()).orders.length;
  expect(await orders()).toBe(0);
  await review.getByRole("button", { name: "Buy 30 ZELQORA" }).click();
  await expect(ticket(page)).toContainText("Waiting: Buy 30 ZELQORA");
  expect(await orders()).toBe(1);
  // It has no price of its own, so the chart says it in words.
  await expect(
    page.getByRole("region", { name: "Chart" }).getByRole("list", { name: "Paper account" }),
  ).toContainText("Buy 30 waits, at market");
});

test("only sells: cancels the waiting buy, turns Buy off and lets a sell go", async ({
  page,
  stack,
}) => {
  await open(page);
  await buy(page, 10);
  await expect(ticket(page)).toContainText("Waiting: Buy 10");
  await stack.command("next-session");
  await stack.command("next-session");
  await page.reload();
  await buy(page, 3);
  await expect(ticket(page)).toContainText("Waiting: Buy 3");

  await view(page, "Limits").click();
  await page.getByRole("button", { name: "Allow only sells" }).click();
  const question = page.getByRole("alertdialog", { name: "Allow only sells?" });
  await question.getByRole("button", { name: "Allow only sells" }).click();
  await expect(banner(page)).toContainText("Reducing only");
  await page.reload();
  await expect(ticket(page)).toContainText("Only sells go through");
  await expect(ticket(page).getByRole("radio", { name: "Buy" })).toBeDisabled();
  await expect(ticket(page).getByRole("radio", { name: "Sell", exact: true })).toBeChecked();
  await checkAccessibility(page);
  // Every button of the bar is whole.
  for (const button of await banner(page).getByRole("button").all()) {
    const box = await button.boundingBox();
    if (box) expect(box.x + box.width).toBeLessThanOrEqual(1440);
  }
  await ticket(page)
    .getByRole("textbox", { name: /Quantity/ })
    .fill("5");
  await ticket(page).getByRole("button", { name: "Review order" }).click();
  await ticket(page)
    .getByRole("button", { name: /^Sell 5 ZELQORA/ })
    .click();
  await expect(ticket(page)).toContainText("Waiting: Sell 5 ZELQORA");
  // The page can't be used to get around it: the backend refuses a buy as well.
  const refused = await post(page, "/api/v1/paper/orders", {
    symbol: "ZELQORA",
    side: "BUY",
    quantity: 1,
    order_type: "MARKET",
    price: null,
    trigger_price: null,
    client_order_id: "around-the-page",
  });
  expect(await refused.json()).toMatchObject({ status: "REJECTED" });
  const orders = await showTab(page, "Orders");
  await expect(orders.getByRole("row", { name: /Buy.*only sells are allowed now/ })).toBeVisible();
});

test("orders: goes back past the ones that the account carries", async ({ page }) => {
  test.setTimeout(120_000);
  await open(page);
  const COUNT = 130;
  for (let i = 0; i < COUNT; i++) {
    // Nothing is held, so each of these is refused, and a refused order is a part of the history.
    const answer = await post(page, "/api/v1/paper/orders", {
      symbol: "ZELQORA",
      side: "SELL",
      quantity: i + 1,
      order_type: "MARKET",
      price: null,
      trigger_price: null,
      client_order_id: `history-${i}`,
    });
    expect(answer.ok()).toBe(true);
  }
  await page.reload();
  const orders = await showTab(page, "Orders");
  await expect(orders.getByRole("radio", { name: "All 100+" })).toBeVisible();
  await checkAccessibility(page);
  await orders.getByRole("button", { name: "Show older orders" }).click();
  await expect(orders.getByRole("radio", { name: `All ${COUNT}`, exact: true })).toBeVisible();
  await expect(orders.getByRole("table")).toHaveAttribute("aria-rowcount", `${COUNT + 1}`);
  await expect(orders.getByRole("button", { name: "Show older orders" })).toHaveCount(0);
  await orders.getByRole("radio", { name: "Waiting 0" }).click();
  await expect(orders).toContainText("No orders are waiting");
  await expect(page).toHaveURL(/orders=waiting/);
  await checkAccessibility(page);
});

test("a viewer sees the whole account and can change nothing", async ({ page, browser }) => {
  await open(page);
  await buy(page, 2);
  await expect(ticket(page)).toContainText("Waiting: Buy 2");
  // The first user has to be an admin.
  const admin = { name: "asha", password: "an-admin-password-1", role: "admin" };
  expect((await post(page, "/api/v1/users", admin)).status()).toBe(201);
  const viewer = { name: "vera", password: "a-viewer-password-1" };
  expect((await post(page, "/api/v1/users", { ...viewer, role: "viewer" })).status()).toBe(201);

  const context = await browser.newContext({ baseURL: new URL(page.url()).origin });
  const other = await context.newPage();
  await other.goto("/");
  const session = await other.request.post("/api/v1/session", {
    data: viewer,
    headers: { Origin: new URL(other.url()).origin },
  });
  expect(session.status()).toBe(204);
  await other.goto("/?portfolio=limits");
  await expect(other.getByRole("meter", { name: "Loss this session" })).toBeVisible();
  await expect(figure(other, "Equity")).toContainText("₹10,00,000");
  await expect(other.getByRole("button", { name: "Allow only sells" })).toBeDisabled();
  await expect(other.getByRole("button", { name: "Stop trading" })).toHaveAttribute(
    "aria-disabled",
    "true",
  );
  await expect(ticket(other).getByRole("button", { name: "Review order" })).toBeDisabled();
  const orders = await showTab(other, "Orders");
  await expect(orders.getByRole("row", { name: /ZELQORA.*Waiting/ })).toBeVisible();
  await expect(orders.getByRole("button", { name: /^Cancel/ })).toHaveCount(0);
  await checkAccessibility(other);
  await context.close();
});

for (const theme of ["dark", "light"] as const) {
  test(`phone: fits every screen of the account, ${theme}`, async ({ page, stack }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
    await page.goto("/?panel=trade");
    await signIn(page);
    await page.getByRole("textbox", { name: /Quantity/ }).fill("5");
    await page.getByRole("button", { name: "Review order" }).click();
    await expect(page.getByRole("row", { name: /ZELQORA, of equity/ })).toBeInViewport();
    await checkOnPhone(page);
    await page.getByRole("button", { name: /^Buy 5 ZELQORA/ }).click();
    await expect(page.getByText("Waiting: Buy 5 ZELQORA")).toBeVisible();
    await stack.command("next-session");
    await post(page, "/api/v1/paper/trading-state", { state: "REDUCING", reason: "Careful" });
    for (const address of [
      "panel=positions",
      "panel=positions&portfolio=performance",
      "panel=positions&portfolio=limits",
      "panel=orders",
      "panel=chart",
      "panel=trade",
    ]) {
      await page.goto(`/?${address}`);
      await expect(banner(page).getByRole("button", { name: "Allow trading again" })).toBeVisible();
      await checkOnPhone(page);
      const right = await banner(page)
        .getByRole("button", { name: "Allow trading again" })
        .evaluate((button) => button.getBoundingClientRect().right);
      expect(right, address).toBeLessThanOrEqual(390);
      const extra = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(extra, address).toBe(0);
    }
    await page.goto("/?panel=positions");
    await expect(page.getByLabel("Account summary").getByText("Exposure")).toBeVisible();
  });
}
