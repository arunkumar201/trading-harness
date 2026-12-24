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

  await expect(page.getByLabel("Country", { exact: true }).getByRole("option")).toHaveText([
    "India",
  ]);
  await expect(page.getByLabel("Home market")).toHaveValue("NSE");
  await expect(page.getByLabel("Base currency")).toHaveValue("INR");
  await expect(page.getByLabel("Time zone")).toHaveValue("Asia/Kolkata");
  await checkAccessibility(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByText("Saved. This counts for everyone in your company.")).toBeVisible();

  await page.goto(`${stack.url}/start`);
  await expect(step).toContainText("(done)");
});
