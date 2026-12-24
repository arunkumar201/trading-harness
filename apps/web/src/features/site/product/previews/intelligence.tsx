import { CheckIcon } from "lucide-react";
import { useState } from "react";

import { Progress } from "@/components/ui/progress";

import { Choice } from "./bits";

const RESEARCHERS = ["Price", "Market", "Company", "News", "Risk", "Strategy", "Forecast"] as const;
const SIDES = ["For", "Against"] as const;
const CLAIMS: Record<(typeof SIDES)[number], readonly [string, string][]> = {
  For: [
    ["Sales grew in each of the last four quarters.", "Invented filing, quarterly results"],
    ["The price is above its 200-session average.", "Sample daily prices"],
  ],
  Against: [
    ["Money owed by customers grew faster than sales.", "Invented filing, balance sheet"],
    ["Volume fell over the last ten sessions.", "Sample daily prices"],
  ],
};

export function Research() {
  const [side, setSide] = useState<(typeof SIDES)[number]>("For");
  return (
    <div className="grid gap-4 p-4">
      <ul aria-label="Researchers" className="flex flex-wrap gap-2">
        {RESEARCHERS.map((name) => (
          <li
            key={name}
            className="flex items-center gap-1.5 rounded-full border border-border px-3 py-1 text-sm"
          >
            <CheckIcon aria-hidden className="size-3.5 text-up" />
            {name}
          </li>
        ))}
      </ul>
      <Choice label="Side of the argument" options={SIDES} value={side} onChange={setSide} />
      <p className="text-xs text-muted-foreground">
        The for and against debate needs a Gemini key.
      </p>
      <ul className="grid gap-3">
        {CLAIMS[side].map(([claim, source]) => (
          <li key={claim} className="grid gap-1 rounded-lg border border-border bg-background p-3">
            <p className="text-sm">{claim}</p>
            <p className="text-xs text-muted-foreground">Source: {source}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

const AHEAD = ["5 sessions", "20 sessions"] as const;

export function Forecasts() {
  const [ahead, setAhead] = useState<(typeof AHEAD)[number]>("5 sessions");
  const chance = ahead === "5 sessions" ? 54 : 48;
  return (
    <div className="grid gap-4 p-4">
      <p className="font-medium">ZELQORA</p>
      <Choice label="How far ahead" options={AHEAD} value={ahead} onChange={setAhead} />
      <div className="grid gap-2">
        <p className="flex justify-between gap-2 text-sm">
          <span>Chance of a gain, before costs</span>
          <span className="num">{chance}%</span>
        </p>
        <Progress aria-label="Chance of a gain" value={chance} className="h-1.5" />
      </div>
      <p className="text-sm text-muted-foreground">
        Track record: too few finished forecasts to say. Treat this as an estimate that is often
        wrong.
      </p>
    </div>
  );
}

export function Assistant() {
  const [answer, setAnswer] = useState<"" | "sent" | "left">("");
  return (
    <div className="grid gap-3 p-4">
      <p className="ml-auto max-w-[85%] rounded-xl bg-accent px-3 py-2 text-sm">
        Buy 25 ZELQORA on paper, if my limits allow it.
      </p>
      <p className="max-w-[90%] text-sm text-muted-foreground">
        I checked your limits and the sample price. Here is a draft. It is not sent until you
        confirm.
      </p>
      <div className="grid gap-3 rounded-xl border border-primary/50 bg-background p-4">
        <p className="text-sm font-medium">Buy 25 ZELQORA, market order, paper account</p>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setAnswer("sent")}
            className="min-h-11 rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground"
          >
            Confirm
          </button>
          <button
            type="button"
            onClick={() => setAnswer("left")}
            className="min-h-11 rounded-md border border-border px-4 text-sm"
          >
            Not now
          </button>
        </div>
        <p role="status" className="min-h-6 text-sm text-muted-foreground">
          {answer === "sent" &&
            "In this preview nothing is sent. In the app the paper order would now wait."}
          {answer === "left" && "Left as a draft. Nothing was ordered."}
        </p>
      </div>
    </div>
  );
}

export function Goals() {
  const [runs, setRuns] = useState(1);
  return (
    <div className="grid gap-4 p-4">
      <div className="grid gap-1 rounded-lg border border-border bg-background p-3">
        <p className="text-sm font-medium">Tell me what changed for the shares on my watchlist</p>
        <p className="text-xs text-muted-foreground">Every weekday at 18:00 IST</p>
      </div>
      <button
        type="button"
        onClick={() => setRuns((count) => count + 1)}
        className="min-h-11 rounded-md border border-border px-4 text-sm font-medium"
      >
        Run now
      </button>
      <ul aria-label="Reports" className="divide-y divide-border">
        {Array.from({ length: runs }, (_, at) => (
          <li key={at} className="py-3 text-sm">
            Report {runs - at}: ZELQORA rose on sample prices, KAVERIN set a results date.
          </li>
        ))}
      </ul>
    </div>
  );
}
