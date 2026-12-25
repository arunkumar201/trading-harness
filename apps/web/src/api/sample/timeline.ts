import { indiaDay } from "@/lib/india-day";

import { ApiError } from "../client";
import type { StockTimeline, TimelineItem } from "../types";
import { sampleAnnouncements } from "./announcements";
import { sampleEvents } from "./events";
import { dailyBars } from "./market/bars";
import type { SampleMarket } from "./market/market";

const DAYS = 90;
const LARGE_MOVE_PCT = 5;
const DAY_MS = 86_400_000;
const COULD = {
  up: "Could help",
  down: "Could weigh on it",
  unclear: "Could go either way",
} as const;

const dayOf = (seconds: number): string => new Date(seconds * 1000).toISOString().slice(0, 10);

/** Joins the other samples as the backend joins its own sources, so every item is made up. */
export function sampleTimeline(market: SampleMarket, symbol: string): StockTimeline {
  if (!market.has(symbol)) {
    throw new ApiError("unknown_symbol", `${symbol} is not in the sample market.`, 404);
  }
  const { announcements, meta } = sampleAnnouncements(market, symbol);
  const { events } = sampleEvents(market.session, Infinity, { symbols: [symbol] });
  const bars = dailyBars(market, symbol);
  const items: TimelineItem[] = [
    ...announcements.map((item) => ({
      id: `announcement:${item.date}:${item.subject}`,
      kind: "announcement" as const,
      date: item.date,
      time: null,
      title: item.subject,
      detail: item.category,
      source: meta.source,
      url: null,
      synthetic: true,
    })),
    ...events.map(({ id, available_at: time, title, impacts, source }) => ({
      id: `news:${id}`,
      kind: "news" as const,
      date: indiaDay(Date.parse(time)),
      time,
      title,
      detail: impacts[0] ? `${COULD[impacts[0].direction]}. ${impacts[0].reason}` : null,
      source,
      url: null,
      synthetic: true,
    })),
    ...bars.flatMap((bar, i): TimelineItem[] => {
      const before = bars[i - 1];
      const change = before ? (bar.close / before.close - 1) * 100 : 0;
      if (!before || Math.abs(change) < LARGE_MOVE_PCT) return [];
      const way = change > 0 ? "higher" : "lower";
      return [
        {
          id: `price_move:${symbol}:${dayOf(bar.time)}`,
          kind: "price_move",
          date: dayOf(bar.time),
          time: null,
          title: `Closed ${Math.abs(change).toFixed(1)}% ${way} than the day before`,
          detail: null,
          source: "Sample prices",
          url: null,
          synthetic: true,
        },
      ];
    }),
  ];
  const now = bars.at(-1)?.time ?? 0;
  const first = new Date(now * 1000 - DAYS * DAY_MS).toISOString().slice(0, 10);
  return {
    symbol,
    items: items
      .filter((item) => item.date >= first)
      .sort((a, b) => `${b.date} ${b.time ?? ""}`.localeCompare(`${a.date} ${a.time ?? ""}`, "en")),
    more: false,
    meta: {
      as_of: new Date(now * 1000).toISOString(),
      days: DAYS,
      large_move_pct: LARGE_MOVE_PCT,
      synthetic: true,
      issues: ["Everything here is made up."],
    },
  };
}
