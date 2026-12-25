import { screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import type { HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import type { BacktestRun } from "@/api/types";
import { renderPanel } from "@/test/render";

import { DetailDrawer } from "./detail-drawer";

const sample = createSampleApi({ storage: null, latencyMs: 0 });

beforeEach(() => history.replaceState(null, "", "/"));

function open(kind: string, id: string, methods: Partial<HarnessApi> = {}) {
  history.replaceState(null, "", `/?drawer=${kind}&drawer_id=${id}`);
  return renderPanel(<DetailDrawer />, { ...sample, ...methods });
}

it.each([
  ["shadow", "On trial"],
  ["candidate", "Not in use"],
  ["active", null],
] as const)("marks the forecast of a model that is %s", async (stage, mark) => {
  open("symbol", "TCS", {
    getForecasts: async (symbol, horizon) => {
      const found = await sample.getForecasts(symbol, horizon);
      return { ...found, models: found.models.map((model) => ({ ...model, stage })) };
    },
  });
  const row = (await screen.findByText("Gain probability")).parentElement;
  if (mark) expect(row).toHaveTextContent(mark);
  else expect(row).not.toHaveTextContent(/trial|use/);
});

it("shows what happened to the stock", async () => {
  open("symbol", "RELIANCE");
  const list = await screen.findByRole("list", { name: "What happened" });
  expect(list).toHaveTextContent("Sample: New storage site opens ahead of plan");
});

async function runWith(change: (run: BacktestRun) => void): Promise<BacktestRun> {
  const { run } = await sample.startBacktest({
    strategy: "momentum",
    symbols: null,
    start: null,
    end: null,
    lookback: 126,
    top_n: 5,
    rebalance_days: 21,
    initial_capital: 1_000_000,
    costs: "zerodha",
    slippage_bps: 5,
  });
  if (!run) throw new Error("The sample gives the run at once");
  change(run);
  return run;
}

it("shows the days a backtest covered, and says how many warnings it leaves out", async () => {
  const run = await runWith(({ report }) => {
    report.warnings = ["One.", "Two.", "Three.", "Four.", "Five.", "Six."];
  });
  open("backtest", run.id, { getBacktest: async () => run, listBacktestJobs: async () => [] });
  expect(await screen.findByText("Four.")).toBeVisible();
  expect(screen.queryByText("Five.")).toBeNull();
  expect(screen.getByText("2 more in the full backtest.")).toBeVisible();
  const [first, last] = [run.report.equity[0], run.report.equity.at(-1)];
  expect(first && last).toBeTruthy();
  await waitFor(() =>
    expect(screen.getByText(/symbols$/)).toHaveTextContent(/^\d+ \w+ \d{4} – \d+ \w+ \d{4} ·/),
  );
});
