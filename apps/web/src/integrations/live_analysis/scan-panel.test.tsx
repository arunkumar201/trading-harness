import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { Scan, ScanRow } from "@/api/http/analysis-shapes";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import ScanPanel from "./scan-panel";

const row = (symbol: string, extra: Partial<ScanRow> = {}): ScanRow => ({
  instrument: `NSE:${symbol}`,
  name: `${symbol} Limited`,
  sector: "Banks",
  price: 100,
  change_pct: 1,
  score: 80,
  signal: "strong_buy",
  trend: "strong_up",
  rsi: 55,
  volume_ratio: null,
  pattern: null,
  pattern_direction: null,
  ...extra,
});
const page = (rows: ScanRow[], extra: Partial<Scan> = {}): Scan => ({
  rows,
  total: rows.length,
  read: 10,
  stocks: 12,
  loading: false,
  sectors: ["Banks", "Energy"],
  session: "2026-12-22",
  price_time: null,
  live: false,
  synthetic: true,
  source: "Test",
  score_version: "1",
  score_tested: false,
  ...extra,
});

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  usePreferences.setState({ symbol: "TCS" });
});

it("lists readings in neutral words, sorts on the server and selects a stock", async () => {
  const scanReadings = vi.fn<HarnessApi["scanReadings"]>(async () =>
    page([row("INFY"), row("TCS", { signal: "strong_sell", trend: "down", score: 12 })]),
  );
  const { user, container } = renderPanel(<ScanPanel />, { scanReadings });
  const table = within(await screen.findByRole("table", { name: "Technical scan" }));
  expect(table.getByText("Strong up reading")).toBeInTheDocument();
  expect(table.getByText("Strong down reading")).toBeInTheDocument();
  expect(container.textContent).not.toMatch(/\b(buy|sell)\b/i);
  expect(screen.getByText(/version 1, not tested yet/)).toBeVisible();
  expect(screen.getByText(/2 have too little history/)).toBeVisible();

  await user.click(table.getByRole("button", { name: "RSI" }));
  await waitFor(() =>
    expect(scanReadings).toHaveBeenLastCalledWith(
      expect.objectContaining({ sort: "rsi", descending: true, offset: 0 }),
      expect.anything(),
    ),
  );
  await waitFor(() => expect(window.location.search).toContain("live_analysis_sort=rsi"));

  await user.click(await screen.findByRole("button", { name: /INFY/ }));
  expect(usePreferences.getState().symbol).toBe("INFY");
  await user.click(screen.getByRole("radio", { name: "INFY" }));
  expect(screen.getByRole("region", { name: "Technical reading of INFY" })).toBeVisible();
});

it("asks for the next page and leaves out a stock that is on both", async () => {
  const scanReadings = vi.fn<HarnessApi["scanReadings"]>(async ({ offset }) =>
    offset === 0
      ? page([row("INFY"), row("TCS")], { total: 4 })
      : page([row("TCS"), row("WIPRO")], { total: 4 }),
  );
  const { user } = renderPanel(<ScanPanel />, { scanReadings });
  await user.click(await screen.findByRole("button", { name: "Show more stocks" }));
  expect(await screen.findByRole("button", { name: /WIPRO/ })).toBeVisible();
  expect(screen.getAllByRole("button", { name: /TCS/ })).toHaveLength(1);
});

it("offers to clear filters that nothing fits, and to try again after an error", async () => {
  window.history.replaceState(null, "", "/?live_analysis_trend=up");
  const scanReadings = vi
    .fn<HarnessApi["scanReadings"]>()
    .mockRejectedValueOnce(new ApiError("internal", "It broke.", 500))
    .mockImplementation(async ({ trend }) => page(trend ? [] : [row("INFY")]));
  const { user } = renderPanel(<ScanPanel />, { scanReadings });
  expect(await screen.findByText("It broke.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  await user.click(await screen.findByRole("button", { name: "Clear filters" }));
  expect(await screen.findByRole("button", { name: /INFY/ })).toBeVisible();
});
