import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import type { MacroDetail, MacroMeta, MacroSeries } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import MacroPanel from "./macro-panel";

vi.mock("@/components/lines-chart", () => ({
  LinesChart: ({ label, points }: { label: string; points: unknown[] }) => (
    <figure aria-label={label}>{points.length} points</figure>
  ),
}));

const meta: MacroMeta = {
  source: "FRED, through OpenBB",
  notice: "Not endorsed by the bank.",
  terms_url: "https://fred.stlouisfed.org/docs/api/terms_of_use.html",
  synthetic: false,
};
const brent: MacroSeries = {
  id: "DCOILBRENTEU",
  title: "Brent crude",
  group: "commodities",
  unit: "US$ a barrel",
  every: "day",
  owner: "EIA",
  day: "2026-12-21",
  value: 71.5,
  previous: 72.25,
  recent: [70, 72.25, 71.5],
  old: false,
};
const cpi: MacroSeries = {
  ...brent,
  id: "CPIAUCSL",
  title: "US consumer prices",
  group: "inflation",
  day: null,
  value: null,
  previous: null,
  recent: [],
};
const detail: MacroDetail = {
  series: brent,
  points: [
    { date: "2026-12-18", value: 72.25 },
    { date: "2026-12-21", value: 71.5 },
  ],
  corrected: 1,
  links: [
    {
      symbol: "IOC",
      sector: null,
      when_up: "down",
      strength: "high",
      reason: "fuel retailer can't always pass costs on",
      source_url: "https://example.com/why",
    },
  ],
  meta,
};
const backend = (extra: Partial<HarnessApi> = {}): Partial<HarnessApi> => ({
  getMacroSeries: async () => ({ series: [brent, cpi], meta }),
  getMacroDetail: async () => detail,
  listInstruments: async () => ({
    instruments: [],
    meta: { ...meta, as_of: "", issues: [] } as never,
  }),
  ...extra,
});
const search = () => Object.fromEntries(new URLSearchParams(window.location.search));

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  usePreferences.setState(usePreferences.getInitialState(), true);
});

it("lists the series and leads from one to the stocks it bears on", async () => {
  const getMacroDetail = vi.fn(async () => detail);
  const { user } = renderPanel(<MacroPanel />, backend({ getMacroDetail }));
  expect(await screen.findByRole("row", { name: /^Brent crude/ })).toHaveTextContent(
    /71\.50.*−0\.75.*21 Dec 2026/,
  );
  expect(screen.getByRole("row", { name: /^US consumer prices/ })).toHaveTextContent(
    /No value yet.*Waiting for the first collection/,
  );
  expect(screen.getByText("Not endorsed by the bank.")).toBeVisible();

  await user.click(screen.getByRole("button", { name: "Brent crude" }));
  const links = await screen.findByRole("region", { name: "Stocks it bears on" });
  expect(links).toHaveTextContent(/IOC.*Could lose \(high link\)/);
  expect(screen.getByRole("figure")).toHaveTextContent("2 points");
  expect(screen.getByText(/1 of these values were corrected/)).toBeVisible();
  await waitFor(() => expect(search()).toEqual({ openbb_series: "DCOILBRENTEU" }));

  await user.click(screen.getByRole("radio", { name: "5 years" }));
  await waitFor(() =>
    expect(getMacroDetail).toHaveBeenLastCalledWith("DCOILBRENTEU", 1825, expect.anything()),
  );
  await user.click(within(links).getByRole("button", { name: /IOC/ }));
  expect(usePreferences.getState().symbol).toContain("IOC");
  await user.click(screen.getByRole("button", { name: "All series" }));
  expect(await screen.findByRole("row", { name: /^Brent crude/ })).toBeVisible();
});

it("opens the kind of the address, and says when nothing of it is collected", async () => {
  window.history.replaceState(null, "", "/?openbb_group=india");
  const { user } = renderPanel(<MacroPanel />, backend());
  await screen.findByText("No series of this kind is collected");
  await user.click(screen.getByRole("radio", { name: "Oil and gas" }));
  expect(await screen.findByRole("row", { name: /^Brent crude/ })).toBeVisible();
  expect(screen.queryByText("US consumer prices")).toBeNull();
});

it("says why it can't show them", async () => {
  renderPanel(
    <MacroPanel />,
    backend({
      getMacroSeries: async () => {
        throw new ApiError("unavailable", "The database is away.");
      },
    }),
  );
  expect(await screen.findByRole("alert")).toHaveTextContent("The database is away.");
});

it("marks the sample as made up", async () => {
  renderPanel(<MacroPanel />, createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 }));
  expect(await screen.findByText("Sample data")).toBeVisible();
  expect(screen.getByText("All of these numbers are made up.")).toBeVisible();
});
