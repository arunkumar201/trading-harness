import type { Instrument, Listing, ListingLookup, ListingSearch } from "../types";
import type { SampleMarket } from "./market/market";
import { searchInstruments } from "./search";

const asListing = ({ symbol, name, exchange, isin }: Instrument): Listing => ({
  symbol,
  name,
  exchange: exchange === "BSE" ? "BSE" : "NSE",
  isin,
  scrip_code: null,
  status: "listed",
  // Only stored real prices count, and these are made up.
  has_prices: false,
  last_price_date: null,
});

const directory = (market: SampleMarket) => ({
  source: "Sample market",
  as_of: null,
  count: market.instruments.length,
  synthetic: true,
});

export const sampleSearch = (market: SampleMarket, query: string, limit = 10): ListingSearch => ({
  results: searchInstruments(market.instruments, query, limit).map(asListing),
  directory: directory(market),
});

export const sampleLookup = (market: SampleMarket, symbols: readonly string[]): ListingLookup => ({
  listings: symbols.flatMap((symbol) => {
    const found = market.instruments.find((item) => item.symbol === symbol);
    return found ? [asListing(found)] : [];
  }),
  invented: [],
  directory: directory(market),
});
