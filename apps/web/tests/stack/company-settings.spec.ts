import { expect } from "@playwright/test";

import { checkAccessibility, open, test } from "./fixtures";

test("the first steps ask an admin where the company is", async ({ page, stack }) => {
  await open(page);
  await page.goto(`${stack.url}/start`);
  const step = page
    .getByRole("region", { name: "Set up the workspace" })
    .getByRole("listitem")
    .filter({ hasText: "Say where your company is" });
  await expect(step).toContainText("(not done yet)");
  await step.getByRole("button", { name: "Answer" }).click();

  const shown = {
    Country: "India",
    "Home market": "NSE, National Stock Exchange of India",
    "Base currency": "Indian Rupee (INR)",
    "Time zone": "India time (Asia/Kolkata)",
  };
  for (const [name, value] of Object.entries(shown)) {
    await expect(page.getByRole("combobox", { name, exact: true })).toHaveText(value);
  }
  await page.getByRole("combobox", { name: "Country" }).click();
  await expect(page.getByRole("option")).toHaveText(["India"]);
  await page.keyboard.press("Escape");
  // The list hides the page behind it until it is gone, which the accessibility check would see.
  await expect(page.getByRole("listbox")).toHaveCount(0);
  await checkAccessibility(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved. This counts for everyone in your company.")).toBeVisible();

  await page.goto(`${stack.url}/start`);
  await expect(step).toContainText("(done)");
});
