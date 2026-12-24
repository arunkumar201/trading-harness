import { useState } from "react";

import { SAMPLE_SHARES } from "../../catalog";
import { Change, Choice, Line, rupees } from "./bits";

const SHAPE = [41, 44, 42, 47, 51, 49, 55, 53, 58, 62, 59, 66];
const STUDIES = ["SMA 20", "RSI 14", "MACD"] as const;
/** Made-up shapes, only to show where each study is drawn. */
const RSI = [48, 55, 50, 61, 66, 58, 69, 62, 68, 72, 63, 70];
const MACD = [-2, -1, -1, 1, 2, 1, 3, 2, 3, 4, 2, 3].map((value, at) => ({ at, value }));

/** The average of the last few points, at each point. */
const average = (points: readonly number[]): number[] =>
  points.map((_, at) => {
    const part = points.slice(Math.max(0, at - 3), at + 1);
    return part.reduce((sum, value) => sum + value, 0) / part.length;
  });

function Study({ name }: { name: "RSI 14" | "MACD" }) {
  if (name === "RSI 14") {
    return <Line points={RSI} bounds={[0, 100]} className="h-12 w-full text-info" />;
  }
  return (
    <div aria-hidden className="flex h-12 gap-1">
      {MACD.map(({ at, value }) => (
        // A column around the zero line in the middle: gains above it, losses below.
        <span key={at} className="relative flex-1">
          <span
            className={
              value < 0 ? "absolute top-1/2 w-full bg-down" : "absolute bottom-1/2 w-full bg-up"
            }
            style={{ height: `${Math.abs(value) * 12}%` }}
          />
        </span>
      ))}
    </div>
  );
}

export function MarketDesk() {
  const [symbol, setSymbol] = useState<string>(SAMPLE_SHARES[0].symbol);
  const [study, setStudy] = useState<(typeof STUDIES)[number]>("SMA 20");
  const at = SAMPLE_SHARES.findIndex((share) => share.symbol === symbol);
  const share = SAMPLE_SHARES[at] ?? SAMPLE_SHARES[0];
  const points = SHAPE.map((value, index) => value + ((index * (at + 3)) % 7));
  return (
    <div className="grid sm:grid-cols-[14rem_1fr]">
      <ul aria-label="Watchlist" className="border-b border-border p-2 sm:border-r sm:border-b-0">
        {SAMPLE_SHARES.map((item) => (
          <li key={item.symbol}>
            <button
              type="button"
              aria-pressed={item.symbol === symbol}
              onClick={() => setSymbol(item.symbol)}
              className="flex min-h-11 w-full items-center justify-between gap-3 rounded-md px-3 text-left aria-pressed:bg-accent"
            >
              <span className="text-sm font-medium">{item.symbol}</span>
              <Change value={item.change} />
            </button>
          </li>
        ))}
      </ul>
      <div className="grid min-w-0 gap-4 p-4">
        <p className="flex flex-wrap items-baseline justify-between gap-2">
          <span className="font-medium">{share.name}</span>
          <span className="num text-lg">{rupees(share.price)}</span>
        </p>
        <div className="relative h-40">
          <Line points={points} className="absolute inset-0 size-full text-primary" />
          {study === "SMA 20" && (
            <Line
              points={average(points)}
              bounds={points}
              className="absolute inset-0 size-full text-info"
            />
          )}
        </div>
        {study !== "SMA 20" && <Study name={study} />}
        <Choice label="Indicator" options={STUDIES} value={study} onChange={setStudy} />
        <p className="text-sm text-muted-foreground">
          {study === "SMA 20" ? "SMA 20 drawn over the price." : `${study} drawn under the price.`}
        </p>
      </div>
    </div>
  );
}

const HEADLINES = [
  { symbol: "ZELQORA", title: "Zelqora Energy announces a new plant", why: "Names the company" },
  { symbol: "NIMBARRA", title: "Software exports rule changes next quarter", why: "Same sector" },
  { symbol: "KAVERIN", title: "Kaverin Finance sets a date for results", why: "Names the company" },
  { symbol: "ZELQORA", title: "Fuel prices move after supply talks", why: "Sells fuel" },
] as const;
const FILTERS = ["All", "ZELQORA", "NIMBARRA", "KAVERIN"] as const;

export function News() {
  const [filter, setFilter] = useState<(typeof FILTERS)[number]>("All");
  return (
    <div className="grid gap-3 p-4">
      <Choice label="Share" options={FILTERS} value={filter} onChange={setFilter} />
      <ul className="divide-y divide-border">
        {HEADLINES.filter((item) => filter === "All" || item.symbol === filter).map((item) => (
          <li key={item.title} className="grid gap-1 py-3">
            <p className="text-sm font-medium">{item.title}</p>
            <p className="text-sm text-muted-foreground">
              {item.symbol} · {item.why} · Invented source
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

const CONDITIONS = [
  "Price at or above",
  "Price at or below",
  "Volume jumps",
  "Announcement",
] as const;

export function Alerts() {
  const [condition, setCondition] = useState<(typeof CONDITIONS)[number]>("Price at or above");
  const [added, setAdded] = useState<string[]>(["KAVERIN: Price at or below ₹1,700"]);
  const rule =
    condition === "Volume jumps"
      ? "ZELQORA: Volume jumps 3 times the average"
      : condition === "Announcement"
        ? "ZELQORA: Company announces something"
        : `ZELQORA: ${condition} ₹${condition === "Price at or above" ? "2,900" : "2,700"}`;
  const listed = added.includes(rule);
  return (
    <div className="grid gap-4 p-4">
      <Choice label="Watch for" options={CONDITIONS} value={condition} onChange={setCondition} />
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm">{rule}</p>
        <button
          type="button"
          disabled={listed}
          onClick={() => setAdded((list) => [...list, rule])}
          className="min-h-11 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground disabled:bg-accent disabled:text-muted-foreground sm:min-h-9"
        >
          {listed ? "Added" : "Add alert"}
        </button>
      </div>
      <ul aria-label="Alerts" className="divide-y divide-border border-t border-border">
        {added.map((item) => (
          <li key={item} className="py-3 text-sm">
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}
