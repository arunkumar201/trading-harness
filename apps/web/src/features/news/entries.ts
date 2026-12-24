import type { Announcement, LinkedEvent, WorldEvent } from "@/api/types";

/** One row of the news list. A headline that a rule links to a stock is one impact, not two rows. */
export type NewsEntry =
  | { kind: "headline"; event: WorldEvent }
  | { kind: "impact"; event: LinkedEvent }
  | { kind: "announcement"; ticker: string; item: Announcement };

/** What the list is narrowed to. Null means every stock. */
export type Tickers = ReadonlySet<string> | null;

/** An announcement has a day and no time. It counts from the end of its day, as in the backend. */
const DAY_END = "T23:59:59+05:30";

/** When it happened, as a moment, or null when nobody said. */
export function momentOf(entry: NewsEntry): number | null {
  const at = entry.kind === "announcement" ? entry.item.date + DAY_END : entry.event.occurred_at;
  const moment = at ? Date.parse(at) : NaN;
  return Number.isNaN(moment) ? null : moment;
}

/**
 * The links that could touch these stocks. A rule about the whole market names only some of its
 * stocks, so it stays: it covers these too.
 */
export function impactsOn(events: readonly LinkedEvent[], tickers: Tickers): LinkedEvent[] {
  if (!tickers) return [...events];
  return events.flatMap((event) => {
    const links = event.links.filter(
      ({ stocks, stocks_total }) =>
        stocks_total > stocks.length || stocks.some((stock) => tickers.has(stock)),
    );
    return links.length ? [{ ...event, links }] : [];
  });
}

/** Newest first, and what has no time last. */
export function newestFirst(entries: readonly NewsEntry[]): NewsEntry[] {
  return entries
    .map((entry) => ({ entry, moment: momentOf(entry) ?? -Infinity }))
    .sort((a, b) => (a.moment === b.moment ? 0 : b.moment - a.moment))
    .map(({ entry }) => entry);
}

/** Splits a sorted list where the day changes. `dayOf` gives the words for a day. */
export function byDay(
  entries: readonly NewsEntry[],
  dayOf: (moment: number | null) => string,
): { day: string; entries: NewsEntry[] }[] {
  const days: { day: string; entries: NewsEntry[] }[] = [];
  for (const entry of entries) {
    const day = dayOf(momentOf(entry));
    const last = days.at(-1);
    if (last?.day === day) last.entries.push(entry);
    else days.push({ day, entries: [entry] });
  }
  return days;
}
