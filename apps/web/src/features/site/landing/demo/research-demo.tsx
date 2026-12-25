import { SearchIcon } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";

import { SAMPLE_SHARES } from "../../catalog";
import { Ask, DemoFrame, Picker, Progress } from "./frame";

const SHARES = SAMPLE_SHARES.map(({ symbol, name }) => ({
  key: symbol,
  title: symbol,
  note: name,
}));

const POINTS = [
  {
    side: "Bull",
    tone: "up",
    text: "Cash from operations kept pace with profit.",
    source: "Invented filing",
  },
  {
    side: "Bear",
    tone: "down",
    text: "Customers are taking longer to pay.",
    source: "Invented balance sheet",
  },
  {
    side: "Risk review",
    tone: "warning",
    text: "A price target from an unknown blog was left out.",
    source: "Source check",
  },
] as const;

export function ResearchDemo() {
  const [symbol, setSymbol] = useState<(typeof SAMPLE_SHARES)[number]["symbol"]>("ZELQORA");
  const [done, setDone] = useState(false);
  return (
    <DemoFrame
      list={
        <Picker
          label="Ask about"
          options={SHARES}
          value={symbol}
          onPick={(key) => {
            setSymbol(key);
            setDone(false);
          }}
        />
      }
      ask={
        <Ask title="Start the run?">
          <p className="text-sm">What speaks for and against {symbol}?</p>
          <p className="text-xs text-muted-foreground">
            The bull and bear debate needs an AI model key and uses the AI budget. Without a key, a
            report lists facts without analysis.
          </p>
          <Button
            type="button"
            className="h-11 aria-disabled:cursor-default aria-disabled:opacity-50"
            aria-disabled={done}
            onClick={() => setDone(true)}
          >
            <SearchIcon aria-hidden />
            Start research
          </Button>
        </Ask>
      }
    >
      <Progress steps={["Plan", "Sources", "Claims", "Both sides"]} reached={done ? 4 : 1} />
      <div role="status" className="grid gap-3">
        {done ? (
          <ul aria-label={`Points on ${symbol}`} className="grid gap-3">
            {POINTS.map((point) => (
              <li
                key={point.side}
                className="grid animate-in gap-1.5 rounded-xl border border-border p-4 fade-in"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <Badge variant={point.tone}>{point.side}</Badge>
                  <span className="text-xs text-muted-foreground">{point.source}</span>
                </div>
                <p className="text-sm">{point.text}</p>
              </li>
            ))}
          </ul>
        ) : (
          <p className="rounded-xl border border-dashed border-border p-6 text-sm text-muted-foreground">
            The plan for {symbol} is ready: read its sources, check each claim, then argue both
            sides. Press Start research to see a sample report.
          </p>
        )}
      </div>
    </DemoFrame>
  );
}
