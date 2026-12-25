import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { ApiError } from "@/api/client";
import type { ToolResult } from "@/api/types";
import { renderPanel } from "@/test/render";

import WorldMarkets from "./world-markets";

const answer = (extra: object = {}): ToolResult => ({
  summary: "3 world market quotes from WorldMonitor.",
  source: "WorldMonitor",
  as_of: "2026-12-22T05:00:00Z",
  synthetic: false,
  data: {
    quotes: [
      { symbol: "GC=F", name: "Gold", asset_class: "commodity", price: 4100.5, change_pct: 0.4 },
      { symbol: "^GSPC", name: "S&P 500", asset_class: "equity", price: 7000, change_pct: -1.2 },
      { symbol: "XYZ", name: null, asset_class: "commodity", price: 3, change_pct: null },
    ],
    sentiment: { score: 41.6, label: "Fear" },
    health: "ok",
    ...extra,
  },
});
const rows = () =>
  within(screen.getByRole("table"))
    .getAllByRole("rowheader")
    .map(({ textContent }) => textContent);

beforeEach(() => window.history.replaceState(null, "", "/"));

it("narrows and orders the prices, and keeps both in the address", async () => {
  const { user } = renderPanel(<WorldMarkets />, { runTool: async () => answer() });
  await screen.findByRole("table");
  expect(rows()).toEqual(["GoldGC=F", "S&P 500^GSPC", "XYZ"]);
  expect(screen.getByText(/Fear and greed: 42 of 100/)).toBeVisible();
  await user.selectOptions(screen.getByRole("combobox", { name: "Order" }), "falls");
  expect(rows()).toEqual(["S&P 500^GSPC", "GoldGC=F", "XYZ"]);
  await user.click(screen.getByRole("radio", { name: "Commodities" }));
  expect(rows()).toEqual(["GoldGC=F", "XYZ"]);
  await waitFor(() =>
    expect(window.location.search).toBe("?worldmonitor_sort=falls&worldmonitor_kind=commodity"),
  );
});

it("opens as the address says, and offers all when nothing fits", async () => {
  window.history.replaceState(null, "", "/?worldmonitor_kind=crypto");
  const { user } = renderPanel(<WorldMarkets />, { runTool: async () => answer() });
  await screen.findByText("No price of this kind");
  await user.click(screen.getByRole("button", { name: "Show all" }));
  expect(rows()).toHaveLength(3);
});

it("says when the prices are old, and when there are none", async () => {
  const { unmount } = renderPanel(<WorldMarkets />, {
    runTool: async () => answer({ health: "degraded" }),
  });
  expect(await screen.findByText("These prices may be old.")).toBeVisible();
  unmount();
  renderPanel(<WorldMarkets />, {
    runTool: async () => {
      throw new ApiError("tool_error", "WorldMonitor stopped answering.");
    },
  });
  expect(await screen.findByRole("alert")).toHaveTextContent("WorldMonitor stopped answering.");
});
