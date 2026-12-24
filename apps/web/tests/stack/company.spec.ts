import { AxeBuilder } from "@axe-core/playwright";
import { expect } from "@playwright/test";

import { open, say, showTab, test } from "./fixtures";

test("company: shows the accounts of the chosen stock, and the address opens them again", async ({
  page,
}) => {
  await open(page);
  const company = await showTab(page, "Company");
  await expect(company.getByRole("table", { name: /by quarter, in ₹ crore/ })).toBeVisible();
  await expect(company).toContainText("Sample data");
  await expect(company).toContainText("Public since");
  await company.getByRole("radio", { name: "Years" }).click();
  await expect(page).toHaveURL(/dock=company.*company=years/);
  await page.goto("/?symbol=NIMBRASK&dock=company&company=years");
  // It never said what its debt is.
  const years = page.getByRole("table", { name: /^Accounts of NIMBRASK by year/ });
  await expect(years).toContainText("Not known");
  const { violations } = await new AxeBuilder({ page }).include("[data-panel=company]").analyze();
  expect(violations).toEqual([]);

  await say(page, "What are the sales and debt of NIMBRASK?");
  const card = page.getByRole("region", { name: "Accounts of NIMBRASK", exact: true });
  await expect(card).toContainText("Sample data");
});
