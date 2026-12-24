import { screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import type { HarnessApi } from "@/api/client";
import type { Backfill, DailySource } from "@/api/types";
import { renderPanel, signedInAs, signedInAsOperator } from "@/test/render";

import { CollectedPrices } from "./collected-prices";

const nse: DailySource = {
  source: "nse",
  synthetic: false,
  collecting: true,
  on_screen: true,
  last_complete_session: "2026-12-22",
  expected_session: "2026-12-22",
  late: false,
  gap_count: 2,
  gaps: [
    { day: "2026-12-21", status: "failed", detail: "The file is damaged." },
    { day: "2026-12-17", status: "missing", detail: null },
  ],
  rows: 2100,
  rejected_rows: 1,
  rejected: [{ line: 7, symbol: "INFY", reason: "a price is not positive" }],
  updated_at: "2026-12-22T13:00:00Z",
  problem: null,
};
const running: Backfill = {
  id: "nse_backfill:2026-01-01:2026-12-18",
  source: "nse",
  start: "2026-01-01",
  end: "2026-12-18",
  status: "running",
  stopping: false,
  sessions: 240,
  done: 60,
  not_ok: 1,
  error: null,
};
const backend = (extra: Partial<HarnessApi> = {}): Partial<HarnessApi> => ({
  ...signedInAsOperator(),
  getDailySources: async () => [nse],
  listBackfills: async () => [running],
  ...extra,
});

beforeEach(() => window.history.replaceState(null, "", "/"));

it("shows how far each source goes, and keeps the open one in the address", async () => {
  const { user } = renderPanel(<CollectedPrices />, backend(signedInAs("viewer")));
  expect(await screen.findByRole("row", { name: /^NSE/ })).toHaveTextContent(
    /shown in the app.*22 Dec 2026.*2.*2,100, 1 rejected/,
  );
  await user.click(screen.getByRole("button", { name: "NSE" }));
  const details = await screen.findByRole("region", { name: "Details of NSE" });
  expect(details).toHaveTextContent(/21 Dec 2026.*Failed: The file is damaged\./);
  expect(details).toHaveTextContent(/Line 7 \(INFY\): a price is not positive/);
  await waitFor(() => expect(window.location.search).toContain("data_source=nse"));
  // A viewer changes nothing.
  expect(screen.queryByRole("button", { name: /again|Load|Cancel/ })).toBeNull();
});

it("lets an operator retry a day, load a range and cancel", async () => {
  const startBackfill = vi.fn(async () => running);
  const cancelBackfill = vi.fn(async () => running);
  const { user } = renderPanel(<CollectedPrices />, backend({ startBackfill, cancelBackfill }));
  await user.click(await screen.findByRole("button", { name: "NSE" }));
  await user.click(await screen.findByRole("button", { name: "Try 17 Dec 2026 again" }));
  expect(startBackfill).toHaveBeenLastCalledWith({
    source: "nse",
    start: "2026-12-17",
    end: "2026-12-17",
  });
  await user.click(await screen.findByRole("button", { name: "Load all missing days" }));
  expect(startBackfill).toHaveBeenLastCalledWith({
    source: "nse",
    start: "2026-12-17",
    end: "2026-12-21",
  });
  await user.click(await screen.findByRole("button", { name: "Load" }));
  expect(screen.getByRole("alert")).toHaveTextContent("Pick the first and the last day.");
  expect(screen.getByRole("progressbar")).toHaveAttribute("value", "60");
  await user.click(screen.getByRole("button", { name: /^Cancel NSE/ }));
  expect(cancelBackfill).toHaveBeenCalledWith(running.id);
});

it("sends an operator to the switch while nothing is collected", async () => {
  renderPanel(
    <CollectedPrices />,
    backend({ getDailySources: async () => [], listBackfills: async () => [] }),
  );
  expect(await screen.findByRole("button", { name: "Collect NSE prices" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Collect BSE prices" })).toBeVisible();
});
