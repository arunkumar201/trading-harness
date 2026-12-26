import { EXCHANGES } from "@/lib/instrument";
import type { Listing, ListingDirectory, ListingLookup, ListingSearch } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";
import { stockKey } from "./market-shapes";

const listing = object<Listing>({
  symbol: stockKey,
  name: text,
  exchange: oneOf(EXCHANGES),
  isin: nullable(text),
  scrip_code: nullable(text),
  // A word this version doesn't know must not pass for a share that trades.
  status: oneOf(["listed", "delisted"], "delisted"),
  has_prices: flag,
  last_price_date: nullable(text),
});

const directory = object<ListingDirectory>({
  source: nullable(text),
  as_of: nullable(text),
  count: number,
  synthetic: flag,
});

export const listingSearch = object<ListingSearch>({ results: list(listing), directory });

export const listingLookup = object<ListingLookup>({
  listings: list(listing),
  invented: list(stockKey),
  directory,
});
