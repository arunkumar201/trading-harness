import type { EventFilter, EventImpact, EventsData, WorldEvent } from "../types";
import { COMPANIES } from "./market/instruments";
import { isoDate, openTime } from "./market/session";

const SOURCE = "Sample events";

type Row = readonly [
  hoursBeforeOpen: number,
  title: string,
  category: WorldEvent["category"],
  severity: WorldEvent["severity"],
  /** Two letters, as the backend sends it. */
  country: string | null,
];

/** All invented. The word "Sample" in each title keeps them from being read as news. */
const ROWS: readonly Row[] = [
  [0.2, "Sample: Index futures point to a flat open", "news", "low", "IN"],
  [0.8, "Sample: Large IT company wins a five year cloud contract", "news", "medium", "IN"],
  [1.5, "Sample: Central bank keeps its policy rate unchanged", "economic", "high", "IN"],
  [3, "Sample: Crude oil slips after stock levels rise", "economic", "medium", null],
  [5, "Sample: Cyclone watch issued for a stretch of the east coast", "disaster", "high", "IN"],
  [7, "Sample: Payment network recovers after a two hour outage", "cyber", "medium", "IN"],
  [10, "Sample: Monthly factory output grows faster than expected", "economic", "medium", "IN"],
  [14, "Sample: Shipping lane reopens after talks", "conflict", "medium", null],
  [18, "Sample: Private bank reports higher quarterly profit", "news", "low", "IN"],
  [22, "Sample: Port workers end a three day strike", "other", "low", "IN"],
  [27, "Sample: Steel makers ask for a longer import duty", "news", "low", "IN"],
  [33, "Sample: Software supplier fixes a serious security hole", "cyber", "high", null],
  [40, "Sample: Border trade paused at one crossing", "conflict", "medium", null],
  [47, "Sample: Light earthquake felt in the hills, no damage", "disaster", "low", "IN"],
  [55, "Sample: Consumer price growth eases for a second month", "economic", "high", "IN"],
];

type Link = readonly [
  symbol: string,
  direction: EventImpact["direction"],
  strength: EventImpact["strength"],
  reason: string,
];

/** The stocks an event bears on, by its place in the list above. The strongest first. */
const LINKS: Readonly<Record<number, readonly Link[]>> = {
  2: ["HDFCBANK", "ICICIBANK", "SBIN"].map(
    (symbol) =>
      [symbol, "unclear", "low", "Rates unchanged: lending margins stay as they are"] as const,
  ),
  3: [
    ["IOC", "up", "high", "Crude oil down: fuel retailer pays less for its supply"],
    ["ASIANPAINT", "up", "high", "Crude oil down: paint is made from oil products"],
    ["ONGC", "down", "medium", "Crude oil down: oil producer sells for less"],
    ["RELIANCE", "unclear", "medium", "Crude oil down: cheaper supply against lower fuel prices"],
  ],
  10: [
    ["TATASTEEL", "up", "medium", "Import duty: less competition from abroad"],
    ["JSWSTEEL", "up", "medium", "Import duty: less competition from abroad"],
  ],
};
const SECTOR = new Map(COMPANIES.map(({ symbol, sector }) => [symbol, sector]));

/** Counted back from the session's opening, so an event keeps its time when it is read again. */
export function sampleEvents(
  session: number,
  limit: number,
  { symbols, sector, category, severity, country }: EventFilter = {},
): EventsData {
  const byStock = symbols !== undefined || sector !== undefined;
  const events = ROWS.map(([hours, title, kind, rating, country], i): WorldEvent => {
    const at = new Date((openTime(session) - hours * 3600) * 1000).toISOString();
    const links = (LINKS[i] ?? []).filter(
      ([symbol]) =>
        (!symbols || symbols.includes(symbol)) && (!sector || SECTOR.get(symbol) === sector),
    );
    return {
      id: `sample-${session}-${i + 1}`,
      title,
      category: kind,
      severity: rating,
      country,
      source: SOURCE,
      url: null,
      occurred_at: at,
      available_at: at,
      linked_stocks: links.length,
      impacts: links.map(([symbol, direction, strength, reason]) => ({
        symbol,
        direction,
        strength,
        reason,
        source_url: null,
      })),
    };
  }).filter(
    (event) =>
      (!byStock || event.linked_stocks > 0) &&
      (!category || event.category === category) &&
      (!country || event.country === country) &&
      (!severity || event.severity === severity),
  );
  return {
    events: events.slice(0, Math.max(0, limit)),
    meta: {
      source: SOURCE,
      as_of: isoDate(session),
      health: "ok",
      detail: "Invented events for trying the app. None of them happened.",
      synthetic: true,
    },
  };
}
