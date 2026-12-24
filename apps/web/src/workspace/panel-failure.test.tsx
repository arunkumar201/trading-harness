import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import { createSampleApi } from "@/api/sample";
import { renderPanel } from "@/test/render";

import { PanelView, type PanelId } from "./panels";
import { usePreferences } from "./preferences";

vi.mock("lightweight-charts", () => import("@/features/chart/fake-chart-library"));

const crash = vi.hoisted(() => ({ on: false }));
vi.mock("@/features/news", () => ({
  NewsPanel: () => {
    if (crash.on) throw new Error("A bug in the panel");
    return <p>The news</p>;
  },
}));

const IDS = [
  "watchlist",
  "screener",
  "chart",
  "positions",
  "performance",
  "orders",
  "risk",
  "alerts",
  "predictions",
  "backtests",
  "research",
  "news",
  "audit",
  "data",
  "trade",
  "chat",
] as const satisfies readonly PanelId[];

const SLOW = { timeout: 10_000 };

/** Every panel at once, on the sample backend with some of its methods replaced. */
async function openAll(methods: Partial<HarnessApi> = {}) {
  const api = createSampleApi({ storage: null, latencyMs: 0, tickMs: 60_000 });
  const view = renderPanel(
    IDS.map((id) => (
      <section key={id} data-testid={id}>
        <PanelView id={id} />
      </section>
    )),
    { ...api, ...methods },
  );
  await screen.findByTestId("chart-legend", {}, SLOW);
  return view;
}

const refuse = () => Promise.reject(new ApiError("unavailable", "It is down."));
const panel = (id: PanelId) => screen.getByTestId(id);
const failed = () => IDS.filter((id) => within(panel(id)).queryAllByRole("alert").length > 0);

beforeEach(() => {
  crash.on = false;
  usePreferences.setState(usePreferences.getInitialState(), true);
});

it("keeps every other panel when one crashes, and brings it back on a retry", async () => {
  vi.spyOn(console, "error").mockImplementation(() => {});
  crash.on = true;
  const { user } = await openAll();
  expect(panel("news")).toHaveTextContent("Something went wrong here.");
  await waitFor(() => expect(panel("orders")).toHaveTextContent("Filled"), SLOW);
  await waitFor(
    () => expect(within(panel("risk")).getAllByRole("meter")).not.toHaveLength(0),
    SLOW,
  );
  expect(failed()).toEqual(["news"]);
  crash.on = false;
  await user.click(within(panel("news")).getByRole("button", { name: "Try again" }));
  expect(panel("news")).toHaveTextContent("The news");
  expect(failed()).toEqual([]);
}, 30_000);

it.each([
  ["getRisk", ["risk"]],
  ["getPerformance", ["performance"]],
  ["getAudit", ["audit"]],
  ["getAccount", ["positions", "orders", "trade"]],
  ["getScreener", ["screener"]],
  ["getRegime", ["watchlist"]],
  ["getEvents", ["data"]],
  ["listBacktests", ["backtests"]],
  ["runTool", ["alerts", "predictions", "research"]],
  ["getForecasts", ["predictions"]],
] satisfies [keyof HarnessApi, PanelId[]][])(
  "shows a failed %s only in the panels that need it",
  async (method, expected) => {
    await openAll({ [method]: refuse });
    await waitFor(() => expect(failed()).toEqual(expected), SLOW);
    await act(async () => {});
    expect(failed()).toEqual(expected);
    for (const id of expected) expect(panel(id)).toHaveTextContent("It is down.");
  },
  30_000,
);
