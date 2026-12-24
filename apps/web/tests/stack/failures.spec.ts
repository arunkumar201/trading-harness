import { expect, type Page } from "@playwright/test";

import { banner, buy, open, say, showTab, signIn, test } from "./fixtures";

/** Moves the page's clock on until its next poll has had its effect. */
const after = (page: Page, check: () => Promise<void>) =>
  expect(async () => {
    await page.clock.fastForward("01:05");
    await check();
  }).toPass({ timeout: 30_000 });

test("says that prices are offline when the feed stops, and recovers", async ({ page }) => {
  await page.clock.install();
  await open(page);
  const feed = /\/api\/v1\/market\/(bars|quotes|stream)/;
  await page.route(feed, (route) => route.abort());
  await after(page, () => expect(banner(page)).toContainText("Prices offline", { timeout: 1000 }));
  // Only the feed is gone: orders still go through.
  await buy(page, 1);
  const orders = await showTab(page, "Orders");
  await expect(orders.getByRole("row", { name: /ZELQORA.*Buy/ })).toContainText("Waiting");
  await page.unroute(feed);
  await after(page, () => expect(banner(page)).toContainText("Prices delayed", { timeout: 1000 }));
});

test("claims no order and no fresh price while the backend is down", async ({ page, stack }) => {
  await page.clock.install();
  await open(page);
  const ticket = page.getByRole("region", { name: "Trade" });
  await ticket.getByRole("textbox", { name: /Quantity/ }).fill("2");
  await ticket.getByRole("button", { name: "Review order" }).click();
  await stack.stop();
  await ticket.getByRole("button", { name: /^Buy 2 / }).click();
  await expect(ticket.getByRole("alert")).toContainText("No clear answer");
  await say(page, "/portfolio");
  await expect(page.getByRole("tabpanel", { name: "Chat" }).getByRole("log")).toContainText(
    "The server isn't answering",
  );
  await after(page, () => expect(banner(page)).toContainText("Prices offline", { timeout: 1000 }));
});

test("asks to sign in again when the session expires", async ({ page, stack }) => {
  await open(page);
  await stack.command("expire");
  await page.getByRole("tab", { name: "Backtests" }).click();
  await expect(page.getByRole("heading", { name: "Sign in to the workspace" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Account figures" })).toHaveCount(0);
  await signIn(page);
  await expect(page.getByRole("region", { name: "Account figures" })).toBeVisible();
});

test("stops trading, refuses orders and allows them again only when asked", async ({ page }) => {
  await open(page);
  await expect(banner(page)).toContainText("Trading: Active");
  // One press stops it. The question comes afterwards, and only asks for the reason.
  await page.getByRole("button", { name: "Stop trading" }).click();
  const why = page.getByRole("dialog", { name: "Trading is stopped. Why?" });
  await why.getByRole("button", { name: "Prices look wrong" }).click();
  await expect(why).toBeHidden();
  await expect(banner(page)).toContainText("Halted. Prices look wrong");
  await page.reload();
  await expect(banner(page)).toContainText("Halted. Prices look wrong");
  await expect(page.getByRole("button", { name: "Review order" })).toBeDisabled();

  // The screen is not the only guard: the backend refuses the same order sent straight to it.
  const answer = await page.request.post("/api/v1/paper/orders", {
    headers: { Origin: new URL(page.url()).origin },
    data: {
      symbol: "ZELQORA",
      side: "BUY",
      quantity: 1,
      order_type: "MARKET",
      client_order_id: "e2e-while-stopped",
    },
  });
  expect(await answer.json()).toMatchObject({ status: "REJECTED" });

  await page.getByRole("button", { name: "Allow trading again" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Allow trading again" }).click();
  await expect(banner(page)).toContainText("Trading: Active");
  await expect(page.getByRole("button", { name: "Review order" })).toBeEnabled();
});
