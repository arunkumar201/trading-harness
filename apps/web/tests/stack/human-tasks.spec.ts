import { expect } from "@playwright/test";

import { open, say, showTab, test } from "./fixtures";

/** Tasks of docs/validation/human-testing.md that no other browser test walks through. */

test("chat: asked why a stock moved, shows the move, both sides and the headlines", async ({
  page,
}) => {
  await open(page);
  await say(page, "Why did ZELQORA move?");
  const log = page.getByRole("tabpanel", { name: "Chat" }).getByRole("log");
  await expect(log).toContainText(/ZELQORA is at ₹[\d,.]+, (up|down) [\d.]+% from the last close/);
  await expect(log).toContainText("Against it");
  await expect(log).toContainText("Not known");
  await expect(log).toContainText("What the news means");
  await expect(log).toContainText("Zelqora Systems wins a five-year cloud contract");
  await expect(log).toContainText("synthetic demo data");
});

test("research: two claims lead to sources that say what they say", async ({ page }) => {
  await open(page);
  const research = await showTab(page, "Research");
  await research.getByRole("button", { name: "Research ZELQORA" }).click();
  const report = page.getByRole("region", { name: "Report" });
  for (const list of ["Claims against the stock", "Other claims"]) {
    const claim = report.getByRole("list", { name: list }).getByRole("listitem").first();
    await expect(claim).toBeVisible({ timeout: 20_000 });
    const words = await claim.locator("p").first().innerText();
    await claim.getByRole("button", { name: /^Source \d+/ }).click();
    const source = report.getByRole("list", { name: "Sources" }).locator("li:focus");
    await expect(source).toContainText(words);
    await expect(source).toContainText("Synthetic demo prices");
    await expect(source).toContainText("Dated 18 Dec 2026");
  }
});
