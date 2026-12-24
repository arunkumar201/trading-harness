import { expect } from "@playwright/test";

import { checkAccessibility, open, showTab, signIn, test } from "./fixtures";

const OWN = "a quiet river 7";

test("a layout shared by one person is the start for a new one, who can copy it", async ({
  page,
  browser,
  stack,
}) => {
  await open(page);
  // Made by the owner's own session, which is fresh.
  const headers = { Origin: new URL(stack.url).origin };
  for (const [name, role] of [
    ["asha", "admin"],
    ["ravi", "trader"],
  ]) {
    const data = { name, role, password: OWN, temporary: false };
    expect((await page.request.post("/api/v1/users", { data, headers })).status()).toBe(201);
  }
  await showTab(page, "News");
  await page.getByRole("button", { name: "Layouts" }).click();
  const dialog = page.getByRole("dialog", { name: "Layouts" });
  await dialog.getByRole("textbox", { name: "Save this layout as" }).fill("Team");
  await page.keyboard.press("Enter");
  await dialog.getByRole("button", { name: "Share Team with your company" }).click();
  await dialog.getByRole("button", { name: "Start new people with Team by you" }).click();
  await expect(dialog.getByText("Start for new people")).toBeVisible();
  await checkAccessibility(page);

  const other = await browser.newContext({
    baseURL: stack.url,
    viewport: { width: 1440, height: 900 },
  });
  const ravi = await other.newPage();
  await ravi.goto("/");
  await signIn(ravi, "ravi", OWN);
  await expect(ravi.getByRole("tab", { name: "News" })).toHaveAttribute("aria-selected", "true");
  await ravi.getByRole("button", { name: "Layouts" }).click();
  await expect(ravi.getByText("No layouts are saved yet.")).toBeVisible();
  await ravi.getByRole("button", { name: "Make a copy of Team by the owner" }).click();
  await expect(ravi.getByRole("button", { name: "Open Team", exact: true })).toBeVisible();
  await expect(ravi.getByRole("button", { name: /^Stop sharing/ })).toHaveCount(0);
  await other.close();
});
