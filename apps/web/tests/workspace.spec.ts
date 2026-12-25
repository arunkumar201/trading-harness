import { AxeBuilder } from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const open = async (page: Page) => {
  await page.goto("/");
  await expect(page.getByRole("banner")).toContainText("Prices live");
  await expect(page.locator("canvas").first()).toBeVisible();
};

test("places a paper order from the ticket and shows it in orders and positions", async ({
  page,
}) => {
  await open(page);
  const ticket = page.getByRole("region", { name: "Trade" });
  await ticket.getByRole("textbox", { name: /Quantity/ }).fill("5");
  await ticket.getByRole("button", { name: "Review order" }).click();
  await ticket.getByRole("button", { name: "Buy 5 RELIANCE" }).click();
  await expect(page.getByRole("row", { name: /RELIANCE/ }).first()).toContainText("5");
  await page.getByRole("tab", { name: "Orders" }).click();
  const order = page.getByRole("row", { name: /RELIANCE/ }).first();
  await expect(order).toContainText(/Buy/i);
  await expect(order).toContainText(/Done|Complete|Filled/i);
  await page.reload();
  await expect(page.getByRole("row", { name: /RELIANCE/ }).first()).toBeVisible();
});

test("trades from the chat only after Confirm, and tests a strategy there", async ({ page }) => {
  await open(page);
  await page.getByRole("tab", { name: "Chat" }).click();
  const chat = page.getByRole("tabpanel", { name: "Chat" });
  const box = chat.getByRole("combobox").or(chat.getByRole("textbox")).first();
  await box.fill("/buy TCS 2");
  await box.press("Escape");
  await box.press("Enter");
  const draft = chat.getByRole("group", { name: "Paper order: Buy 2 TCS" });
  await expect(draft).toContainText("Placed only if you confirm");
  await page.getByRole("tab", { name: "Orders" }).click();
  const orders = page
    .getByRole("tabpanel", { name: "Orders" })
    .getByRole("row", { name: /TCS.*Buy/ });
  await expect(
    page.getByRole("tabpanel", { name: "Orders" }).getByRole("row").nth(1),
  ).toBeVisible();
  const before = await orders.count();
  await draft.getByRole("button", { name: /^Confirm/ }).click();
  await expect(draft).toContainText("Filled");
  await expect(draft).toBeFocused();
  await expect(orders).toHaveCount(before + 1);
  await page.getByRole("tab", { name: "Positions" }).click();
  const positions = page.getByRole("tabpanel", { name: "Positions" });
  await expect(positions.getByRole("row", { name: /TCS/ })).toBeVisible();
  await box.fill("/backtest momentum");
  await box.press("Escape");
  await box.press("Enter");
  await chat.getByRole("button", { name: "Open backtest" }).click();
  const result = page.getByRole("region", { name: "Result" });
  await expect(result).toContainText("Largest fall");
  await expect(result).toContainText("Return each month");
});

test("runs two backtests and compares them", async ({ page }) => {
  await open(page);
  await page.getByRole("tab", { name: "Backtests" }).click();
  const run = page.getByRole("button", { name: "Run backtest" });
  const result = page.getByRole("region", { name: "Result" });
  const runs = page.getByRole("list", { name: "Earlier backtests" }).getByRole("listitem");
  await run.click();
  await expect(result.getByRole("list", { name: "Warnings" })).toContainText("simulated");
  await expect(result.getByRole("table", { name: "Run card" })).toBeVisible();
  await expect(runs).toHaveCount(1);
  await page.getByLabel("Slippage, bps").fill("50");
  await run.click();
  await expect(runs).toHaveCount(2);
  for (const box of await runs.getByRole("checkbox").all()) await box.check();
  await page.getByRole("button", { name: "Compare 2 runs" }).click();
  await expect(result.getByRole("note", { name: "Different tests" })).toContainText("slippage");
});

test("reads the daily leads, opens one on the chart and looks back at past ones", async ({
  page,
}) => {
  await open(page);
  await page
    .getByRole("complementary", { name: "Workspace navigation" })
    .getByRole("button", { name: "Daily Leads" })
    .click();
  const leads = page.getByRole("tabpanel", { name: "Leads" });
  await expect(leads).toContainText(/Prices of \d{1,2} \w{3} \d{4}/);
  await expect(leads).toContainText("Sample");
  const card = leads.getByRole("article").nth(1);
  await expect(card.getByRole("list", { name: "Reasons" })).toBeVisible();
  await expect(card.getByRole("list", { name: "What speaks against it" })).toBeVisible();
  await expect(card).toContainText(/A price under ₹/);
  await expect(card.getByRole("list", { name: "Sources" })).toContainText("Sample daily prices");
  const stock = (await card.getAttribute("aria-label")) ?? "";
  await card.getByRole("button", { name: `Open chart of ${stock}` }).click();
  await expect(page.getByRole("region", { name: "Chart" }).getByRole("heading")).toContainText(
    stock,
  );
  await leads.getByRole("button", { name: "Evening brief" }).click();
  await expect(leads.getByRole("list", { name: "Researched leads" })).toContainText(
    "What speaks against the lead",
  );
  await leads.getByRole("button", { name: "Past leads" }).click();
  await expect(leads.getByRole("table", { name: "Past leads" })).toContainText(stock);
});

