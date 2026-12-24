import { screen, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { EventLink, ImpactsData, LinkedEvent } from "@/api/types";
import { renderPanel } from "@/test/render";
import { usePreferences } from "@/workspace/preferences";

import { NewsPanel } from "./index";
import { useNewsSettings } from "./settings";

const link = (extra: Partial<EventLink> = {}): EventLink => ({
  basis: "rule",
  rule_ids: ["crude-ioc"],
  what: "crude oil up",
  reason: "fuel retailers buy crude",
  direction: -1,
  strength: "high",
  source: "https://example.com/why",
  stocks: ["IOC"],
  stocks_total: 1,
  stocks_without_prices: [],
  ...extra,
});
const event = (title: string, links: EventLink[], url: string | null = null): LinkedEvent => ({
  id: title,
  title,
  source: "Test Wire",
  url,
  country: null,
  occurred_at: "2026-12-22T05:00:00Z",
  links,
});
const answer = (events: LinkedEvent[], meta: Partial<ImpactsData["meta"]> = {}): ImpactsData => ({
  events,
  note: "These links come from rules written by hand.",
  meta: {
    source: "Test news",
    as_of: "2026-12-22",
    synthetic: false,
    stocks_synthetic: false,
    detail: "0 of 13 headlines could touch a stock.",
    ...meta,
  },
});

async function open(getImpacts: HarnessApi["getImpacts"]) {
  const view = renderPanel(<NewsPanel />, { getImpacts });
  await view.user.click(screen.getByRole("radio", { name: "Stock impacts" }));
  return view;
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
  useNewsSettings.setState({ stocks: "all" });
  usePreferences.setState(usePreferences.getInitialState(), true);
});

it("says for each headline which stocks, which way, how strongly and why", async () => {
  await open(() =>
    Promise.resolve(
      answer([
        event("Crude jumps", [
          link({ stocks_total: 3, stocks_without_prices: ["BPCL"] }),
          link({ rule_ids: ["b"], direction: 1, strength: "medium", stocks: ["ONGC"] }),
          link({ rule_ids: ["c"], direction: 0, strength: "low", stocks: ["RELIANCE"] }),
        ]),
      ]),
    ),
  );
  const links = within(await screen.findByRole("list", { name: "Links" })).getAllByRole("listitem");
  expect(links).toHaveLength(3);
  expect(links[0]).toHaveTextContent(
    /Could weigh on\s?IOC NSE.*and 2 more.*BPCL \(no prices here\)/,
  );
  expect(links[0]).toHaveTextContent("Strong link");
  expect(links[0]).toHaveTextContent("Headline: crude oil upRule: fuel retailers buy crude");
  expect(links[1]).toHaveTextContent(/Could help\s?ONGC/);
  expect(links[2]).toHaveTextContent(/Could go either way for\s?RELIANCE/);
  expect(screen.getByText("Rule-based links, not forecasts")).toBeVisible();
  expect(screen.getByText("Rule, not a forecast")).toBeVisible();
  expect(screen.getByText(/^These links come from rules written by hand\./)).toBeVisible();
  expect(screen.queryByText(/^Sample/)).not.toBeInTheDocument();
});

it("shows a headline as plain text and links only to https", async () => {
  const title = `<img src=x onerror="alert(1)">`;
  const { container } = await open(() =>
    Promise.resolve(answer([event(title, [link({ source: null })], "javascript:alert(1)")])),
  );
  expect(await screen.findByText(title)).toBeVisible();
  expect(container.querySelector("img")).toBeNull();
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

it("narrows to the stock on the chart, and back when that stock isn't known", async () => {
  const getImpacts = vi.fn<HarnessApi["getImpacts"]>((ticker) =>
    ticker === null
      ? Promise.resolve(answer([event("Crude jumps", [link()])]))
      : Promise.reject(new ApiError("unknown_symbol", "There is no such stock.", 404)),
  );
  const { user } = await open(getImpacts);
  await screen.findByText("Crude jumps");
  await user.click(screen.getByRole("combobox", { name: "Stocks" }));
  await user.click(await screen.findByRole("option", { name: "Only RELIANCE" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("There is no such stock.");
  expect(getImpacts).toHaveBeenLastCalledWith("RELIANCE", expect.anything());
  await user.click(screen.getByRole("combobox", { name: "Stocks" }));
  await user.click(await screen.findByRole("option", { name: "All stocks" }));
  expect(await screen.findByText("Crude jumps")).toBeVisible();
});

it("names the parts that are made up, and says when nothing links", async () => {
  const both = await open(() =>
    Promise.resolve(answer([], { synthetic: true, stocks_synthetic: true })),
  );
  expect(await screen.findByText("No headline links to a stock now")).toBeVisible();
  expect(screen.getByText("0 of 13 headlines could touch a stock.")).toBeVisible();
  expect(screen.getByText("Sample headlines")).toBeVisible();
  expect(screen.getByText("Sample stocks")).toBeVisible();
  both.unmount();

  await open(() => Promise.resolve(answer([], { stocks_synthetic: true })));
  expect(await screen.findByText("Sample stocks")).toBeVisible();
  expect(screen.queryByText("Sample headlines")).not.toBeInTheDocument();
});

it("keeps one view open and changes it with the arrow keys", async () => {
  const { user } = await open(() => Promise.resolve(answer([])));
  const impacts = screen.getByRole("radio", { name: "Stock impacts" });
  await user.click(impacts);
  expect(impacts).toBeChecked();
  await user.keyboard("{ArrowRight}{Enter}");
  expect(screen.getByRole("radio", { name: "Announcements" })).toBeChecked();
});
