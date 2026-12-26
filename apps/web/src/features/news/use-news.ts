import { useApi } from "@/api/context";
import { useAnnouncementFeed, useEvents, useImpacts, useInstruments } from "@/api/queries";
import { isIndian, tickerOf } from "@/lib/instrument";
import { usePreferences, watchedIn } from "@/workspace/preferences";

import { impactsOn, newestFirst, type NewsEntry, type Tickers } from "./entries";
import {
  sectorOf,
  type Category,
  type NewsView,
  type Severity,
  type StockFilter,
} from "./url-params";

/** One request names every company it asks for, and an address has a longest length. */
export const MAX_COMPANIES = 400;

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
  /** Nothing gives world headlines. */
  isNotConnected: boolean;
  /** The headlines are made up, to show what the list looks like. */
  hasSampleHeadlines: boolean;
  /** How the headlines' service is, when it works only in part or not at all. */
  trouble: string | null;
  /** What the impacts are and how many headlines were read. */
  impactNotes: string[];
  announcementNotes: string[];
  /** Nobody has loaded any announcement, so an empty list says nothing about the companies. */
  isNothingFiled: boolean;
  /** Whether a headline that shows names the stocks it bears on. */
  hasLinks: boolean;
  /** Companies whose announcements were not asked for. */
  leftOut: number;
  /** There are older announcements than the ones here. */
  hasOlderAnnouncements: boolean;
  /** The list is narrowed to a watchlist that has nothing in it. */
  isWatchlistEmpty: boolean;
}

interface Options {
  view: NewsView;
  stocks: StockFilter;
  /** These three narrow the headlines view alone, the only one that shows them. */
  category: Category | null;
  severity: Severity | null;
  country: string | null;
}

