import type { EventLink, ImpactsData } from "../types";
import { sampleEvents } from "./events";

type Link = Pick<EventLink, "what" | "reason" | "direction" | "strength" | "stocks">;

/** A few links in the shape of the backend's rules, by the title of the sample event. */
const LINKS: Readonly<Record<string, readonly Link[]>> = {
  "Sample: Central bank keeps its policy rate unchanged": [
    {
      what: "policy rate unchanged",
      reason: "lending margins follow the policy rate",
      direction: 0,
      strength: "low",
      stocks: ["AXISBANK", "HDFCBANK", "ICICIBANK", "SBIN"],
    },
  ],
  "Sample: Crude oil slips after stock levels rise": [
    {
      what: "crude oil down",
      reason: "fuel retailers buy crude",
      direction: 1,
      strength: "high",
      stocks: ["BPCL", "IOC"],
    },
    {
      what: "crude oil down",
      reason: "producers sell crude",
      direction: -1,
      strength: "medium",
      stocks: ["ONGC"],
    },
  ],
  "Sample: Steel makers ask for a longer import duty": [
    {
      what: "duty on steel imports",
      reason: "a duty shields local steel makers from imports",
      direction: 1,
      strength: "medium",
      stocks: ["JSWSTEEL", "TATASTEEL"],
    },
  ],
};

/** With a ticker, only what links to it, as the backend answers. */
export function sampleImpacts(session: number, ticker: string | null): ImpactsData {
  const { events, meta } = sampleEvents(session, Infinity);
  const linked = events.flatMap(({ id, title, source, url, country, occurred_at }) => {
    const links = (LINKS[title] ?? []).flatMap((link, i): EventLink[] => {
      const stocks = link.stocks.filter((stock) => ticker === null || stock === ticker);
      if (!stocks.length) return [];
      return [
        {
          ...link,
          basis: "rule",
          rule_ids: [`${id}-rule-${i + 1}`],
          source: null,
          stocks,
          stocks_total: stocks.length,
          stocks_without_prices: [],
        },
      ];
    });
    return links.length ? [{ id, title, source, url, country, occurred_at, links }] : [];
  });
  return {
    events: linked,
    note: "These links come from rules written by hand. They are not forecasts and not advice.",
    meta: {
      source: meta.source,
      as_of: meta.as_of,
      synthetic: true,
      stocks_synthetic: true,
      detail: `${linked.length} of ${events.length} sample headlines could touch ${ticker ?? "a stock"}.`,
    },
  };
}
