import { ClipboardCheckIcon, EyeIcon, ListChecksIcon, SparklesIcon } from "lucide-react";

import { Window, Section } from "../kit";
import { rupees } from "./format";

const STEPS = [
  {
    icon: EyeIcon,
    title: "Watch",
    text: "Keep a watchlist, open a chart and screen shares by sector, unusual volume, RSI and more.",
  },
  {
    icon: SparklesIcon,
    title: "Ask",
    text: "Ask about a share. With an AI model connected, research weighs both sides and shows where each claim came from.",
  },
  {
    icon: ListChecksIcon,
    title: "Check",
    text: "Review the order first: its value, its costs and what it does to your limits.",
  },
  {
    icon: ClipboardCheckIcon,
    title: "Review",
    text: "Follow the fill, see how the paper account did and who changed what.",
  },
];

const REVIEW = [
  ["Order", "Buy 25 ZELQORA"],
  ["Value", rupees(71_185)],
  ["Order limit", rupees(200_000)],
  ["Result", "Within your limits"],
] as const;

export function HowItWorks() {
  return (
    <Section
      id="how"
      title="From a question to a recorded paper order."
      lead="Four steps, and you decide at the one that matters."
      className="border-t border-border bg-card/40"
    >
      <div className="grid items-start gap-10 lg:grid-cols-[1.1fr_1fr]">
        <ol className="grid">
          {STEPS.map(({ icon: Icon, title, text }) => (
            <li
              key={title}
              className="group relative grid grid-cols-[3rem_1fr] gap-4 pb-8 last:pb-0"
            >
              <span
                aria-hidden
                className="absolute top-12 bottom-0 left-6 w-px bg-primary/40 group-last:hidden"
              />
              <span className="grid size-12 place-items-center rounded-full border border-primary/50 bg-background">
                <Icon aria-hidden className="size-5 text-primary" strokeWidth={1.75} />
              </span>
              <div className="grid content-start gap-1">
                <h3 className="text-xl font-semibold tracking-tight">{title}</h3>
                <p className="max-w-[52ch] text-muted-foreground">{text}</p>
              </div>
            </li>
          ))}
        </ol>
        <Window title="Order review" className="lg:sticky lg:top-24">
          <dl className="grid p-5">
            {REVIEW.map(([term, value]) => (
              <div
                key={term}
                className="flex items-baseline justify-between gap-4 border-b border-border py-3 last:border-b-0"
              >
                <dt className="text-sm text-muted-foreground">{term}</dt>
                <dd className="num text-right text-sm font-semibold">{value}</dd>
              </div>
            ))}
          </dl>
        </Window>
      </div>
    </Section>
  );
}
