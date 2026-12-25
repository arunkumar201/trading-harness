import { screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { LeadRecord, LeadRecordRow, LeadResult, LeadTotal } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { LeadRecordView } from "./index";

const done = (horizon: number, return_pct: number, average_pct: number | null): LeadResult => ({
  horizon,
  status: "done",
  ended_on: "2026-12-22",
  return_pct,
  average_pct,
});
const without = (horizon: number, status: "open" | "no_result"): LeadResult => ({
  horizon,
  status,
  ended_on: null,
  return_pct: null,
  average_pct: null,
});
const makeRow = (symbol: string, extra: Partial<LeadRecordRow> = {}): LeadRecordRow => ({
  day: "2026-12-15",
  instrument_id: `NSE:${symbol}`,
  symbol,
  name: `${symbol} Limited`,
  rank: 1,
  rules: ["breakout"],
  close: "100.00",
  invalid_below: "94.00",
  broken: null,
  results: [],
  ...extra,
});
const makeTotal = (horizon: number, extra: Partial<LeadTotal> = {}): LeadTotal => ({
  horizon,
  finished: 0,
  open: 0,
  without_result: 0,
  beat_average: 0,
  mean_return_pct: null,
  mean_average_pct: null,
  enough: false,
  ...extra,
});

const ROWS = [
  makeRow("GAIN", { broken: false, results: [done(5, 3, 0.4), without(20, "open")] }),
  makeRow("LOSS", { broken: true, results: [done(5, -2, 0.4), without(20, "no_result")] }),
];
const TOTALS = [
  makeTotal(5, { finished: 2, beat_average: 1, mean_return_pct: 0.5, mean_average_pct: 0.4 }),
  makeTotal(20, { open: 1, without_result: 1 }),
];
const makeRecord = (extra: Partial<LeadRecord> = {}): LeadRecord => ({
  synthetic: false,
  needed: 100,
  count: 2,
  totals: TOTALS,
  rows: ROWS,
  evenings: { saved: 0, expected: 0, missing: [] },
  ...extra,
});
const show = (record: LeadRecord) =>
  renderPanel(<LeadRecordView />, { getLeadRecord: () => Promise.resolve(record) });
const rowOf = async (symbol: string) => {
  const button = await screen.findByRole("button", { name: `Open chart of ${symbol}` });
  return button.closest("tr");
};

const initial = usePreferences.getState();
afterEach(() => usePreferences.setState(initial, true));

it("lists finished and open leads, each beside the average stock", async () => {
  show(makeRecord());
  const gain = await rowOf("GAIN");
  expect(gain).toHaveTextContent("15 Dec 2026");
  expect(gain).toHaveTextContent("+3.00%");
  expect(gain).toHaveTextContent("Average +0.40%");
  expect(gain).toHaveTextContent("Not over");
  expect(await rowOf("LOSS")).toHaveTextContent("No result");
});

it("shows a loss as fully as a gain", async () => {
  show(makeRecord());
  const loss = await rowOf("LOSS");
  expect(loss).toHaveTextContent("-2.00%");
  expect(loss).toHaveTextContent("Average +0.40%");
  expect(loss).toHaveTextContent("Fell under ₹94.00");
  // A result of this one is still open, so the price may yet be broken.
  expect(await rowOf("GAIN")).toHaveTextContent("Over ₹94.00 so far");
});

it("totals each time span with its count and the average stock", async () => {
  show(makeRecord());
  const five = await screen.findByRole("region", { name: "After 5 sessions" });
  expect(five).toHaveTextContent("2 finished");
  expect(five).toHaveTextContent("+0.50%");
  expect(five).toHaveTextContent("+0.40%");
  expect(five).toHaveTextContent("1 of 2");
  const twenty = screen.getByRole("region", { name: "After 20 sessions" });
  expect(twenty).toHaveTextContent("0 finished, 1 not over, 1 without a result");
});

it("says when there are too few results to judge by", async () => {
  const { unmount } = show(makeRecord());
  expect(await screen.findAllByText(/^Too few results to judge/)).toHaveLength(2);
  expect(screen.getByText("Too few results to judge: 2 of the 100 it takes.")).toBeVisible();
  unmount();
  show(makeRecord({ totals: [makeTotal(5, { finished: 120, enough: true })] }));
  await screen.findByRole("region", { name: "After 5 sessions" });
  expect(screen.queryByText(/Too few/)).not.toBeInTheDocument();
});

it("counts the evenings that saved a list and names the missed ones", async () => {
  show(
    makeRecord({ evenings: { saved: 12, expected: 14, missing: ["2026-01-09", "2026-01-06"] } }),
  );
  expect(
    await screen.findByText("12 of 14 evenings saved, missing: 9 Jan 2026, 6 Jan 2026."),
  ).toBeVisible();
});

it("says so when no evening was missed, also before the first lead", async () => {
  const evenings = { saved: 3, expected: 3, missing: [] };
  show(makeRecord({ totals: [], rows: [], count: 0, evenings }));
  expect(await screen.findByText("3 of 3 evenings saved.")).toBeVisible();
});

it("lists leads whose results are not worked out yet", async () => {
  show(makeRecord({ totals: [], rows: [makeRow("NEW")], count: 1 }));
  expect(await rowOf("NEW")).toHaveTextContent("15 Dec 2026");
  expect(screen.getByText("No results are worked out yet.")).toBeVisible();
});

it("says when the table holds only the newest of all leads", async () => {
  show(makeRecord({ count: 240 }));
  expect(await screen.findByText(/The newest 2 of 240 leads/)).toBeVisible();
});

it("has an answer for no leads at all", async () => {
  show(makeRecord({ totals: [], rows: [], count: 0 }));
  expect(await screen.findByText("No past leads yet")).toBeVisible();
  expect(screen.queryByRole("table")).not.toBeInTheDocument();
});

it("marks sample results, and only those", async () => {
  const { unmount } = show(makeRecord({ synthetic: true }));
  expect(await screen.findByText("Sample data")).toBeVisible();
  unmount();
  show(makeRecord());
  await screen.findByRole("table");
  expect(screen.queryByText("Sample data")).not.toBeInTheDocument();
});

it("opens the chart of a past lead", async () => {
  const { user } = show(makeRecord());
  const table = await screen.findByRole("table");
  await user.click(within(table).getByRole("button", { name: "Open chart of LOSS" }));
  expect(usePreferences.getState().symbol).toBe("LOSS");
});

it("offers another try when loading fails", async () => {
  const getLeadRecord = vi
    .fn<HarnessApi["getLeadRecord"]>()
    .mockRejectedValueOnce(new ApiError("down", "The backend is down."))
    .mockResolvedValueOnce(makeRecord());
  const { user } = renderPanel(<LeadRecordView />, { getLeadRecord });
  expect(await screen.findByText("The backend is down.")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("table")).toBeVisible();
});