test("draws every timeframe and keeps the choice after a reload", async ({ page }) => {
  await open(page);
  for (const name of ["1m", "5m", "15m", "1h", "1W"]) {
    await page.getByRole("radio").filter({ hasText: name }).first().click();
    await expect(page.getByRole("region", { name: "Chart" }).getByRole("alert")).toHaveCount(0);
  }
  await page.reload();
  await expect(page.getByRole("radio").filter({ hasText: "1W" }).first()).toBeChecked();
});

test("stops trading and refuses orders until it is allowed again", async ({ page }) => {
  await open(page);
  const banner = page.getByRole("banner");
  const review = page.getByRole("button", { name: "Review order" });
  await expect(banner).toContainText("Active");
  await page.getByRole("button", { name: "Stop trading" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Done for now" }).click();
  await expect(banner).toContainText("Halted");
  await expect(review).toBeDisabled();
  await page.getByRole("button", { name: "Allow trading again" }).click();
  await page
    .getByRole("alertdialog", { name: "Allow paper trading again?" })
    .getByRole("button", { name: "Allow trading again" })
    .click();
  await expect(banner).toContainText("Active");
  await expect(review).toBeEnabled();
  await page.keyboard.press("Control+Shift+Backspace");
  // The question covers the page, so the top bar can be read once it is closed.
  await expect(page.getByRole("dialog", { name: "Trading is stopped. Why?" })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(banner).toContainText("Halted");
});

for (const theme of ["dark", "light"] as const) {
  test(`has no accessibility faults that a checker can find, ${theme}`, async ({ page }) => {
    test.setTimeout(60_000);
    await page.emulateMedia({ reducedMotion: "reduce" });
    // Dark is the usual theme, whatever the device says.
    await page.addInitScript((value) => {
      localStorage.setItem(
        "harness.preferences",
        JSON.stringify({ state: { theme: value }, version: 1 }),
      );
    }, theme);
    await open(page);
    for (const tab of [
      "Positions",
      "Orders",
      "Alerts",
      "AI view",
      "Chat",
      "Backtests",
      "Research",
      "News",
      "Screener",
      "Activity",
      "Data",
    ]) {
      if (tab === "Activity" || tab === "Data") {
        await page.getByRole("button", { name: "More", exact: true }).click();
        await page.getByRole("menuitem", { name: tab }).click();
      } else {
        await page.getByRole("tab", { name: tab }).click();
      }
      await expect(page.getByRole("tabpanel", { name: tab })).toBeVisible();
      await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.map(({ id, nodes }) => [tab, id, nodes[0]?.html])).toEqual([]);
    }
  });
}

test("fits a phone without scrolling sideways", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  await open(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Trading harness");
  const places: [string, string[]][] = [
    ["Market", ["Watchlist", "Movers", "Screener"]],
    ["Chart", []],
    ["Trade", []],
    ["Portfolio", ["Positions", "Orders"]],
    ["AI", ["AI view", "Chat"]],
    ["More", ["Alerts", "News", "Research", "Backtests", "Activity", "Data"]],
  ];
  const steps = places.flatMap(([place, tabs]) => [
    { role: "button" as const, name: place },
    ...tabs.map((name) => ({ role: "tab" as const, name })),
  ]);
  for (const { role, name: tab } of steps) {
    const within = role === "button" ? page.getByRole("navigation", { name: "Places" }) : page;
    await within.getByRole(role, { name: tab, exact: true }).click();
    const extra = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(extra, tab).toBe(0);
  }
  const stop = await page.getByRole("button", { name: /Stop/ }).boundingBox();
  expect((stop?.x ?? 0) + (stop?.width ?? 0)).toBeLessThanOrEqual(360);
});

test("says that prices stopped, and how old each one is", async ({ page }) => {
  // A stream may say nothing for 20 seconds before it counts as stopped.
  test.setTimeout(60_000);
  // The sample market moves on its own timer and whenever something is read from it. So every
  // timer is held here but the feed's own clock, which moves once a second.
  await page.addInitScript(() => {
    const start = window.setInterval;
    window.setInterval = ((run: () => void, ms: number) =>
      start(() => {
        if (ms === 1000 || !document.documentElement.dataset.stopped) run();
      }, ms)) as typeof window.setInterval;
  });
  await open(page);
  const banner = page.getByRole("banner");
  const row = page.getByRole("button", { name: /^TCS.*Tata Consultancy/ });
  await expect(row).not.toContainText("Stale");
  const market = (stopped: boolean) =>
    page.evaluate((stop) => {
      if (stop) document.documentElement.dataset.stopped = "yes";
      else delete document.documentElement.dataset.stopped;
    }, stopped);
  await market(true);
  await expect(banner).toContainText("Prices stopped", { timeout: 30_000 });
  await expect(row).toContainText(/Stale \d+ s/);
  await market(false);
  await expect(banner).toContainText("Prices live");
  await expect(row).not.toContainText("Stale");
});

test("keeps the chart's tools whole on a small laptop", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 700 });
  await open(page);
  const chart = await page.getByRole("region", { name: "Chart" }).boundingBox();
  for (const name of ["Buy RELIANCE", "Sell RELIANCE"]) {
    const button = await page.getByRole("button", { name }).boundingBox();
    expect(button && chart && button.x + button.width <= chart.x + chart.width).toBe(true);
  }
});

