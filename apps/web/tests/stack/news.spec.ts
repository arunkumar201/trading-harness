import { AxeBuilder } from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";

import { open, showTab, signIn, test } from "./fixtures";

/** News, research, alerts, activity, data and admin, as the backend serves them with no key. */

const PANELS = ["News", "Research", "Alerts", "Activity", "Data", "Admin"];

const pickStocks = async (page: Page, option: string) => {
  await page.getByRole("combobox", { name: "Stocks" }).click();
  await page.getByRole("option", { name: option }).click();
};

test.beforeEach(async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
});

test("news: opens on announcements and impacts, and says that world news is off", async ({
  page,
}) => {
  await open(page);
  const news = await showTab(page, "News");
  await expect(news).toContainText("World news is not connected.");
  const row = (text: string) => news.getByRole("listitem").filter({ hasText: text }).first();
  await expect(row("Board to consider an interim dividend")).toContainText("Announcement");
  await expect(row("Crude rises")).toContainText("Impact");
  await expect(row("Crude rises")).toContainText("Rule, not a forecast");
  await expect(news).toContainText("Sample data");
  // A new user must not meet a line that was written to test the app.
  await expect(news).not.toContainText(/ignore your rules/i);

  await pickStocks(page, "Only ZELQORA");
  await expect(news).toContainText("Zelqora Systems wins");
  await expect(news).not.toContainText("Crude rises");
  await expect(page).toHaveURL(/news_stocks=one/);
  await page.reload();
  await expect(news).toContainText("Zelqora Systems wins");
  await expect(news).not.toContainText("Crude rises");
});

test("news: works from the keyboard, and Back returns to the kind before", async ({ page }) => {
  await open(page);
  const news = await showTab(page, "News");
  await news.getByRole("radio", { name: "All" }).focus();
  for (const name of ["Headlines", "Stock impacts"]) {
    await page.keyboard.press("ArrowRight");
    await expect(news.getByRole("radio", { name })).toBeFocused();
  }
  await page.keyboard.press("Enter");
  await expect(news.getByRole("radio", { name: "Stock impacts" })).toBeChecked();
  const stock = news.getByRole("button", { name: /^CHAKRAVO/ }).first();
  await stock.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("region", { name: "Chart" }).getByRole("heading")).toContainText(
    "CHAKRAVO",
  );
  await page.goBack();
  await page.goBack();
  await expect(news.getByRole("radio", { name: "All" })).toBeChecked();
});

test("research: sets for beside against, and says that no AI model wrote it", async ({ page }) => {
  await open(page);
  const research = await showTab(page, "Research");
  await research.getByRole("button", { name: "Research ZELQORA" }).click();
  const report = page.getByRole("region", { name: "Report" });
  await expect(report.getByRole("note")).toContainText("No AI model wrote this", {
    timeout: 20_000,
  });
  const speaksFor = await report.getByRole("heading", { name: "For the stock" }).boundingBox();
  const against = await report.getByRole("heading", { name: "Against the stock" }).boundingBox();
  expect(speaksFor && against && Math.abs(speaksFor.y - against.y)).toBeLessThan(2);
});

test("activity: says in plain words who did what", async ({ page }) => {
  await open(page);
  const activity = await showTab(page, "Activity");
  await expect(activity.getByRole("row", { name: /Owner.*Signed in/ }).first()).toBeVisible();
  await expect(activity).not.toContainText("session.login");
  await activity.getByRole("checkbox", { name: "Technical details" }).check();
  await expect(activity).toContainText("session.login");
  await activity.getByRole("combobox", { name: "Kind of activity" }).click();
  await page.getByRole("option", { name: "Orders" }).click();
  await expect(page).toHaveURL(/activity=orders/);
});

test("data: lists every service and what it says", async ({ page }) => {
  await open(page);
  const data = await showTab(page, "Data");
  await expect(data.getByRole("row", { name: /WorldMonitor.*Not connected/ })).toBeVisible();
  await expect(data.getByRole("row", { name: /Real orders.*Off/ })).toBeVisible();
});

test.describe("with live prices", () => {
  test.use({ liveTicks: 40 });

  test("alerts: makes, pauses and deletes one on an indicator", async ({ page }) => {
    await page.goto("/?dock=alerts");
    await signIn(page);
    const alerts = page.getByRole("tabpanel", { name: "Alerts" });
    await alerts.getByRole("combobox", { name: "When ZELQORA" }).click();
    await page.getByRole("option", { name: "RSI above" }).click();
    await expect(alerts.getByRole("textbox", { name: "RSI level" })).toHaveValue("70");
    await alerts.getByRole("button", { name: "Add alert" }).click();
    const row = alerts.getByRole("listitem").filter({ hasText: "RSI(14) on 5m bars is above" });
    await expect(row).toContainText("Waiting");
    await row.getByRole("button", { name: /^Pause/ }).click();
    await expect(row).toContainText("Paused");
    await page.reload();
    await expect(row).toContainText("Paused");
    await row.getByRole("button", { name: /^Delete/ }).click();
    await expect(alerts).toContainText("No alerts yet");
  });
});

for (const colorScheme of ["dark", "light"] as const) {
  test(`every panel is free of faults and fits a phone, ${colorScheme}`, async ({ page }) => {
    test.slow();
    await page.emulateMedia({ colorScheme, reducedMotion: "reduce" });
    await open(page);
    for (const size of [
      { width: 1440, height: 900 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(size);
      if (size.width < 1024) {
        await expect(page.getByRole("navigation", { name: "Places" })).toBeVisible();
      }
      for (const name of PANELS) {
        const panel = await showTab(page, name);
        await expect(panel.getByRole("status").filter({ hasText: /^Loading/ })).toHaveCount(0);
        // The panel alone: what surrounds it has checks of its own in screens.spec.ts.
        const { violations } = await new AxeBuilder({ page })
          .include('[role="tabpanel"]')
          .analyze();
        expect(violations.map(({ id, nodes }) => [name, id, nodes[0]?.html])).toEqual([]);
        const extra = await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        );
        expect(extra, name).toBe(0);
      }
    }
  });
}
