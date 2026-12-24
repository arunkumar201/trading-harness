import { screen, waitFor, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { ResultCards } from "@/features/chat/cards";
import { renderPanel } from "@/test/render";
import { useIntents } from "@/workspace/preferences";

const row = {
  symbol: "SBIN",
  name: "State Bank",
  sector: "Banks",
  last: 98,
  change_pct: 1.2,
  volume: 5000,
  volume_ratio: 1.8,
  delivery_pct: 55,
  rsi_14: 60,
  sma_50: 90,
  high_52w: 100,
  low_52w: 50,
};
const data = {
  filters: { text: "", sector: "Banks", presets: ["near_high", "high_volume"] },
  sort: { key: "below_high", descending: false },
  matches: 12,
  total: 40,
  rows: [row],
};
const tool = (found: object) => ({
  call_id: "1",
  name: "screen_stocks",
  arguments: {},
  state: "done" as const,
  result: { summary: "", data: { ...found }, source: "Test", as_of: null, synthetic: true },
  error: null,
});

it("shows the filters that the words became, and opens them in the screener", async () => {
  window.history.replaceState(null, "", "/?screen_text=old&screen_presets=losers");
  const { user } = renderPanel(<ResultCards tools={[tool(data)]} />);
  const card = within(screen.getByRole("region", { name: "Screener filters" }));
  const chips = within(card.getByRole("list", { name: "Filters" })).getAllByRole("listitem");
  expect(chips.map(({ textContent }) => textContent)).toEqual([
    "Banks",
    "Near 52w high",
    "Volume over 1.5x usual",
  ]);
  expect(card.getByText("12 of 40 stocks match. These are the first 1")).toBeVisible();
  expect(card.getByText("Sample data")).toBeVisible();
  // The figure behind each filter stands beside the stock.
  expect(card.getAllByRole("row")[1]).toHaveTextContent(/SBIN.*98\.00.*1\.80x.*2\.00%/);

  await user.click(card.getByRole("button", { name: "Open in the screener" }));
  expect(useIntents.getState().panel).toEqual({ id: "screener" });
  await waitFor(() =>
    expect(Object.fromEntries(new URLSearchParams(window.location.search))).toEqual({
      screen_sector: "Banks",
      screen_presets: "near_high,high_volume",
      // The address writes the smallest first with a minus.
      screen_sort: "-below_high",
    }),
  );
});

it("draws no card for a filter that this version doesn't know", () => {
  const filters = { ...data.filters, presets: ["cheap"] };
  renderPanel(<ResultCards tools={[tool({ ...data, filters })]} />);
  expect(screen.queryByRole("region")).toBeNull();
});
