import { screen, within } from "@testing-library/react";
import { expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { CompanySettings, Role } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { MarketPage } from "./market-page";

const INDIAN = { country: "IN", currency: "INR", time_zone: "Asia/Kolkata" };
const INDIA: CompanySettings = {
  ...INDIAN,
  home_market: "NSE",
  currency_locked: null,
  markets: [
    { ...INDIAN, code: "NSE", name: "National Stock Exchange of India" },
    { ...INDIAN, code: "BSE", name: "BSE (Bombay Stock Exchange)" },
  ],
};

const show = (role: Role, methods: Partial<HarnessApi> = {}) =>
  renderPanel(<MarketPage />, {
    ...signedInAs(role),
    getCompanySettings: async () => INDIA,
    ...methods,
  });

it("offers an admin only what is open, and saves the choice", async () => {
  const setCompanySettings = vi
    .fn<HarnessApi["setCompanySettings"]>()
    .mockRejectedValueOnce(new ApiError("conflict", "Try again.", 409))
    .mockImplementation(async (change) => ({ ...INDIA, ...change }));
  const { user } = show("admin", { setCompanySettings });
  const country = await screen.findByLabelText("Country");
  expect(
    within(country)
      .getAllByRole("option")
      .map((one) => one.textContent),
  ).toEqual(["India"]);
  expect(country).toHaveAccessibleDescription("Only India is open for now.");
  await user.selectOptions(screen.getByLabelText("Home market"), "BSE");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText(/^Saved\./)).toBeVisible();
  expect(setCompanySettings).toHaveBeenLastCalledWith({ ...INDIAN, home_market: "BSE" });
});

it("says why the currency can't change", async () => {
  const why = "This company has traded.";
  show("admin", { getCompanySettings: async () => ({ ...INDIA, currency_locked: why }) });
  const currency = await screen.findByLabelText("Base currency");
  expect(currency).toBeDisabled();
  expect(currency).toHaveAccessibleDescription(why);
});

it.each(["trader", "viewer"] as const)("shows them to a %s, without a form", async (role) => {
  show(role);
  expect(await screen.findByText("India")).toBeVisible();
  expect(screen.getByText("Indian Rupee (INR)")).toBeVisible();
  expect(screen.getByText("India time (Asia/Kolkata)")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
});
