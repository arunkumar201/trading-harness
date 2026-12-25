import { useQueryState } from "nuqs";
import type { ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

import { OpenIntegration } from "@/features/integrations";

import type { NewsEntry } from "./entries";
import { HeadlineFilters, StocksFilter } from "./news-filters";
import { NewsList } from "./news-list";
import { useStockFilter } from "./settings";
import { SourceLine } from "./source-line";
import {
  CATEGORY_PARAM,
  COUNTRY_PARAM,
  NEWS_VIEWS,
  sectorOf,
  SEVERITY_PARAM,
  VIEW_PARAM,
  type NewsView,
  type StockFilter,
} from "./url-params";
import { MAX_COMPANIES, useNews, type News, type NewsPart } from "./use-news";

const VIEW_LABELS: Record<NewsView, string> = {
  all: "All",
  headlines: "Headlines",
  impacts: "Stock impacts",
  announcements: "Announcements",
};

/**
 * World headlines, the stocks that rules link them to, and what companies told NSE, in one list. Each
 * asks for itself, so one that fails leaves the others.
 */
export function NewsPanel() {
  const [view, setView] = useQueryState("news", VIEW_PARAM);
  const [stocks, setStocks] = useStockFilter();
  const [category, setCategory] = useQueryState("news_category", CATEGORY_PARAM);
  const [severity, setSeverity] = useQueryState("news_severity", SEVERITY_PARAM);
  const [country, setCountry] = useQueryState("news_country", COUNTRY_PARAM);
  const news = useNews({ view, stocks, category, severity, country });
  const { ticker } = news;
  const hasKinds = category !== null || severity !== null || country !== null;
  // With no headlines at all there is nothing to filter, but a filter that is on can always go off.
  const showsKinds =
    view === "headlines" && (!news.isNotConnected || news.entries.length > 0 || hasKinds);
  const showAllKinds = () => {
    void setCategory(null);
    void setSeverity(null);
    void setCountry(null);
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-stretch justify-between border-b">
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="Kind of news"
          value={view}
          // Pressing the open one again gives an empty value. One is always open here.
          onValueChange={(value) => {
            const next = NEWS_VIEWS.find((id) => id === value);
            if (next) void setView(next);
          }}
          className="flex-wrap px-1.5 py-0.5"
        >
          {NEWS_VIEWS.map((id) => (
            <ToggleGroupItem
              key={id}
              value={id}
              className="h-7 px-1.5 text-xs text-muted-foreground"
            >
              {VIEW_LABELS[id]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <div className="ml-auto flex min-h-8 flex-wrap items-stretch justify-end">
          {showsKinds && (
            <HeadlineFilters
              category={category}
              onCategory={(next) => void setCategory(next)}
              severity={severity}
              onSeverity={(next) => void setSeverity(next)}
              country={country}
              onCountry={(next) => void setCountry(next)}
            />
          )}
          <StocksFilter value={stocks} ticker={ticker} onChange={setStocks} />
        </div>
      </div>
      <Body
        news={news}
        view={view}
        stocks={stocks}
        onShow={(next) => void setView(next)}
        onShowAllStocks={() => setStocks("all")}
        onShowAllKinds={hasKinds ? showAllKinds : null}
      />
    </div>
  );
}

interface BodyProps {
  news: News;
  view: NewsView;
  stocks: StockFilter;
  onShow: (view: NewsView) => void;
  onShowAllStocks: () => void;
  onShowAllKinds: (() => void) | null;
}

function Body({ news, view, stocks, onShow, onShowAllStocks, onShowAllKinds }: BodyProps) {
  const { entries, parts, isNotConnected } = news;
  const failed = parts.filter(({ error }) => error);
  const [first] = failed;

  if (view === "headlines" && isNotConnected && !entries.length) {
    return (
      <Fill>
        <EmptyState
          title="World news is not connected"
          action={
            <div className="flex flex-wrap gap-2">
              <OpenIntegration id="worldmonitor">Connect it</OpenIntegration>
              <Button size="sm" variant="outline" onClick={() => onShow("announcements")}>
                Show announcements
              </Button>
            </div>
          }
        >
          Whoever runs this server can turn it on. Announcements don&apos;t need it.
        </EmptyState>
      </Fill>
    );
  }
  if (first?.error && failed.length === parts.length) {
    const retry = () => failed.forEach((part) => part.retry());
    return (
      <Fill>
        <ErrorState error={first.error} onRetry={retry} />
      </Fill>
    );
  }
  const waiting = parts.filter(({ isLoading }) => isLoading);
  if (!entries.length && waiting.length) {
    return (
      <Fill>
        <LoadingState label="Loading news" rows={8} />
      </Fill>
    );
  }

  const badges = [...new Set(parts.flatMap(({ samples }) => samples))];
  const isAllSample = parts
    .filter(({ source }) => source !== null)
    .every(({ samples }) => samples.length);
  const isMixed = view === "all" && badges.length > 0 && !isAllSample;
  return (
    <>
      <div className="flex min-h-7 shrink-0 items-center border-b">
        <SourceLine
          parts={parts}
          badges={isMixed ? [] : view === "impacts" || !badges.length ? badges : ["Sample data"]}
        >
          {view === "impacts" && (
            <span className="font-medium text-foreground">Rule-based links, not forecasts</span>
          )}
          {news.hasLinks && <span>Links to stocks are rules, not forecasts</span>}
        </SourceLine>
      </div>
      {isNotConnected && (
        <Notice>
          <strong className="font-medium text-foreground">World news is not connected.</strong>{" "}
          {news.hasSampleHeadlines && "None of these headlines happened. They are samples. "}
          Whoever runs this server can turn it on.
        </Notice>
      )}
      {news.trouble !== null && (
        <Notice>
          <strong className="font-medium text-foreground">
            World news isn&apos;t coming through in full.
          </strong>{" "}
          {news.trouble}
        </Notice>
      )}
      {failed.map((part) => (
        <PartError key={part.id} part={part} />
      ))}
      {waiting.length > 0 && (
        <p role="status" className="border-b px-3 py-1 text-xs text-muted-foreground">
          Loading {waiting.map(({ label }) => label.toLowerCase()).join(" and ")}
        </p>
      )}
      <NewsList
        label={listLabel(view, stocks, news.ticker)}
        entries={entries}
        showKind={view === "all"}
        sampleOf={(entry) => (isMixed ? rowSample(entry, parts) : null)}
      >
        {!entries.length && (
          <NothingHere
            {...{ news, view, stocks, onShowAllStocks, onShowAllKinds }}
            onRetry={() => parts.forEach((part) => part.retry())}
          />
        )}
        <Notes news={news} view={view} stocks={stocks} />
      </NewsList>
    </>
  );
}

const Fill = ({ children }: { children: ReactNode }) => (
  <div className="min-h-0 flex-1 overflow-y-auto">{children}</div>
);

const Notice = ({ children }: { children: ReactNode }) => (
  <p className="border-b px-3 py-1 text-xs break-words text-muted-foreground">{children}</p>
);

/** The stocks that the list is narrowed to, in words. */
const whoseNews = (stocks: StockFilter, ticker: string): string =>
  sectorOf(stocks) ?? (stocks === "one" ? ticker : "your watchlist");

function listLabel(view: NewsView, stocks: StockFilter, ticker: string): string {
  const whose = stocks === "all" ? "all companies" : whoseNews(stocks, ticker);
  if (view === "announcements") return `Announcements by ${whose}`;
  return view === "all" ? "All news" : VIEW_LABELS[view];
}

const PART_OF = {
  headline: "headlines",
  impact: "impacts",
  announcement: "announcements",
} as const satisfies Record<NewsEntry["kind"], NewsPart["id"]>;

/** Which part of a row is made up. An impact can join a real headline to a sample stock. */
const rowSample = ({ kind }: NewsEntry, parts: readonly NewsPart[]): string | null => {
  const samples = parts.find(({ id }) => id === PART_OF[kind])?.samples ?? [];
  if (!samples.length) return null;
  return kind === "impact" && samples.length === 1 ? (samples[0] ?? null) : "Sample";
};

function PartError({ part }: { part: NewsPart }) {
  return (
    <div
      role="alert"
      className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b px-3 py-1 text-xs"
    >
      <span>
        <span className="text-destructive">{part.label} did not load.</span>{" "}
        {errorMessage(part.error)}
      </span>
      <Button size="xs" variant="outline" onClick={part.retry}>
        Try again
      </Button>
    </div>
  );
}

interface NothingProps extends Omit<BodyProps, "onShow"> {
  onRetry: () => void;
}

const button = (words: string, press: () => void) => (
  <Button size="sm" variant="outline" onClick={press}>
    {words}
  </Button>
);

/** Why the list is empty, and the one step that is most likely to fill it. */
function NothingHere(props: NothingProps) {
  const { news, view, stocks, onShowAllStocks, onShowAllKinds, onRetry } = props;
  if (news.isWatchlistEmpty) {
    return (
      <EmptyState
        title="Your watchlist is empty"
        action={button("Show all stocks", onShowAllStocks)}
      >
        Add stocks to the watchlist to read only their news.
      </EmptyState>
    );
  }
  if (view === "headlines" && onShowAllKinds) {
    const showAll = () => {
      onShowAllKinds();
      onShowAllStocks();
    };
    return (
      <EmptyState title="No news fits these filters" action={button("Show all news", showAll)} />
    );
  }
  const whose = whoseNews(stocks, news.ticker);
  if (view === "announcements" && news.isNothingFiled) {
    return (
      <EmptyState title="Announcements are not loaded" action={button("Check again", onRetry)}>
        Whoever runs this server can load them. None are made up beside real prices.
      </EmptyState>
    );
  }
  if (view === "announcements") {
    return (
      <EmptyState
        title={`No announcements by ${stocks === "all" ? "any company" : whose}`}
        action={stocks !== "all" && button("Show all stocks", onShowAllStocks)}
      >
        Nothing they told the exchange has been loaded.
      </EmptyState>
    );
  }
  if (stocks !== "all") {
    return (
      <EmptyState
        title={view === "all" ? `No news about ${whose}` : `No headline links to ${whose} now`}
        action={button("Show all stocks", onShowAllStocks)}
      />
    );
  }
  if (view === "impacts") return <EmptyState title="No headline links to a stock now" />;
  return (
    <EmptyState title="No news right now" action={button("Check again", onRetry)}>
      This panel looks for new items every two minutes.
    </EmptyState>
  );
}

/** Where the words come from and what they are worth. At the end, so that they never push the news down. */
function Notes({ news, view, stocks }: { news: News; view: NewsView; stocks: StockFilter }) {
  const notes = [...news.impactNotes, ...news.announcementNotes];
  const showsFilings = view === "all" || view === "announcements";
  return (
    <div className="flex max-w-prose flex-col gap-0.5 px-3 py-2 text-xs break-words text-muted-foreground">
      {notes.filter(Boolean).map((note) => (
        <p key={note}>{note}</p>
      ))}
      {view === "headlines" && stocks !== "all" && (
        <p>Only headlines that a hand-written rule links to {whoseNews(stocks, news.ticker)}.</p>
      )}
      {showsFilings && (
        <p>
          Announcements are the company&apos;s own words to the exchange. Nobody has checked them.
        </p>
      )}
      {news.hasOlderAnnouncements && (
        <p>Only the newest announcements are here. Pick one stock to see more of its own.</p>
      )}
      {news.leftOut > 0 && (
        <p>
          Announcements of the first {MAX_COMPANIES} companies are shown. {news.leftOut} more{" "}
          {sectorOf(stocks) ? "in this sector" : "on your watchlist"} are left out.
        </p>
      )}
    </div>
  );
}
