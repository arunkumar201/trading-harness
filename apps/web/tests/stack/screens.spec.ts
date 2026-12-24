import { expect } from "@playwright/test";

import { buy, checkAccessibility, open, say, showTab, signIn, test } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("sign-in: refuses a wrong password and opens with the right one", async ({ page }) => {
  await page.goto("/");
  await checkAccessibility(page);
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert")).toContainText("wasn't accepted");
  await signIn(page);
  await expect(page.getByRole("region", { name: "Account figures" })).toContainText("Sample");
});

test("sign-in: opens the address that was asked for", async ({ page }) => {
  await page.goto("/?symbol=NIMBRASK&interval=1w&dock=news&news=announcements&news_stocks=one");
  await signIn(page);
  const heading = page.getByRole("region", { name: "Chart" }).getByRole("heading");
  await expect(heading).toContainText("NIMBRASK");
  await expect(page.getByRole("region", { name: "Announcements by NIMBRASK" })).toBeVisible();
  await page.reload();
  await expect(heading).toContainText("NIMBRASK");
  await expect(page).toHaveURL(/symbol=NIMBRASK.*dock=news/);
});

test("watchlist: opens a stock on the chart and keeps the choice after a reload", async ({
  page,
}) => {
  await open(page);
  const list = page.getByRole("list", { name: "Watchlist" });
  await list.getByRole("button", { name: /^NIMBRASK NSE/ }).click();
  const heading = page.getByRole("region", { name: "Chart" }).getByRole("heading");
  await expect(heading).toContainText("NIMBRASK");
  await checkAccessibility(page);
  await page.reload();
  await expect(heading).toContainText("NIMBRASK");
});

test("market regime: says what the market is doing and that it is sample data", async ({
  page,
}) => {
  await open(page);
  const regime = page.getByRole("region", { name: "Market summary" });
  await expect(regime).toContainText(/Market\s*(Bullish|Bearish|Sideways|Volatile)/);
  await expect(regime).toContainText("Close of 18 Dec 2026");
  await expect(page.getByRole("region", { name: "Account figures" })).toContainText("Sample");
});

test("market index: shows the level with its sample mark and opens a chart that sells nothing", async ({
  page,
}) => {
  await open(page);
  const index = page
    .getByRole("region", { name: "Market summary" })
    .getByRole("button", { name: /Sample Market Index/ });
  await expect(index).toContainText(/[\d,]+\.\d\d.*%.*Sample/);
  await index.click();
  const chart = page.getByRole("region", { name: "Chart" });
  await expect(chart.getByRole("heading")).toContainText("SAMPLE INDEX");
  await expect(chart.getByRole("application", { name: /SAMPLE INDEX daily chart/ })).toBeVisible();
  await expect(chart.getByRole("button", { name: /^Buy/ })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Trade" })).toContainText(
    "An index can't be bought or sold",
  );
  await checkAccessibility(page);
});

test("screener: filters the stocks and adds one to the watchlist", async ({ page }) => {
  await open(page);
  const screener = await showTab(page, "Screener");
  await screener.getByRole("searchbox").fill("NIRMANOX");
  await expect(screener).toContainText("1 of 40 match");
  await checkAccessibility(page);
  await screener.getByRole("button", { name: "Add NIRMANOX to watchlist" }).click();
  const watchlist = await showTab(page, "Watchlist");
  await expect(watchlist.getByRole("button", { name: /^NIRMANOX NSE/ })).toBeVisible();
});

test("chart: draws daily and weekly bars", async ({ page }) => {
  await open(page);
  const chart = page.getByRole("region", { name: "Chart" });
  await chart.getByRole("radio", { name: "weekly" }).check({ force: true });
  await expect(chart.getByRole("application", { name: /ZELQORA weekly chart/ })).toBeVisible();
  await expect(chart.getByRole("alert")).toHaveCount(0);
  await checkAccessibility(page);
});

test("trade: places an order that waits for the next close", async ({ page }) => {
  await open(page);
  const ticket = page.getByRole("region", { name: "Trade" });
  await expect(ticket).toContainText("Waits for the next session's close");
  await buy(page, 3);
  const orders = await showTab(page, "Orders");
  await expect(orders.getByRole("row", { name: /ZELQORA.*Buy/ })).toContainText("Waiting");
  await checkAccessibility(page);
});

test("orders: cancels a waiting order", async ({ page }) => {
  await open(page);
  await buy(page, 1);
  const orders = await showTab(page, "Orders");
  const row = orders.getByRole("row", { name: /ZELQORA.*Buy/ });
  await row.getByRole("button", { name: /Cancel/ }).click();
  await expect(row).toContainText("Cancelled");
  await checkAccessibility(page);
});

test("positions: shows the shares once the order fills", async ({ page, stack }) => {
  await open(page);
  const positions = await showTab(page, "Positions");
  await expect(positions).toContainText("You hold no shares yet");
  await buy(page, 4);
  // The order is saved before the day closes.
  await expect(page.getByRole("region", { name: "Trade" })).toContainText("Waiting: Buy 4");
  await stack.command("next-session");
  await page.reload();
  const row = (await showTab(page, "Positions")).getByRole("row", { name: /ZELQORA/ });
  await expect(row.getByRole("cell").nth(1)).toHaveText("4");
  await checkAccessibility(page);
});