test("saves a layout and draws a level without a mouse, and keeps both after a reload", async ({
  page,
}) => {
  await open(page);
  const run = async (action: string) => {
    await page.keyboard.press("Control+K");
    await page.getByPlaceholder("Stock, panel or action").fill(action);
    // Saved layouts come from the backend, so their entries can be a moment late.
    // Exact, because the question for the assistant repeats what was typed.
    const entry = page.getByRole("option", { name: action, exact: true });
    await expect(entry).toBeVisible();
    await expect(entry).toHaveAttribute("aria-selected", "true");
    await page.keyboard.press("Enter");
  };
  await run("Open Orders");
  await expect(page.getByRole("tab", { name: "Orders" })).toBeFocused();
  await run("Save or manage layouts");
  await expect(page.getByRole("textbox", { name: "Save this layout as" })).toBeFocused();
  await page.keyboard.type("Morning");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Saved Morning.")).toBeVisible();
  await page.keyboard.press("Escape");

  await run("Draw a level");
  await expect(page.getByRole("application")).toBeFocused();
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status", { name: "Drawing" })).toContainText("Added: Level at");

  await run("Open News");
  await page.reload();
  await expect(page.locator("canvas").first()).toBeVisible();
  await run("Open the layout Morning");
  await expect(page.getByRole("tab", { name: "Orders" })).toHaveAttribute("aria-selected", "true");
  await page.getByRole("button", { name: "Draw" }).press("Enter");
  await expect(page.getByRole("list", { name: /Drawings on/ })).toContainText("Level at");
});

/** The view that the next test sets up. */
const shows = async (target: Page) => {
  await expect(target.getByRole("searchbox", { name: /^Filter by symbol/ })).toHaveValue("bank");
  await expect(target.getByRole("radio", { name: "Announcements" })).toBeChecked();
  await expect(target.getByRole("radio").filter({ hasText: "1W" }).first()).toBeChecked();
};

test("opens the view of a link in another browser, and after a reload", async ({
  page,
  browser,
}) => {
  await open(page);
  await page.getByRole("tab", { name: "Screener" }).click();
  await page.getByRole("searchbox", { name: "Filter by symbol or company" }).fill("bank");
  await page.getByRole("tab", { name: "News" }).click();
  await page.getByRole("radio", { name: "Announcements" }).click();
  await page.getByRole("radio").filter({ hasText: "1W" }).first().click();
  await expect(page).toHaveURL(/dock=news/);
  await expect(page).toHaveURL(/interval=1w/);
  await expect(page).toHaveURL(/screen_text=bank/);
  await page.reload();
  await shows(page);
  const other = await (await browser.newContext()).newPage();
  await other.goto(page.url());
  await shows(other);
  await other.context().close();
});

