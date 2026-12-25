import { expect, type Locator, type Page } from "@playwright/test";

import { checkAccessibility, signIn, test } from "./fixtures";

const assistant = (page: Page) => page.getByRole("region", { name: "Assistant" });

async function ask(page: Page, question: string): Promise<Locator> {
  const box = assistant(page).getByPlaceholder(/^Ask/);
  await box.fill(question);
  await box.press("Enter");
  await expect(assistant(page).getByRole("button", { name: "Send" })).toBeVisible();
  return assistant(page).getByRole("log");
}

test("Assistant: a research plan and a schedule wait for the person's press", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto("/?view=assistant");
  await signIn(page);
  const log = await ask(page, "Plan research on ZELQORA");
  const plan = log.getByRole("region", { name: "Research plan for ZELQORA" });
  await expect(plan.getByRole("checkbox", { name: /Price/ })).toBeDisabled();
  await checkAccessibility(page);
  await plan.getByRole("checkbox", { name: /News/ }).click();
  await plan.getByRole("button", { name: "Start research" }).click();
  await expect(plan.getByRole("region", { name: "Against the stock" })).toBeVisible({
    timeout: 30_000,
  });

  await ask(page, "Every weekday at 6pm check my watchlist and tell me what changed");
  const card = log.getByRole("region", { name: "Suggested schedule" });
  await expect(card).toContainText("Every weekday at 18:00 IST");
  await card.getByRole("button", { name: "Save schedule" }).click();
  await expect(card).toContainText("Saved. Find it under Schedules.");
});
