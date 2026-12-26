import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { CompanySettings, Role, UsShares } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import { MarketPage } from "./market-page";

const INDIAN = { country: "IN", currency: "INR", time_zone: "Asia/Kolkata" };
const INDIA: CompanySettings = {
  ...INDIAN,
  home_market: "NSE",
  currency_locked: null,
  markets: [{ ...INDIAN, code: "NSE", name: "National Stock Exchange of India" }],
};

const show = (role: Role, methods: Partial<HarnessApi> = {}) =>
  renderPanel(<MarketPage />, {
    ...signedInAs(role),
    getCompanySettings: async () => INDIA,
    ...methods,
  });

it("offers an admin only what is open, and saves it as it is", async () => {
  const setCompanySettings = vi.fn<HarnessApi["setCompanySettings"]>(async () => INDIA);
  const { user } = show("admin", { setCompanySettings });
  const country = await screen.findByRole("combobox", { name: "Country" });
  expect(country).toHaveTextContent("India");
  expect(country).toHaveAccessibleDescription("Only India is open for now.");
  expect(screen.getByLabelText("Home market")).toHaveAccessibleDescription(
    "Only NSE is open for now.",
  );
  await user.click(country);
  expect(screen.getAllByRole("option").map((one) => one.textContent)).toEqual(["India"]);
  await user.click(screen.getByRole("option", { name: "India" }));
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText(/^Saved\./)).toBeVisible();
  expect(setCompanySettings).toHaveBeenCalledWith({ ...INDIAN, home_market: "NSE" });
});

it("fills in the rest when another country is chosen, once one is open", async () => {
  const american = { country: "US", currency: "USD", time_zone: "America/New_York" };
  const both: CompanySettings = {
    ...INDIA,
    markets: [
      ...INDIA.markets,
      { ...american, code: "NYSE", name: "New York Stock Exchange" },
      { ...american, code: "NASDAQ", name: "Nasdaq Stock Market" },
    ],
  };
  const setCompanySettings = vi
    .fn<HarnessApi["setCompanySettings"]>()
    .mockRejectedValueOnce(new ApiError("conflict", "Try again.", 409))
    .mockImplementation(async (change) => ({ ...both, ...change }));
  const { user } = show("admin", { getCompanySettings: async () => both, setCompanySettings });
  const pick = async (label: string, option: string) => {
    await user.click(await screen.findByRole("combobox", { name: label }));
    await user.click(screen.getByRole("option", { name: option }));
  };
  await pick("Country", "United States");
  await pick("Home market", "NASDAQ, Nasdaq Stock Market");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Try again.");
  await user.click(screen.getByRole("button", { name: "Save" }));
  expect(await screen.findByText(/^Saved\./)).toBeVisible();
  expect(setCompanySettings).toHaveBeenLastCalledWith({ ...american, home_market: "NASDAQ" });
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

const press = (name: string) => screen.findByRole("button", { name });

describe("US shares", () => {
  const off: UsShares = { on: false, available: true, why_not: null };

  it("are switched on and off by an admin, and everything is asked for again", async () => {
    let saved = off;
    const setUsShares = vi.fn<HarnessApi["setUsShares"]>(async (on) => (saved = { ...off, on }));
    const getCompanySettings = vi.fn(async () => INDIA);
    const { user } = show("admin", {
      getUsShares: async () => saved,
      setUsShares,
      getCompanySettings,
    });
    await user.click(await press("Switch US shares on"));
    expect(await screen.findByText(/^US shares are on\./)).toBeVisible();
    expect(getCompanySettings.mock.calls.length).toBeGreaterThan(1);
    await user.click(await press("Switch US shares off"));
    expect(await screen.findByText("US shares are off.")).toBeVisible();
    expect(setUsShares.mock.calls).toEqual([[true], [false]]);
  });

  it("ask for a new sign-in when the last one is too old", async () => {
    const { user } = show("admin", {
      getUsShares: async () => off,
      setUsShares: async () => {
        throw new ApiError("fresh_login_required", "Log in again.", 403);
      },
    });
    await user.click(await press("Switch US shares on"));
    expect(await screen.findByRole("form", { name: "Sign in again" })).toBeVisible();
    expect(await press("Switch US shares on")).toBeEnabled();
  });

  it.each([
    ["a server without them", "admin", { ...off, available: false, why_not: "Not here." }],
    ["a trader", "trader", off],
  ] as const)("are not offered on %s", async (_, role, shares) => {
    const getUsShares = vi.fn(async () => shares);
    show(role, { getUsShares });
    expect(await screen.findByRole("region", { name: "Your company" })).toBeVisible();
    if (role === "admin") await waitFor(() => expect(getUsShares).toHaveBeenCalled());
    expect(screen.queryByRole("region", { name: "US shares" })).toBeNull();
  });
});
