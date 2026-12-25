import { CheckIcon, PlayIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";

import { Ask, DemoFrame, Picker, Progress } from "./frame";

const RULES = [
  { key: "momentum", title: "Momentum", note: "Buy recent strength" },
  { key: "reversion", title: "Mean reversion", note: "Buy recent weakness" },
] as const;

const REPORT = [
  "Return after costs, beside holding every share equally",
  "The largest fall from a peak",
  "Each order, with its charges",
  "Warnings about what the result can’t tell you",
];

/** What a backtest report holds. No figures: a made-up return would read as a promise. */
export function BacktestDemo() {
  const [rule, setRule] = useState<(typeof RULES)[number]["key"]>("momentum");
  const [done, setDone] = useState(false);
  const title = RULES.find((one) => one.key === rule)?.title ?? "";
  return (
    <DemoFrame
      list={
        <Picker
          label="Strategies"
          options={RULES}
          value={rule}
          onPick={(key) => {
            setRule(key);
            setDone(false);
          }}
        />
      }
      ask={
        <Ask title="Run this test?">
          <p className="text-sm">{title} on past prices, with practice capital.</p>
          <p className="text-xs text-muted-foreground">
            It only sees data that existed on each day.
          </p>
          <Button
            type="button"
            className="h-11 aria-disabled:cursor-default aria-disabled:opacity-50"
            aria-disabled={done}
            onClick={() => setDone(true)}
          >
            <PlayIcon aria-hidden />
            Run backtest
          </Button>
        </Ask>
      }
    >
      <Progress steps={["Rule", "Replay", "Charges", "Report"]} reached={done ? 4 : 1} />
      <p role="status" className="text-sm font-semibold">
        {done
          ? `The sample run of ${title} is ready. Its report holds:`
          : `A ${title} report holds:`}
      </p>
      <ul className="grid gap-2">
        {REPORT.map((line) => (
          <li
            key={line}
            className="flex items-center gap-3 rounded-xl border border-border px-4 py-3 text-sm"
          >
            <CheckIcon
              aria-hidden
              className={done ? "size-4 shrink-0 text-up" : "size-4 shrink-0 text-muted-foreground"}
            />
            {line}
          </li>
        ))}
      </ul>
    </DemoFrame>
  );
}
