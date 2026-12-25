import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";

import { SAMPLE_SHARES } from "../catalog";
import { Section, Window } from "../kit";
import { rupees } from "./format";

const [ZELQORA, , KAVERIN] = SAMPLE_SHARES;

/** Invented shares, in the words that the two lead rules use. */
const LEADS = [
  {
    share: ZELQORA,
    reasons: [
      "Closed at ₹2,847.40, over ₹2,790.00, its highest price of the 20 sessions before.",
      "Traded 2.6 times its usual volume.",
    ],
    against: "A fall of 1.4% would undo the whole rise of that day.",
    wrongBelow: 2808.64,
    timeline: [
      ["Announcement", "18 Dec", "Board meets to consider quarterly results"],
      ["News", "16 Dec", "Energy demand rises in the western region"],
      ["Price", "9 Dec", "Closed 5.6% higher than the day before"],
    ],
  },
  {
    share: KAVERIN,
    reasons: ["Rose 0.9% with a company announcement.", "Traded 2.1 times its usual volume."],
    against: "The rule does not read the announcement. It may be routine.",
    wrongBelow: 1726.26,
    timeline: [
      ["Announcement", "18 Dec", "New lending partnership"],
      ["Price", "2 Dec", "Closed 6.1% lower than the day before"],
      ["News", "28 Nov", "Lenders face tighter funding, report says"],
    ],
  },
] as const;

export function Leads() {
  const [symbol, setSymbol] = useState<string>(LEADS[0].share.symbol);
  const lead = LEADS.find(({ share }) => share.symbol === symbol) ?? LEADS[0];
  return (
    <Section
      id="leads"
      title="After the close, a short list with reasons."
      lead="Two fixed rules pick up to ten shares worth a look, and say what speaks against each one. A lead is not advice to buy or sell."
      className="border-t border-border bg-card/40"
    >
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Window title="Daily leads">
          <div role="group" aria-label="Sample leads" className="flex gap-2 p-4 pb-0">
            {LEADS.map(({ share }) => (
              <button
                key={share.symbol}
                type="button"
                aria-pressed={share.symbol === symbol}
                onClick={() => setSymbol(share.symbol)}
                className={cn(
                  "min-h-11 rounded-lg border px-4 text-sm font-semibold",
                  share.symbol === symbol
                    ? "border-primary bg-accent"
                    : "border-border text-muted-foreground",
                )}
              >
                {share.symbol}
              </button>
            ))}
          </div>
          <article aria-label={lead.share.symbol} className="grid gap-4 p-4 text-sm">
            <p>
              <span className="font-semibold">{lead.share.name}</span>{" "}
              <span className="text-muted-foreground">
                <span className="num">{rupees(lead.share.price)}</span> at the close
              </span>
            </p>
            <div className="grid gap-1.5">
              <h3 className="font-semibold">Reasons</h3>
              <ul className="grid list-disc gap-1 pl-5">
                {lead.reasons.map((reason) => (
                  <li key={reason}>{reason}</li>
                ))}
              </ul>
            </div>
            <div className="grid gap-1.5">
              <h3 className="font-semibold">What speaks against it</h3>
              <p>{lead.against}</p>
            </div>
            <div className="grid gap-1.5 rounded-lg border border-border bg-background p-3">
              <h3 className="font-semibold">What would prove it wrong</h3>
              <p>
                A price under <span className="num">{rupees(lead.wrongBelow)}</span>
              </p>
            </div>
          </article>
        </Window>
        <div className="grid gap-6">
          <Window title={`Stock timeline, ${lead.share.symbol}`}>
            <ul aria-label="What happened" className="divide-y divide-border">
              {lead.timeline.map(([kind, day, title]) => (
                <li key={title} className="grid gap-1 px-4 py-3.5">
                  <span className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Badge variant="outline">{kind}</Badge>
                    {day}
                  </span>
                  <span className="text-sm font-medium">{title}</span>
                </li>
              ))}
            </ul>
          </Window>
          <ul className="grid gap-3 text-muted-foreground">
            <li>Test a rule on past prices, and see how past leads did.</li>
            <li>
              The evening brief researches the top few. Without an AI model it lists facts and does
              not weigh them.
            </li>
            <li>
              The timeline shows 90 days of announcements, linked news and price moves of 5% or
              more.
            </li>
          </ul>
        </div>
      </div>
    </Section>
  );
}