test("performance: explains what is missing, then draws the curve", async ({ page, stack }) => {
  await open(page);
  const performance = await showTab(page, "Positions");
  await performance.getByRole("radio", { name: "Performance" }).click();
  await expect(performance).toContainText("Needs 2 sessions, and there is 1.");
  await stack.command("next-session");
  await page.reload();
  await expect(page.getByRole("tabpanel", { name: "Positions" })).toContainText("2 sessions");
  await expect(
    page.getByRole("figure", { name: "Value of the paper account over time" }),
  ).toBeVisible();
  await checkAccessibility(page);
});

test("alerts: keeps an alert and refuses one that is already true", async ({ page }) => {
  await open(page);
  const alerts = await showTab(page, "Alerts");
  const level = alerts.getByRole("textbox", { name: "Price, ₹" });
  await expect(level).not.toHaveValue("");
  await level.fill("1");
  await alerts.getByRole("button", { name: "Add alert" }).click();
  await expect(alerts.getByRole("alert")).toContainText("already true");
  await level.fill("9999");
  await alerts.getByRole("button", { name: "Add alert" }).click();
  await expect(alerts.getByRole("listitem")).toContainText("ZELQORA");
  await checkAccessibility(page);
  await page.reload();
  await expect((await showTab(page, "Alerts")).getByRole("listitem")).toContainText("ZELQORA");
});

test("predictions: says that no model has made a forecast yet", async ({ page }) => {
  await open(page);
  const predictions = await showTab(page, "AI view");
  await expect(predictions).toContainText("No model has saved a forecast this far ahead yet.");
  await checkAccessibility(page);
});

test("backtests: runs one and keeps it in the list", async ({ page }) => {
  await open(page);
  const backtests = await showTab(page, "Backtests");
  await backtests.getByRole("button", { name: "Run backtest" }).click();
  const result = page.getByRole("region", { name: "Result" });
  await expect(result).toContainText("Largest fall", { timeout: 20_000 });
  await expect(page.getByRole("region", { name: "Runs" })).toContainText("Momentum");
  await checkAccessibility(page);
});

test("research: starts a run, shows its report and keeps it in the list", async ({ page }) => {
  await open(page);
  const research = await showTab(page, "Research");
  await expect(research).toContainText("No research to show");
  await research.getByRole("button", { name: "Research ZELQORA" }).click();
  const claims = page
    .getByRole("region", { name: "Report" })
    .getByRole("list", { name: "Other claims" });
  await expect(claims).toContainText("ZELQORA closed at", { timeout: 20_000 });
  await expect(research).toContainText("Sample data");
  await expect(research).toContainText("No AI model is connected");
  await expect(research.getByRole("list", { name: "Research runs" })).toContainText("Done");
  await checkAccessibility(page);
  // The chat opens the report of a run that it started.
  await showTab(page, "Positions");
  await say(page, "/research NIMBRASK");
  await page.getByRole("button", { name: "Open research" }).click();
  await expect(claims).toContainText("NIMBRASK closed at", { timeout: 20_000 });
});

test("news: says that world events are not connected", async ({ page }) => {
  await open(page);
  const news = await showTab(page, "News");
  await expect(news).toContainText("World news is not connected.");
  await checkAccessibility(page);
});

test("news: links headlines to stocks by rule, and filters them by the stock", async ({ page }) => {
  await open(page);
  const news = await showTab(page, "News");
  await news.getByRole("radio", { name: "Stock impacts" }).click();
  await expect(news).toContainText("Rule-based links, not forecasts");
  await expect(news).toContainText("Sample headlines");
  await expect(news).toContainText("Crude rises");
  await checkAccessibility(page);
  await news.getByRole("combobox", { name: "Stocks" }).click();
  await page.getByRole("option", { name: "Only ZELQORA" }).click();
  await expect(news).toContainText("Zelqora Systems");
  await expect(news).not.toContainText("Crude rises");
});

test("news: shows a company's announcements as plain text", async ({ page }) => {
  await open(page);
  const news = await showTab(page, "News");
  await news.getByRole("radio", { name: "Announcements" }).click();
  await expect(news.getByRole("region", { name: "Announcements by all companies" })).toContainText(
    "Board to consider an interim dividend",
  );
  await expect(news).toContainText("Sample data");
  await checkAccessibility(page);
});

test("chat: answers a command and keeps the conversation", async ({ page }) => {
  await open(page);
  await say(page, "/price ZELQORA");
  const chat = page.getByRole("tabpanel", { name: "Chat" });
  await expect(chat.getByRole("log")).toContainText("synthetic demo data");
  await checkAccessibility(page);
  await page.reload();
  await chat.getByRole("button", { name: "History" }).click();
  await page.getByRole("menuitem", { name: /price ZELQORA/ }).click();
  await expect(chat.getByRole("log")).toContainText("synthetic demo data");
});