export function useNews({ view, stocks, category, severity, country }: Options): News {
  const ticker = usePreferences((state) => tickerOf(state.symbol));
  const watchlist = usePreferences(watchedIn);
  const isSample = useApi().kind === "sample";

  const instruments = useInstruments();

  // Sorted where it is sent, so moving a stock up in the watchlist doesn't ask for the news again.
  const watched = [...new Set(watchlist.map(tickerOf))];
  const sector = sectorOf(stocks);
  const inSector = (instruments.data?.instruments ?? []).filter(
    ({ sector: own, symbol }) => own === sector && isIndian(symbol),
  );
  const waitsForSector = sector !== null && instruments.isPending;
  const sectorError = sector !== null && !instruments.data ? instruments.error : null;
  const retrySector = () => {
    if (sectorError) void instruments.refetch();
  };
  const companies = companiesOf(stocks, {
    ticker,
    watched,
    sector: [...new Set(inSector.map(({ symbol }) => tickerOf(symbol)))],
  });
  const isWatchlistEmpty = stocks === "watchlist" && !watched.length;
  // Sorted for the same reason. Null asks for every company, also those on no list of this person.
  const asked = stocks === "all" ? null : companies.slice(0, MAX_COMPANIES).toSorted();
  const tickers: Tickers = stocks === "all" ? null : new Set(companies);

  const wants = (part: NewsPart["id"]) => view === "all" || view === part;
  const filtersKinds = view === "headlines";
  const events = useEvents(50, {
    symbols: stocks === "all" || sector !== null ? undefined : companies.toSorted(),
    sector: sector ?? undefined,
    category: (filtersKinds && category) || undefined,
    severity: (filtersKinds && severity) || undefined,
    country: (filtersKinds && country) || undefined,
  });
  const impacts = useImpacts(stocks === "one" ? ticker : null);
  const filings = useAnnouncementFeed(asked, wants("announcements") && asked?.length !== 0);
  const filed = wants("announcements") ? filings.data : undefined;

  // A rule about the whole market fits any watchlist and any sector, but not one with no stock in it.
  const linked = impacts.data && companies.length ? impactsOn(impacts.data.events, tickers) : [];
  const linkedIds = new Set(linked.map(({ id }) => id));
  const headlines = events.data?.events ?? [];
  const isConnected = events.data?.meta.health !== "not_configured";
  const headlinesAreSample = Boolean(events.data && (isSample || events.data.meta.synthetic));
  // Headlines from before the service was switched off still show, with where they came from.
  const hasSource = isConnected || headlines.length > 0;

  const entries: NewsEntry[] = [];
  if (wants("headlines")) {
    for (const event of headlines) {
      if (view === "all" && linkedIds.has(event.id)) continue;
      entries.push({ kind: "headline", event });
    }
  }
  if (wants("impacts"))
    entries.push(...linked.map((event) => ({ kind: "impact", event }) as const));
  entries.push(
    ...(filed?.announcements ?? []).map(
      (item) => ({ kind: "announcement", ticker: item.symbol, item }) as const,
    ),
  );

  const parts: NewsPart[] = [];
  if (wants("headlines")) {
    parts.push({
      id: "headlines",
      label: "World news",
      isLoading: events.isPending && !isWatchlistEmpty,
      error: events.data ? null : events.error,
      isOld: events.isRefetchError,
      retry: () => void events.refetch(),
      source: hasSource ? (events.data?.meta.source ?? null) : null,
      asOf: hasSource ? (events.data?.meta.as_of ?? null) : null,
      samples: headlinesAreSample ? ["Sample headlines"] : [],
    });
  }
  if (wants("impacts")) {
    const meta = impacts.data?.meta;
    parts.push({
      id: "impacts",
      label: "Stock impacts",
      isLoading: impacts.isPending || waitsForSector,
      error: sectorError ?? (impacts.data ? null : impacts.error),
      isOld: impacts.isRefetchError,
      retry: () => {
        retrySector();
        void impacts.refetch();
      },
      source: meta?.source ?? null,
      asOf: meta?.as_of ?? null,
      samples: [
        ...(meta?.synthetic ? ["Sample headlines"] : []),
        ...(meta?.stocks_synthetic ? ["Sample stocks"] : []),
      ],
    });
  }
  if (wants("announcements")) {
    parts.push({
      id: "announcements",
      label: "Announcements",
      isLoading: filings.isLoading || waitsForSector,
      error: sectorError ?? (filings.data ? null : filings.error),
      isOld: filings.isRefetchError,
      retry: () => {
        retrySector();
        void filings.refetch();
      },
      source: filed?.meta.source ?? null,
      asOf: filed?.meta.as_of ?? null,
      samples: filed?.meta.synthetic ? ["Sample announcements"] : [],
    });
  }

  const health = events.data?.meta.health;
  return {
    ticker,
    entries: newestFirst(entries),
    parts,
    isNotConnected: wants("headlines") && !isConnected,
    hasSampleHeadlines: wants("headlines") && headlinesAreSample && headlines.length > 0,
    trouble:
      wants("headlines") && (health === "down" || health === "degraded")
        ? (events.data?.meta.detail ?? "")
        : null,
    impactNotes:
      wants("impacts") && impacts.data ? [impacts.data.meta.detail, impacts.data.note] : [],
    announcementNotes: filed?.meta.issues ?? [],
    isNothingFiled: filed?.meta.loaded === false,
    hasLinks: entries.some((entry) => entry.kind === "headline" && entry.event.impacts.length > 0),
    leftOut: wants("announcements") && asked ? companies.length - asked.length : 0,
    hasOlderAnnouncements: filed?.more ?? false,
    isWatchlistEmpty,
  };
}

function companiesOf(
  stocks: StockFilter,
  of: { ticker: string; watched: string[]; sector: string[] },
): string[] {
  if (stocks === "one") return [of.ticker];
  if (stocks === "watchlist") return of.watched;
  if (stocks === "all") return [...new Set([of.ticker, ...of.watched])];
  return of.sector;
}
