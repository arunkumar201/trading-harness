import { expect } from "@playwright/test";

import { buy, checkAccessibility, open, showTab, test } from "./fixtures";

test.use({ timezoneId: "America/New_York" });

test("someone outside India reads times and numbers their own way", async ({ page }) => {
  await open(page);
  await buy(page, 4);
  await showTab(page, "Orders");
  // The company's zone counts and not the computer's, until the person chooses one.
  await expect(page.getByRole("columnheader", { name: "Placed, IST" })).toBeVisible();

  await page.getByRole("button", { name: "Customize" }).first().click();
  const dialog = page.getByRole("dialog", { name: "Customize" });
  await dialog.getByLabel("Time zone").selectOption("America/New_York");
  const saved = page.waitForResponse(
    (answer) =>
      answer.url().endsWith("/preferences/workspace") &&
      answer.request().method() === "POST" &&
      answer.ok(),
  );
  await dialog.getByLabel("Numbers").selectOption("western");
  await saved;
  await checkAccessibility(page);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("columnheader", { name: "Placed, America/New_York" })).toBeVisible();

  // What the browser kept is gone, as on another computer. The account still has it.
  await page.evaluate(() => {
    for (const key of Object.keys(localStorage)) {
      if (key.startsWith("harness.preferences")) localStorage.removeItem(key);
    }
  });
  await page.reload();
  await showTab(page, "Orders");
  await expect(page.getByRole("columnheader", { name: "Placed, America/New_York" })).toBeVisible();
});
