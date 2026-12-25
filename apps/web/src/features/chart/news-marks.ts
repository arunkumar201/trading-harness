import type { Bar, EventsData, Timeframe } from "@/api/types";

import { barForTrade } from "./trades";

export interface NewsItem {
  /** Outside text. Show it as text and nothing else. */
  title: string;
  at: string;
}

/** Titles by the time of the bar they belong to. */
export type NewsByBar = ReadonlyMap<number, readonly string[]>;

/** A story without a time of its own stands where this app first had it. */
export const newsItems = ({ events, meta }: EventsData): NewsItem[] =>
  events.map(({ title, occurred_at, available_at }) => ({
    // The chart has no other place to say that a headline is made up.
    title: meta.synthetic && !title.startsWith("Sample: ") ? `Sample: ${title}` : title,
    at: occurred_at ?? available_at,
  }));

/** Like an order, news from after hours goes to the next bar, when the price could first react. */
export function newsByBar(
  news: readonly NewsItem[],
  bars: readonly Bar[],
  timeframe: Timeframe,
): NewsByBar {
  const found = new Map<number, string[]>();
  for (const { title, at } of news) {
    const time = barForTrade(at, bars, timeframe);
    if (time === null) continue;
    const titles = found.get(time);
    if (titles) titles.push(title);
    else found.set(time, [title]);
  }
  return found;
}
