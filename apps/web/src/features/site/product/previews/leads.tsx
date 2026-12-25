import { useState } from "react";

import { Badge } from "@/components/ui/badge";

import { Choice } from "./bits";

const VIEWS = ["Latest list", "Evening brief", "Past leads"] as const;

const LEADS = [
  {
    symbol: "ZELQORA",
    reason: "Closed over its highest price of the 20 sessions before, on unusual volume.",
    against: "A fall of 3% would undo the whole rise of that day.",
    wrong: "₹2,808",
  },
  {
    symbol: "KAVERIN",
    reason: "Rose with a company announcement, on unusual volume.",
    against: "The rule does not read the announcement. It may be routine.",
    wrong: "₹1,726",
  },
] as const;

/** No return figures: a made-up record must not read as how the leads do. */
const PAST = [
  { symbol: "OSTRIVANE", when: "8 sessions ago", five: "Finished", twenty: "Not over" },
  { symbol: "NIMBARRA", when: "25 sessions ago", five: "Finished", twenty: "Finished" },
] as const;

function Latest() {
  return (
    <ul className="grid gap-3">
      {LEADS.map(({ symbol, reason, against, wrong }) => (
        <li key={symbol} className="grid gap-2 rounded-lg border border-border bg-background p-3">
          <p className="text-sm font-semibold">{symbol}</p>
          <p className="text-sm">{reason}</p>
          <p className="text-sm text-muted-foreground">Against: {against}</p>
          <p className="text-sm text-muted-foreground">
            What would prove it wrong: a price under <span className="num">{wrong}</span>
          </p>
        </li>
      ))}
    </ul>
  );
}

function Brief() {
  return (
    <div className="grid gap-3 rounded-lg border border-border bg-background p-3">
      <p className="text-sm font-semibold">1. ZELQORA</p>
      <div>
        <p className="text-xs font-semibold">Speaks for</p>
        <p className="text-sm">It did better than most of its sector over the last month.</p>
      </div>
      <div>
        <p className="text-xs font-semibold">Speaks against</p>
        <p className="text-sm">It has already risen for several sessions.</p>
      </div>
      <p className="text-xs text-muted-foreground">
        With no AI model, the brief lists what was found and weighs nothing.
      </p>
    </div>
  );
}

function Past() {
  return (
    <div className="grid gap-3">
      <p className="text-sm">Too few results to judge: 3 of the 100 it takes.</p>
      <ul className="divide-y divide-border border-t border-border">
        {PAST.map(({ symbol, when, five, twenty }) => (
          <li key={symbol} className="grid gap-1.5 py-3 text-sm">
            <p className="flex justify-between gap-3">
              <span className="font-semibold">{symbol}</span>
              <span className="text-muted-foreground">{when}</span>
            </p>
            <p className="flex flex-wrap gap-2">
              <Badge variant="outline">5 sessions: {five}</Badge>
              <Badge variant="outline">20 sessions: {twenty}</Badge>
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function DailyLeads() {
  const [view, setView] = useState<(typeof VIEWS)[number]>("Latest list");
  return (
    <div className="grid gap-4 p-4">
      <Choice label="Leads view" options={VIEWS} value={view} onChange={setView} />
      {view === "Latest list" ? <Latest /> : view === "Evening brief" ? <Brief /> : <Past />}
    </div>
  );
}

const SYMBOLS = ["ZELQORA", "KAVERIN"] as const;
const EVENTS: Record<(typeof SYMBOLS)[number], readonly (readonly string[])[]> = {
  ZELQORA: [
    ["Price", "Today", "Price up 6% from the close before", "Sample market"],
    ["Announcement", "Yesterday", "Zelqora Energy announces a new plant", "Invented filing"],
    ["News", "3 days ago", "Fuel prices move after supply talks", "Invented source"],
  ],
  KAVERIN: [
    ["Announcement", "Today", "Kaverin Finance sets a date for results", "Invented filing"],
    ["News", "Last week", "Lending rules change for finance firms", "Invented source"],
  ],
};

export function StockTimeline() {
  const [symbol, setSymbol] = useState<(typeof SYMBOLS)[number]>("ZELQORA");
  return (
    <div className="grid gap-4 p-4">
      <Choice label="Share" options={SYMBOLS} value={symbol} onChange={setSymbol} />
      <ul aria-label="What happened" className="divide-y divide-border">
        {EVENTS[symbol].map(([kind, when, title, source]) => (
          <li key={title} className="grid gap-1 py-3">
            <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Badge variant="outline">{kind}</Badge>
              {when}
            </p>
            <p className="text-sm font-medium">{title}</p>
            <p className="text-xs text-muted-foreground">{source}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}
