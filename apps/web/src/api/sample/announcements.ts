import type { AnnouncementFeed, AnnouncementsData, FeedAnnouncement } from "../types";
import type { SampleMarket } from "./market/market";
import { isoDate } from "./market/session";

type Row = readonly [sessionsAgo: number, ticker: string, category: string, subject: string];

/** All invented. The word "Sample" in each subject keeps them from being read as filings. */
const ROWS: readonly Row[] = [
  [1, "RELIANCE", "Press Release", "Sample: New storage site opens ahead of plan"],
  [1, "TCS", "Press Release", "Sample: Signs a five year cloud contract"],
  [2, "HDFCBANK", "Board Meeting", "Sample: Board to consider quarterly results"],
  [3, "ITC", "Dividend", "Sample: Record date set for the interim dividend"],
  [4, "RELIANCE", "Board Meeting", "Sample: Board to consider quarterly results"],
  [5, "INFY", "Analysts Meet", "Sample: Schedule of meetings with analysts"],
  [8, "TCS", "Board Meeting", "Sample: Board to consider an interim dividend"],
  [9, "RELIANCE", "General Updates", "Sample: Change of the address for investors"],
];

const metaOf = (market: SampleMarket): AnnouncementsData["meta"] => ({
  source: "Sample announcements",
  as_of: isoDate(market.session),
  synthetic: true,
  rejected: 0,
  loaded: true,
  issues: ["Invented announcements for trying the app. No company made them."],
});

const rowsOf = (market: SampleMarket, tickers: readonly string[] | null): FeedAnnouncement[] =>
  ROWS.filter(([, name]) => tickers === null || tickers.includes(name)).map(
    ([ago, symbol, category, subject]) => ({
      symbol,
      date: isoDate(market.days.at(-ago) ?? market.session),
      category,
      subject,
      attachment: null,
    }),
  );

const withoutSymbol = <Row extends { symbol: string }>(row: Row): Omit<Row, "symbol"> => {
  const item: Omit<Row, "symbol"> & { symbol?: string } = { ...row };
  delete item.symbol;
  return item;
};

export const sampleAnnouncements = (market: SampleMarket, ticker: string): AnnouncementsData => ({
  symbol: ticker,
  announcements: rowsOf(market, [ticker]).map(withoutSymbol),
  meta: metaOf(market),
});

export const sampleAnnouncementFeed = (
  market: SampleMarket,
  tickers: readonly string[] | null,
): AnnouncementFeed => ({
  announcements: rowsOf(market, tickers),
  more: false,
  meta: metaOf(market),
});
