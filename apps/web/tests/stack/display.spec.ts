import { expect, type Page } from "@playwright/test";

import { buy, checkAccessibility, open, showTab, signIn, test } from "./fixtures";

test.use({ timezoneId: "America/New_York" });

const placed = (page: Page, zone: string) =>
  page.getByRole("columnheader", { name: `Placed, ${zone}` });

test("someone outside India reads times and numbers their own way, on each computer", async ({
  page,
  browser,
  stack,
}) => {
  await open(page);
  await buy(page, 4);
  await showTab(page, "Orders");
  // The company's zone counts and not the computer's, until the person chooses one.
  await expect(placed(page, "IST")).toBeVisible();

  await page.getByRole("button", { name: "Customize" }).first().click();
  const dialog = page.getByRole("dialog", { name: "Customize" });
  const choose = async (label: string, value: string) => {
    await dialog.getByRole("combobox", { name: label }).click();
    await page.getByRole("option", { name: value, exact: true }).click();
  };
  await choose("Time zone", "America/New_York");
  const saved = page.waitForResponse(
    (answer) =>
      answer.url().endsWith("/preferences/workspace") &&
      answer.request().method() === "POST" &&
      answer.ok(),
  );
  await choose("Numbers", "100,000 and 1.2 M");
  await saved;
  await checkAccessibility(page);
  await page.keyboard.press("Escape");
  await expect(placed(page, "America/New_York")).toBeVisible();

  const other = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  await other.addInitScript(() => localStorage.setItem("harness.setup-skipped", "yes"));
  const second = await other.newPage();
  await second.goto(stack.url);
  await signIn(second);
  await showTab(second, "Orders");
  await expect(placed(second, "America/New_York")).toBeVisible();
  await other.close();
});
