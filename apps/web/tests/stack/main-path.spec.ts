import { expect, type Page } from "@playwright/test";

import { open, say, showTab, test, type Stack } from "./fixtures";

async function mainPath(page: Page, stack: Stack) {
  await open(page);
  const chart = page.getByRole("region", { name: "Chart" });
  await expect(chart.getByRole("heading", { name: /ZELQORA/ })).toBeVisible();
  await expect(chart).toContainText("Close of 18 Dec 2026");

  // Two alerts around the last close, so that the next session's close sets off one of them.
  const alerts = await showTab(page, "Alerts");
  const level = alerts.getByRole("textbox", { name: "Price, ₹" });
  await expect(level).not.toHaveValue("");
  const close = Number((await level.inputValue()).replaceAll(",", ""));
  for (const [condition, value] of [
    ["Price goes above", close + 0.01],
    ["Price goes below", close - 0.01],
  ] as const) {
    await alerts.getByRole("combobox", { name: "When ZELQORA" }).click();
    await page.getByRole("option", { name: condition }).click();
    await level.fill(value.toFixed(2));
    await alerts.getByRole("button", { name: "Add alert" }).click();
    await expect(alerts.getByRole("listitem").filter({ hasText: condition })).toBeVisible();
  }

  await say(page, "/buy ZELQORA 2");
  const draft = page.getByRole("group", { name: "Paper order: Buy 2 ZELQORA" });
  await expect(draft).toContainText("Placed only if you confirm");
  await draft.getByRole("button", { name: /^Confirm/ }).click();
  await expect(draft).toContainText("Waiting. It fills at the next session's close or later.");
  const orders = await showTab(page, "Orders");
  const order = orders.getByRole("row", { name: /ZELQORA.*Buy/ });
  await expect(order).toContainText("Waiting");

  await stack.command("next-session");
  await page.reload();
  await showTab(page, "Orders");
  await expect(order).toContainText("Filled");
  const positions = await showTab(page, "Positions");
  await expect(
    positions
      .getByRole("row", { name: /ZELQORA/ })
      .getByRole("cell")
      .nth(1),
  ).toHaveText("2");
  await expect(page.getByText(/ZELQORA went (above|below) ₹/).first()).toBeVisible();
}

test("goes from sign-in through a chat order to a fill, a position and an alert", async ({
  page,
  stack,
}) => {
  await mainPath(page, stack);
});

test("the main path fails when the Confirm button is gone", async ({ page, stack }) => {
  await page.addInitScript(() => {
    new MutationObserver(() => {
      for (const button of document.querySelectorAll("button")) {
        if (button.textContent?.trim().startsWith("Confirm")) button.hidden = true;
      }
    }).observe(document, { childList: true, subtree: true });
  });
  page.setDefaultTimeout(10_000);
  // It must stop at this button, not at something before it.
  await expect(mainPath(page, stack)).rejects.toThrow(/waiting for .*Confirm/s);
});
