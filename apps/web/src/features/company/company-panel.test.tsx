import { act, screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { testApi } from "@/api/sample/testing";
import type { CompanyAccounts } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { CompanyPanel } from "./index";

beforeEach(() => {
  usePreferences.setState({ symbol: "TCS" });
  window.history.replaceState(null, "", "/");
});

const { getCompanyAccounts } = testApi();
const show = (get: HarnessApi["getCompanyAccounts"] = getCompanyAccounts) =>
  renderPanel(<CompanyPanel />, { getCompanyAccounts: get });
const table = (name: RegExp) => screen.findByRole("table", { name });

const cells = (row?: HTMLElement) =>
  within(row as HTMLElement)
    .getAllByRole("cell")
    .map((cell) => cell.textContent);

const FIRST = "2026-11-04T12:00:00Z";
const ACCOUNTS: CompanyAccounts = {
  symbol: "TCS",
  basis: "consolidated",
  currency: "INR",
  unit: "crore",
  quarters: [
    {
      period_end: "2026-09-30",
      results: {
        published_at: "2026-12-14T12:00:00Z",
        first_published_at: FIRST,
        sales: "123456.70",
        sales_growth: "-0.0250",
        net_profit: "-12.00",
        net_margin: null,
      },
      balance: {
        published_at: FIRST,
        first_published_at: FIRST,
        debt: null,
        debt_to_equity: null,
        cash: "0.00",
      },
    },
    { period_end: "2026-06-30", results: null, balance: null },
  ],
  years: [],
  meta: { source: "Test accounts", as_of: FIRST, synthetic: false, issues: ["One is wrong."] },
};

it("shows sales, profit, debt and cash with the day each became public", async () => {
  show(async () => ACCOUNTS);
  const rows = within(await table(/^Accounts of TCS by quarter, in ₹ crore$/)).getAllByRole("row");
  expect(cells(rows[1])).toEqual([
    "1,23,456.70",
    "-2.50%",
    "-12.00",
    "Not known",
    "Not known",
    "Not known",
    "0.00",
    "Results 4 Nov 2026, corrected 14 Dec 2026Debt and cash 4 Nov 2026",
  ]);
  // Nothing is known of the period before, and nothing reads as zero.
  expect(cells(rows[2])).toEqual(Array.from({ length: 8 }, () => "Not known"));
  expect(screen.getByText("One is wrong.")).toBeVisible();
  expect(screen.queryByText("Sample data")).toBeNull();
});

it("marks made-up figures, and follows the stock and the choice of periods", async () => {
  const { user } = show();
  await table(/^Accounts of TCS by quarter/);
  expect(screen.getByText("Sample data")).toBeVisible();
  expect(screen.getByText(/Sample accounts \(made up\)/)).toBeVisible();
  await user.click(screen.getByRole("radio", { name: "Years" }));
  await table(/^Accounts of TCS by year/);
  expect(window.location.search).toBe("?company=years");
  act(() => usePreferences.setState({ symbol: "BSE:ITC" }));
  await table(/^Accounts of ITC by year/);
});

it("says when a company has no accounts, and tries again after an error", async () => {
  const none = { ...ACCOUNTS, quarters: [], currency: null, unit: null, basis: null };
  const get = vi
    .fn<HarnessApi["getCompanyAccounts"]>()
    .mockRejectedValueOnce(new ApiError("unavailable", "It is down."))
    .mockResolvedValue(none);
  const { user } = show(get);
  expect(screen.getByRole("status")).toHaveTextContent("Loading the accounts");
  expect(await screen.findByRole("alert")).toHaveTextContent("It is down.");
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("No accounts of TCS by quarter")).toBeVisible();
});
