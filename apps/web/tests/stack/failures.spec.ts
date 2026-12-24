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

test.describe("while only the core process is down", () => {
  // Orders go to a core that refuses the connection. The API, its reads and the prices go on.
  test.use({
    settings: {
      CORE_URL: "http://127.0.0.1:1",
      CORE_SECRET: "browser-test-core-secret-of-32-chars",
    },
  });

  const REASON = "Trading can't be reached, so nothing was changed.";

  test("shows the account, says that no order was placed and lists none", async ({ page }) => {
    await open(page);
    await expect(banner(page)).toContainText("Trading: Active");
    await expect(page.getByRole("region", { name: "Account figures" })).toContainText("₹");

    await buy(page, 2);
    const ticket = page.getByRole("region", { name: "Trade" });
    await expect(ticket.getByRole("alert")).toContainText("Not placed: Buy 2 ZELQORA");
    await expect(ticket.getByRole("alert")).toContainText(REASON);
    // Nothing is in doubt here, unlike when the whole backend is gone.
    await expect(ticket).not.toContainText("may have gone through");

    await say(page, "/buy ZELQORA 3");
    const draft = page.getByRole("group", { name: "Paper order: Buy 3 ZELQORA" });
    await draft.getByRole("button", { name: /^Confirm/ }).click();
    await expect(draft).toContainText(`Not placed. ${REASON}`);
    await expect(draft).not.toContainText(/Waiting|Filled/);
    await expect(draft.getByRole("button", { name: /^Confirm/ })).toBeEnabled();

    for (const reload of [false, true]) {
      if (reload) await page.reload();
      await expect(await showTab(page, "Orders")).toContainText("No orders yet");
      await expect(await showTab(page, "Positions")).toContainText("You hold no shares");
    }
    const { orders } = await (await page.request.get("/api/v1/paper/orders")).json();
    expect(orders).toEqual([]);
  });

  test("never claims that trading stopped", async ({ page }) => {
    await open(page);
    await page.getByRole("button", { name: "Stop trading" }).click();
    const warning = page.getByRole("alertdialog", { name: "Trading may not be stopped" });
    await expect(warning.getByRole("alert")).toContainText(REASON);
    await warning.getByRole("button", { name: "Go back" }).click();
    await expect(banner(page)).toContainText("Trading: Active");
    await expect(banner(page)).not.toContainText("Halted");
  });
});
