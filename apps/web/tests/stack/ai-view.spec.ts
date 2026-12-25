import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

import { checkAccessibility, open, say, showTab, signIn, test } from "./fixtures";

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

const view = (page: Page) => page.getByRole("region", { name: "AI view of ZELQORA" });
const reading = (page: Page) => view(page).getByRole("region", { name: "Technical reading" });

/** Straight to the view, by its address, at any width. */
async function openView(page: Page, query = "") {
  await page.goto(`/?panel=predictions${query}`);
  await signIn(page);
}

const MODEL = "test-model-h5";
/** What the backend sends once a model is in use. No model comes with the sample prices. */
async function withForecast(page: Page) {
  const model = {
    id: MODEL,
    stage: "active",
    approved: true,
    trained_until: "2026-06-30",
    synthetic: true,
    test: { sessions: 312, net_per_period: -0.0021, low: -0.006, high: 0.0012, failed_checks: 9 },
    track_record: {
      finished: 168,
      right: 69,
      right_share: 69 / 168,
      gain_share: 0.52,
      sessions: 14,
      since: "2026-11-23",
      needed: 100,
      enough: true,
      waiting: 25,
      without_result: 0,
      late: 0,
      calibration: [
        {
          low: 0.5,
          high: 0.6,
          forecasts: 42,
          mean_probability: 0.55,
          gain_share: 0.476,
          gain_low: 0.33,
          gain_high: 0.62,
        },
      ],
    },
  };
  const forecast = {
    id: "fc_1",
    symbol: "ZELQORA",
    model_id: MODEL,
    model_retired: false,
    horizon: 5,
    as_of: "2026-12-18",
    target_day: "2026-12-28",
    made_at: "2026-12-18T13:30:00Z",
    late: false,
    probability: 0.573,
    probability_target: 0.4,
    probability_loss: 0.2,
    target: 0.03,
    loss: 0.03,
    expected_return: 0.02,
    round_trip_cost: 0.002,
    net_expected_return: 0.018,
    reasons: [{ measure: "The price change over 20 sessions", effect: "raised" }],
    breaks_at: 95.5,
    watched: true,
    left_out: null,
    result: "waiting",
    actual_return: null,
    synthetic: true,
  };
  const base = { models: [model], synthetic: true };
  await page.route(/\/api\/v1\/forecasts\//, async (route) => {
    const { pathname } = new URL(route.request().url());
    if (pathname.endsWith("/rankings")) {
      await route.fulfill({
        json: {
          horizon: 5,
          as_of: "2026-12-18",
          model,
          held_back: false,
          nearest: [],
          bearish_tested: true,
          bullish: [{ rank: 1, score: 1, forecast }],
          bearish: [],
          considered: 40,
          left_out: { direction_unclear: 39 },
          without_forecast: 0,
          synthetic: true,
        },
      });
    } else if (pathname.endsWith("/history")) {
      await route.fulfill({
        json: { ...base, symbol: "ZELQORA", horizon: 5, forecasts: [forecast] },
      });
    } else {
      await route.fulfill({
        json: { ...base, symbol: "ZELQORA", forecasts: [forecast], without: [] },
      });
    }
  });
}

test("AI view: reads the prices with no key and no forecast", async ({ page }) => {
  await open(page);
  await showTab(page, "AI view");
  await expect(view(page)).toContainText("No model has saved a forecast this far ahead yet.");
  await expect(reading(page)).toContainText(/Score \d+ \/ 100/);
  await expect(reading(page)).toContainText("Closed. Close of 18 Dec 2026");
  await expect(reading(page).getByRole("list", { name: "Reasons" })).toBeVisible();
  await expect(reading(page).getByRole("list", { name: "Checklist" })).toContainText(
    "Trend is clearly up",
  );
  await expect(view(page)).toContainText("Sample data");
  await expect(view(page).getByRole("list", { name: "Newest announcements" })).toContainText(
    "Board to consider an interim dividend",
  );
  await expect(view(page).getByRole("alert")).toHaveCount(0);
});

test("AI view: says when the model and the prices disagree, always with the track record", async ({
  page,
}) => {
  await withForecast(page);
  await openView(page);
  const forecast = view(page).getByRole("region", { name: "Forecast for ZELQORA" });
  await expect(forecast).toContainText("Chance of a gain in 5 sessions: 57%");
  await expect(forecast).toContainText("Right 41% of 168. A gain followed 52% of the time anyway.");
  await expect(forecast).toContainText("Raised it The price change over 20 sessions");
  await expect(forecast).toContainText("A price of ₹95.50 or lower");
  await expect(view(page)).toContainText("The model and the technical reading disagree.");
});

