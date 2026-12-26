import type {
  AnnouncementFeed,
  AnnouncementsData,
  DataMeta,
  EventLink,
  EventsData,
  ImpactsData,
  InstrumentList,
  MarketOverview,
  MarketNow,
  MarketRegime,
  Mover,
  QuoteBatch,
  ScreenerData,
  ScreenerRow,
  ServicesData,
  StockTimeline,
} from "../types";
import { toKey } from "@/lib/instrument";
import {
  type Decode,
  flag,
  isoInstant,
  list,
  nullable,
  number,
  object,
  oneOf,
  ShapeError,
  text,
  withDefault,
} from "./decode";

/** Services may name an NSE stock "NSE:TCS". Here it is always "TCS", so names from two answers match. */
export const stockKey: Decode<string> = (value, path) => toKey(text(value, path));

const health = oneOf(["ok", "degraded", "down", "not_configured"]);

/** `synthetic` has no default: the app must never guess that prices are real. */
export const dataMeta: Decode<DataMeta> = object<DataMeta>({
  source: text,
  as_of: nullable(text),
  adjusted: flag,
  synthetic: flag,
  issues: withDefault(list(text), []),
});

export const servicesData = object<ServicesData>({
  services: list(
    object({
      name: text,
      title: text,
      health,
      detail: withDefault(text, ""),
      tools: withDefault(list(text), []),
      setup: withDefault(nullable(text), null),
    }),
  ),
  chat: object({ mode: oneOf(["gemini", "commands"]), model: nullable(text) }),
  live_trading: flag,
});

export const instrumentList = object<InstrumentList>({
  instruments: list(
    object({ symbol: stockKey, name: text, sector: text, exchange: text, isin: nullable(text) }),
  ),
  meta: dataMeta,
});

export const marketsNow = object({
  markets: list(
    object<MarketNow>({
      code: text,
      name: text,
      country: text,
      currency: text,
      time_zone: text,
      state: oneOf(["open", "closed", "unknown"]),
      holiday: nullable(text),
      closes_at: nullable(text),
      opens_at: nullable(text),
      sample: flag,
    }),
  ),
});

const mover = object<Mover>({
  symbol: stockKey,
  name: text,
  close: number,
  change_pct: number,
  spark: list(number),
});

export const marketOverview = object<MarketOverview>({
  meta: dataMeta,
  breadth: object({ advances: number, declines: number, unchanged: number }),
  sectors: list(object({ sector: text, change_pct: number, members: number })),
  movers: object({ gainers: list(mover), losers: list(mover) }),
  index: object({ name: text, points: list(object({ date: text, value: number })) }),
});

export const marketRegime = object<MarketRegime>({
  state: oneOf(["bullish", "bearish", "sideways", "volatile", "unknown"]),
  index: text,
  trend_pct: nullable(number),
  volatility_pct: nullable(number),
  usual_volatility_pct: nullable(number),
  volatility_ratio: nullable(number),
  sessions: number,
  members: number,
  meta: dataMeta,
});

export const screenerRow = object<ScreenerRow>({
  symbol: stockKey,
  name: text,
  sector: text,
  last: number,
  change_pct: number,
  volume: number,
  volume_ratio: nullable(number),
  delivery_pct: nullable(number),
  rsi_14: nullable(number),
  sma_50: nullable(number),
  high_52w: number,
  low_52w: number,
});

export const screenerPage = object<ScreenerData & { total: number }>({
  rows: list(screenerRow),
  total: number,
  flows: nullable(object({ fii_net_cr: number, dii_net_cr: number })),
  meta: dataMeta,
});

// Any millisecond time since 1973 is above this. Smaller means someone sent seconds.
const SMALLEST_MS = 1e11;

const quoteTime: Decode<number> = (value, path) => {
  if (typeof value === "string") return isoInstant(value, path);
  const time = number(value, path);
  if (time < SMALLEST_MS) throw new ShapeError(path);
  return time;
};

export const quoteBatch = object<QuoteBatch>({
  quotes: list(
    object({
      symbol: stockKey,
      last: number,
      open: number,
      high: number,
      low: number,
      prev_close: number,
      volume: number,
      time: quoteTime,
      // A word this version doesn't know is a warning, never a clean price.
      quality: withDefault(oneOf(["ok", "stale", "suspect", "simulated"], "suspect"), "ok"),
    }),
  ),
  meta: dataMeta,
});

export const eventsData = object<EventsData>({
  events: list(
    object({
      id: text,
      title: text,
      category: oneOf(["news", "conflict", "economic", "disaster", "cyber", "other"], "other"),
      severity: oneOf(["low", "medium", "high", "unknown"], "unknown"),
      country: nullable(text),
      source: text,
      url: nullable(text),
      occurred_at: nullable(text),
      available_at: text,
      linked_stocks: number,
      impacts: list(
        object({
          symbol: stockKey,
          direction: oneOf(["up", "down", "unclear"], "unclear"),
          strength: oneOf(["low", "medium", "high"], "low"),
          reason: text,
          source_url: nullable(text),
        }),
      ),
    }),
  ),
  meta: object({
    source: text,
    as_of: nullable(text),
    health,
    detail: withDefault(text, ""),
    synthetic: flag,
  }),
});

const announcement = { date: text, category: text, subject: text, attachment: nullable(text) };
const announcementsMeta = object<AnnouncementsData["meta"]>({
  source: text,
  as_of: text,
  synthetic: flag,
  rejected: number,
  issues: list(text),
  loaded: flag,
});

export const announcementsData = object<AnnouncementsData>({
  symbol: text,
  announcements: list(object(announcement)),
  meta: announcementsMeta,
});

export const announcementFeed = object<AnnouncementFeed>({
  announcements: list(object({ ...announcement, symbol: text })),
  more: flag,
  meta: announcementsMeta,
});

export const stockTimeline = object<StockTimeline>({
  symbol: stockKey,
  items: list(
    object({
      id: text,
      kind: oneOf(["announcement", "news", "price_move"]),
      date: text,
      time: nullable(text),
      title: text,
      detail: nullable(text),
      source: text,
      url: nullable(text),
      synthetic: flag,
    }),
  ),
  more: flag,
  meta: object({
    as_of: text,
    days: number,
    large_move_pct: number,
    synthetic: flag,
    issues: list(text),
  }),
});

const direction: Decode<EventLink["direction"]> = (value, path) => {
  if (value !== -1 && value !== 0 && value !== 1) throw new ShapeError(path);
  return value;
};

export const impactsData = object<ImpactsData>({
  events: list(
    object({
      id: text,
      title: text,
      source: text,
      url: nullable(text),
      country: nullable(text),
      occurred_at: nullable(text),
      links: list(
        object({
          // The screen says that a rule made the link, so any other basis must not pass for one.
          basis: oneOf(["rule"]),
          rule_ids: list(text),
          what: text,
          reason: text,
          direction,
          strength: oneOf(["low", "medium", "high"]),
          source: nullable(text),
          stocks: list(stockKey),
          stocks_total: number,
          stocks_without_prices: list(stockKey),
        }),
      ),
    }),
  ),
  note: text,
  meta: object({
    source: text,
    as_of: nullable(text),
    synthetic: flag,
    stocks_synthetic: flag,
    detail: text,
  }),
});