test("goes back and forward through stocks and tabs", async ({ page }) => {
  await open(page);
  const chart = page.getByRole("region", { name: "Chart" }).getByRole("heading");
  await page.getByRole("button", { name: /^TCS.*Tata Consultancy/ }).click();
  await expect(chart).toContainText("TCS");
  await expect(page).toHaveURL(/symbol=TCS/);
  await page.getByRole("tab", { name: "Orders" }).click();
  await expect(page).toHaveURL(/dock=orders/);
  await page.goBack();
  await expect(page.getByRole("tab", { name: "Positions" })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(chart).toContainText("TCS");
  await page.goBack();
  await expect(chart).toContainText("RELIANCE");
  await page.goForward();
  await expect(chart).toContainText("TCS");
});

test("opens as usual for an address with values it doesn't know", async ({ page }) => {
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));
  await page.goto("/?symbol=%3Cscript%3E&interval=2y&dock=admin&left=__proto__&screen_sort=x");
  await expect(page.getByRole("region", { name: "Chart" }).getByRole("heading")).toContainText(
    "RELIANCE",
  );
  // Sample data has no logins, so no panel is kept from anyone.
  await expect(page.getByRole("tab", { name: "Admin" })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("tab", { name: "Positions" })).toBeVisible();
  expect(failures).toEqual([]);
});

test("arranges the sections, saves them as a layout and has them back after a reload", async ({
  page,
}) => {
  await open(page);
  const movers = page.getByRole("region", { name: "Movers" });
  await expect(movers).toBeVisible();
  await page.getByRole("button", { name: "Arrange Movers and sectors" }).click();
  await page.getByRole("menuitem", { name: "Hide" }).click();
  await expect(movers).toHaveCount(0);
  await expect(page).toHaveURL(/hide=movers/);

  await page.getByRole("button", { name: "Customize" }).click();
  const dialog = page.getByRole("dialog", { name: "Customize" });
  await dialog.getByRole("combobox", { name: "Column of AI view and chat" }).click();
  await page.getByRole("option", { name: "Left" }).click();
  await dialog.getByRole("button", { name: "Save as a layout" }).click();
  await page.getByRole("textbox", { name: "Save this layout as" }).fill("Mine");
  await page.keyboard.press("Enter");
  await expect(page.getByText("Saved Mine.")).toBeVisible();
  await page.keyboard.press("Escape");

  await page.reload();
  await expect(movers).toHaveCount(0);
  const trade = page.getByRole("region", { name: "Trade" });
  const ai = page.getByRole("tab", { name: "AI view" });
  const x = async (target: typeof trade) => (await target.boundingBox())?.x ?? 0;
  expect(await x(ai)).toBeLessThan(await x(trade));
});

for (const width of ["expanded", "collapsed"] as const) {
  test(`scrolls the ${width} sidebar down to its last link, never sideways`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 600 });
    await open(page);
    if (width === "collapsed") {
      await page.getByRole("banner").getByRole("button", { name: "Toggle navigation" }).click();
    }
    const nav = page.getByRole("complementary", { name: "Workspace navigation" });
    const last = nav.getByRole("link", { name: "Landing Preview" });
    // These two start closed. The rail shows every item without them.
    if (width === "expanded") {
      await nav.getByRole("button", { name: "Settings" }).click();
      await nav.getByRole("button", { name: "Onboarding & Support" }).click();
    }
    // A real wheel, once the sidebar has stopped moving: a script can scroll what a person cannot.
    await expect
      .poll(async () => (await nav.boundingBox())?.width)
      .toBeLessThan(width === "collapsed" ? 60 : 230);
    await page.mouse.move(28, 300);
    await page.mouse.wheel(0, 5000);
    await expect(last).toBeInViewport();
    const sideways = await nav.evaluate((element) =>
      [...element.querySelectorAll("*")]
        .filter((node) => /auto|scroll/.test(getComputedStyle(node).overflowX))
        .map((node) => node.scrollWidth - node.clientWidth)
        .filter((extra) => extra > 0),
    );
    expect(sideways).toEqual([]);
  });
}

test("has search, Assistant and Goals on an account page", async ({ page }) => {
  await page.goto("/account");
  const banner = page.getByRole("banner");
  await expect(banner.getByRole("button", { name: /Search or run/ })).toBeVisible();
  await banner.getByRole("button", { name: "Goals" }).click();
  await expect(page).toHaveURL(/workspace\?view=goals/);
});

for (const width of [320, 640, 768, 1024, 1440]) {
  test(`keeps the top bar inside a window ${width}px wide`, async ({ page }) => {
    await page.setViewportSize({ width, height: 700 });
    for (const path of ["/", "/workspace?view=assistant", "/account"]) {
      await page.goto(path);
      const banner = page.getByRole("banner");
      await expect(banner.getByRole("button", { name: /Search or run/ })).toBeVisible();
      await expect(banner.getByRole("button", { name: "Stop trading" })).toBeInViewport({
        ratio: 1,
      });
      await expect(banner.getByTitle("Your account")).toBeInViewport({ ratio: 1 });
      await expect(banner.getByRole("button", { name: "More actions" })).toBeVisible({
        visible: width < 640,
      });
      const extra = await page.evaluate(
        () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
      );
      expect(extra, path).toBe(0);
    }
  });
}
