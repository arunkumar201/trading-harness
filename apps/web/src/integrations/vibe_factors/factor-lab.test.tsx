import { screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError } from "@/api/client";
import { factorRun } from "@/api/http/factor-shapes";
import type { FactorList, FactorRun } from "@/api/types";
import { renderPanel, signedInAs } from "@/test/render";

import FactorLab from "./factor-lab";

vi.mock("@/components/lines-chart", () => ({
  LinesChart: ({ label }: { label: string }) => <div role="img" aria-label={label} />,
}));

const ID = "a".repeat(32);
const CHOICES: FactorList = {
  factors: [
    { id: "roc20", name: "Rate of change", themes: ["momentum"], formula: "" },
    { id: "std20", name: "Volatility", themes: ["volatility"], formula: "" },
  ],
  sectors: ["Banks"],
  horizons: [1, 5, 20],
  max_stocks: 500,
};
const SENT = {
  id: ID,
  factor: "roc20",
  horizon: 5,
  sector: null,
  years: 3,
  stocks: 40,
  state: "done",
  error: null,
  created_at: "2026-12-24T05:00:00Z",
  result: {
    report: {
      ic_mean: 0.0123,
      ic_ir: 0.1,
      ic_positive_ratio: 0.55,
      observations: 700,
      t_stat: 4.2,
      observations_non_overlapping: 140,
      t_stat_non_overlapping: 1.9,
      stocks: 40,
      warnings: ["These prices are made up."],
      meta: { synthetic: true },
    },
    coverage: 0.98,
    days: [
      { date: "2026-11-30", ic: 0.1, average: null },
      { date: "2026-12-01", ic: 0.2, average: 0.15 },
    ],
  },
};
const DONE = factorRun(SENT, "");
const WAITING: FactorRun = { ...DONE, state: "queued", result: null };

beforeEach(() => window.history.replaceState(null, "", "/"));

it("starts a test from the form and opens it", async () => {
  const runs: FactorRun[] = [];
  const startFactorRun = vi.fn(async () => {
    runs.push(WAITING);
    return WAITING;
  });
  const { user } = renderPanel(<FactorLab />, {
    ...signedInAs("trader"),
    getFactors: async () => CHOICES,
    listFactorRuns: async () => ({ runs: [...runs], tried: 0 }),
    getFactorRun: async () => WAITING,
    startFactorRun,
  });
  expect(await screen.findByText("No factor tested yet")).toBeVisible();
  await user.selectOptions(screen.getByLabelText("Stocks"), "Banks");
  await user.selectOptions(screen.getByLabelText("Return over the next"), "20 sessions");
  await user.click(screen.getByRole("button", { name: "Test this factor" }));
  expect(startFactorRun).toHaveBeenCalledWith({
    factor: "roc20",
    horizon: 20,
    sector: "Banks",
    years: 3,
  });
  expect(await screen.findByRole("button", { name: "Stop this test" })).toBeVisible();
  // The address is written a moment after the screen changes.
  await waitFor(() => expect(window.location.search).toContain(`vibe_factors_run=${ID}`));
  expect(window.location.search).toContain("vibe_factors_sector=Banks");
});

it("judges by the honest t-stat, warns of luck and marks sample prices", async () => {
  renderPanel(<FactorLab />, {
    ...signedInAs("viewer"),
    getFactors: async () => CHOICES,
    listFactorRuns: async () => ({ runs: [{ ...DONE, result: null }], tried: 12 }),
    getFactorRun: async () => DONE,
  });
  const note = await screen.findByRole("note");
  expect(note).toHaveTextContent("This could easily be chance.");
  expect(note).toHaveTextContent("You have tested 12 factors.");
  expect(screen.getByText("1.90")).toBeVisible();
  expect(screen.getByText("98%")).toBeVisible();
  expect(screen.getByText("Sample data")).toBeVisible();
  expect(screen.getByRole("list", { name: "Warnings" })).toHaveTextContent("made up");
  expect(screen.getByRole("button", { name: "Test this factor" })).toBeDisabled();
});

it("says why a test was refused or failed", async () => {
  const { user } = renderPanel(<FactorLab />, {
    ...signedInAs("trader"),
    getFactors: async () => CHOICES,
    listFactorRuns: async () => ({ runs: [{ ...WAITING, state: "failed" }], tried: 1 }),
    getFactorRun: async () => ({ ...WAITING, state: "failed", error: "Not enough history." }),
    startFactorRun: () =>
      Promise.reject(new ApiError("too_many_requests", "Wait until one is done.", 429)),
  });
  expect(await screen.findByText(/Not enough history\./)).toBeVisible();
  await user.click(screen.getByRole("button", { name: "Test this factor" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Wait until one is done.");
});