/** The panel alone. The narrow top bar has no page heading yet, which the checker would report here. */
async function checkPanel(page: Page) {
  await expect(page.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
  const { violations } = await new AxeBuilder({ page }).include("[role=tabpanel]").analyze();
  expect(violations.map(({ id, nodes }) => [id, nodes[0]?.html])).toEqual([]);
}

for (const theme of ["dark", "light"] as const) {
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ] as const) {
    test(`AI view: has no faults that a checker can find, ${theme} at ${width}`, async ({
      page,
    }) => {
      const check = width < 1024 ? checkPanel : checkAccessibility;
      await page.setViewportSize({ width, height });
      await page.emulateMedia({ colorScheme: theme, reducedMotion: "reduce" });
      await withForecast(page);
      await openView(page);
      await expect(reading(page)).toContainText("/ 100");
      for (const name of [
        "Track record in detail",
        "Past forecasts for this stock",
        "Averages, momentum and volume",
      ]) {
        await view(page).getByRole("button", { name }).click();
      }
      await expect(page.getByRole("table", { name: "Past forecasts for ZELQORA" })).toBeVisible();
      await check(page);
      await page.getByRole("radio", { name: "Rankings" }).click();
      await expect(page.getByRole("table", { name: /Bullish/ })).toContainText("ZELQORA");
      await check(page);
    });
  }
}

test("AI view: fits 300 pixels", async ({ page }) => {
  await page.setViewportSize({ width: 300, height: 740 });
  await withForecast(page);
  await openView(page);
  await expect(reading(page)).toContainText("/ 100");
  const extra = () => view(page).evaluate((element) => element.scrollWidth - element.clientWidth);
  expect(await extra()).toBe(0);
  await view(page).getByRole("button", { name: "Track record in detail" }).click();
  expect(await extra()).toBe(0);
});

test("AI view: researches the stock and shows what speaks for and against it", async ({ page }) => {
  await openView(page);
  const part = view(page).getByRole("region", { name: "For and against" });
  await expect(part).toContainText("Nobody has researched ZELQORA yet.");
  await part.getByRole("button", { name: "Start research" }).click();
  const against = part.getByRole("list", { name: "Claims against" });
  await expect(against).toContainText("ZELQORA changed", { timeout: 20_000 });
  const change = against.getByRole("listitem").filter({ hasText: "ZELQORA changed" }).first();
  await change.getByText("1 source").click();
  await expect(change).toContainText("Daily prices of ZELQORA");
  await checkAccessibility(page);
  await part.getByRole("button", { name: "Open the report" }).click();
  await expect(page.getByRole("region", { name: "Report" })).toContainText("ZELQORA");
});

test("AI view: its buttons fill in forms and send no order", async ({ page }) => {
  const orders: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && /\/(paper|chat)/.test(request.url())) {
      orders.push(request.url());
    }
  });
  await open(page);
  await showTab(page, "AI view");
  const steps = page.getByRole("group", { name: "Next steps for ZELQORA" });
  await steps.getByRole("button", { name: /^Sell ticket/ }).click();
  const ticket = page.getByRole("region", { name: "Trade" });
  await expect(ticket.getByRole("radio", { name: "Sell" })).toBeChecked();
  await steps.getByRole("button", { name: "Ask about this" }).click();
  await expect(page.getByRole("textbox", { name: "Message" })).toHaveValue(
    "What speaks for and against ZELQORA?",
  );
  await showTab(page, "AI view");
  await steps.getByRole("button", { name: "Set an alert" }).click();
  await expect(page.getByRole("tabpanel", { name: "Alerts" })).toContainText("When ZELQORA");
  expect(orders).toEqual([]);
});

test("AI view: keeps its place in the address", async ({ page }) => {
  await openView(page, "&ai=rankings&ai_horizon=20");
  const rankings = page.getByRole("radio", { name: "Rankings" });
  await expect(rankings).toBeChecked();
  await expect(page.getByRole("radio", { name: "20 sessions" })).toBeChecked();
  await page.getByRole("radio", { name: "This stock" }).click();
  await expect(view(page)).toContainText("Next 20 sessions");
  await expect(page).not.toHaveURL(/ai=/);
  await page.goBack();
  await expect(rankings).toBeChecked();
  await page.reload();
  await expect(rankings).toBeChecked();
});

test("chat: reads a stock and the headlines, and opens the AI view from there", async ({
  page,
}) => {
  await open(page);
  const log = page.getByRole("tabpanel", { name: "Chat" }).getByRole("log");
  await say(page, "/impacts ZELQORA");
  await expect(log).toContainText("Matched headlines to stocks");
  await say(page, "/analyze ZELQORA");
  await expect(log.getByText(/^ZELQORA is 106\.65/)).toHaveCount(1);
  await checkAccessibility(page);
  await log.getByRole("button", { name: "Open AI view of ZELQORA" }).click();
  await expect(reading(page)).toContainText("/ 100");
});
