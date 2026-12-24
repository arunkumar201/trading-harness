import { useApi } from "@/api/context";
import { useEvents, useImpacts } from "@/api/queries";
import { useAnnouncementsOf } from "@/api/tool-queries";
import type { WorldEvent } from "@/api/types";
import { tickerOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { impactsOn, newestFirst, type NewsEntry, type Tickers } from "./entries";
import type { NewsView, StockFilter } from "./url-params";

/** Announcements are asked for one company at a time, so a very long watchlist is cut. */
export const MAX_COMPANIES = 20;

/** One of the three sources behind the list. Each fails, waits and ages on its own. */
export interface NewsPart {
  id: "headlines" | "impacts" | "announcements";
  label: string;
  isLoading: boolean;
  /** Nothing of it can be shown. */
  error: Error | null;
  /** What is shown is from before a refresh that failed. */
  isOld: boolean;
  retry: () => void;
  source: string | null;
  asOf: string | null;
  /** Which of its data is made up, in words. */
  samples: readonly string[];
}

export interface News {
  ticker: string;
  entries: NewsEntry[];
  /** Only the sources that this view shows. */
  parts: NewsPart[];
  /** Why there are no world headlines, when nothing gives them. */
  notConnected: string | null;
  /** How the headlines' service is, when it works only in part or not at all. */
  trouble: string | null;
  /** What the impacts are and how many headlines were read. */
  impactNotes: string[];
  announcementNotes: string[];
  /** Headlines before the category filter. */
  headlineCount: number;
  /** Stocks of the watchlist that were not asked for. */
  leftOut: number;
}

interface Options {
  view: NewsView;
  stocks: StockFilter;
  category: WorldEvent["category"] | null;
}

export function useNews({ view, stocks, category }: Options): News {
  const ticker = usePreferences((state) => tickerOf(state.symbol));
  const watchlist = usePreferences((state) => state.watchlist);
  const isSample = useApi().kind === "sample";

  const watched = [...new Set(watchlist.map(tickerOf))];
  const companies = {
    one: [ticker],
    watchlist: watched,
    all: [...new Set([ticker, ...watched])],
  }[stocks];
  const asked = companies.slice(0, MAX_COMPANIES);
  const tickers: Tickers = stocks === "all" ? null : new Set(companies);

  const wants = (part: NewsPart["id"]) => view === "all" || view === part;
  const events = useEvents(50);
  const impacts = useImpacts(stocks === "one" ? ticker : null);
  const filings = useAnnouncementsOf(wants("announcements") ? asked : []);

  const linked = impacts.data ? impactsOn(impacts.data.events, tickers) : [];
  const linkedIds = new Set(linked.map(({ id }) => id));
  // A headline carries no stock of its own. Only the rules can say that it is about one.
  const headlines = (events.data?.events ?? []).filter(
    (event) => tickers === null || linkedIds.has(event.id),
  );
  const isConnected = events.data?.meta.health !== "not_configured";
  const needsRules = view === "headlines" && tickers !== null && isConnected;

  const entries: NewsEntry[] = [];
  if (wants("headlines")) {
    for (const event of headlines) {
      if (category !== null && view === "headlines" && event.category !== category) continue;
      if (view === "all" && linkedIds.has(event.id)) continue;
      entries.push({ kind: "headline", event });
    }
  }
  if (wants("impacts"))
    entries.push(...linked.map((event) => ({ kind: "impact", event }) as const));
  for (const { data } of filings.answers) {
    entries.push(
      ...(data?.announcements ?? []).map(
        (item) => ({ kind: "announcement", ticker: data?.symbol ?? "", item }) as const,
      ),
    );
  }

  const parts: NewsPart[] = [];
  if (wants("headlines")) {
    parts.push({
      id: "headlines",
      label: "World news",
      isLoading: events.isPending,
      error: events.data ? null : events.error,
      isOld: events.isRefetchError,
      retry: () => void events.refetch(),
      source: isConnected ? (events.data?.meta.source ?? null) : null,
      asOf: isConnected ? (events.data?.meta.as_of ?? null) : null,
      samples: isSample && events.data ? ["Sample headlines"] : [],
    });
  }
  if (wants("impacts") || needsRules) {
    const meta = impacts.data?.meta;
    parts.push({
      id: "impacts",
      label: "Stock impacts",
      isLoading: impacts.isPending,
      error: impacts.data ? null : impacts.error,
      isOld: impacts.isRefetchError,
      retry: () => void impacts.refetch(),
      source: meta?.source ?? null,
      asOf: meta?.as_of ?? null,
      samples: [
        ...(meta?.synthetic ? ["Sample headlines"] : []),
        ...(meta?.stocks_synthetic ? ["Sample stocks"] : []),
      ],
    });
  }
  const filed = filings.answers.flatMap(({ data }) => data ?? []);
  if (wants("announcements")) {
    parts.push({
      id: "announcements",
      label: "Announcements",
      isLoading: filings.isLoading,
      error: filings.error,
      isOld: filings.isOld,
      retry: filings.retry,
      source: filed[0]?.meta.source ?? null,
      asOf: filed[0]?.meta.as_of ?? null,
      samples: filed.some(({ meta }) => meta.synthetic) ? ["Sample announcements"] : [],
    });
  }

  const health = events.data?.meta.health;
  return {
    ticker,
    entries: newestFirst(entries),
    parts,
    notConnected: wants("headlines") && !isConnected ? (events.data?.meta.detail ?? "") : null,
    trouble:
      wants("headlines") && (health === "down" || health === "degraded")
        ? (events.data?.meta.detail ?? "")
        : null,
    impactNotes:
      wants("impacts") && impacts.data ? [impacts.data.meta.detail, impacts.data.note] : [],
    announcementNotes: [...new Set(filed.flatMap(({ meta }) => meta.issues))],
    headlineCount: headlines.length,
    leftOut: wants("announcements") ? companies.length - asked.length : 0,
  };
}
