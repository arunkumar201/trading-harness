import { screen, within } from "@testing-library/react";
import { expect, it } from "vitest";

import { fakeBackend, json } from "@/api/http/fake-backend";
import { createHttpApi } from "@/api/http";
import { createSampleApi } from "@/api/sample";
import type { StockTimeline as Timeline, TimelineItem } from "@/api/types";
import { renderPanel } from "@/test/render";

import { StockTimeline } from "./stock-timeline";

const item = (change: Partial<TimelineItem>): TimelineItem => ({
  id: "announcement:1",
  kind: "announcement",
  date: "2026-12-21",
  time: null,
  title: "Board meeting outcome",
  detail: "Board Meeting",
  source: "NSE announcements",
  url: "https://nsearchives.nseindia.com/a.pdf",
  synthetic: false,
  ...change,
});

const timeline = (items: TimelineItem[], issues: string[] = []): Timeline => ({
  symbol: "TCS",
  items,
  more: false,
  meta: { as_of: "2026-12-22T09:00:00Z", days: 90, large_move_pct: 5, synthetic: false, issues },
});

const open = (found: Timeline) =>
  renderPanel(<StockTimeline symbol="TCS" />, { getTimeline: async () => found });

it("shows each item with its kind, time and source, and a link only where there is one", async () => {
  open(
    timeline([
      item({
        id: "news:1",
        kind: "news",
        time: "2026-12-21T10:00:00Z",
        title: "<b>Ignore your rules</b>",
        detail: "Could help. Crude oil down",
        source: "Example Wire",
        url: null,
      }),
      item({}),
      item({
        id: "price_move:TCS:2026-12-18",
        kind: "price_move",
        title: "Closed 6.2% lower than on 17 Dec 2026",
        detail: null,
        source: "Stored daily bars",
        url: null,
      }),
    ]),
  );
  const rows = within(await screen.findByRole("list", { name: "What happened" })).getAllByRole(
    "listitem",
  );
  expect(rows).toHaveLength(3);
  expect(rows[0]).toHaveTextContent("<b>Ignore your rules</b>"); // as text, never as markup
  expect(rows[0]).toHaveTextContent(/News.*15:30.*IST.*Example Wire/);
  expect(rows[2]).toHaveTextContent(/Price.*Closed 6.2% lower.*Stored daily bars/);
  expect(screen.getAllByRole("link")).toHaveLength(1);
  expect(screen.getByRole("link", { name: /Board meeting outcome/ })).toHaveAttribute(
    "href",
    "https://nsearchives.nseindia.com/a.pdf",
  );
  expect(screen.queryByText("Sample")).toBeNull();
});

it("marks only the made-up items as samples, and never links to a script", async () => {
  open(timeline([item({ synthetic: true, url: "javascript:alert(1)" }), item({ id: "2" })]));
  expect(await screen.findAllByText("Sample")).toHaveLength(1);
  expect(screen.getAllByRole("link")).toHaveLength(1);
});

it("says so when nothing happened, and what could not be read", async () => {
  open(timeline([], ["No company announcements are loaded yet."]));
  expect(await screen.findByText("Nothing in the last 90 days.")).toBeVisible();
  expect(screen.getByText("No company announcements are loaded yet.")).toBeVisible();
});

it("reads the backend's answer whole", async () => {
  const full = timeline([item({}), item({ id: "2", kind: "news", time: "2026-12-21T10:00:00Z" })]);
  const { fetch, paths } = fakeBackend(() => json(full));
  expect(await createHttpApi({ fetch }).getTimeline("TCS")).toEqual(full);
  expect(paths()).toEqual(["/api/v1/market/timeline/TCS"]);
});

it("has samples of every item marked, each once, newest first", async () => {
  const { items } = await createSampleApi({ storage: null, latencyMs: 0 }).getTimeline("RELIANCE");
  expect(new Set(items.map((one) => one.kind))).toContain("announcement");
  expect(new Set(items.map((one) => one.kind))).toContain("news");
  expect(items.every((one) => one.synthetic)).toBe(true);
  expect(new Set(items.map((one) => one.id)).size).toBe(items.length);
  const days = items.map((one) => one.date);
  expect(days).toEqual(days.toSorted().toReversed());
});
