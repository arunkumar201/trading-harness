import type { EventsData, WorldEvent } from "../types";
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

/** Counted back from the session's opening, so an event keeps its time when it is read again. */
export function sampleEvents(session: number, limit: number): EventsData {
  const events = ROWS.map(([hours, title, category, severity, country], i) => ({
    id: `sample-${session}-${i + 1}`,
    title,
    category,
    severity,
    country,
    source: SOURCE,
    url: null,
    occurred_at: new Date((openTime(session) - hours * 3600) * 1000).toISOString(),
  }));
  return {
    events: events.slice(0, Math.max(0, limit)),
    meta: {
      source: SOURCE,
      as_of: isoDate(session),
      health: "ok",
      detail: "Invented events for trying the app. None of them happened.",
    },
  };
}
