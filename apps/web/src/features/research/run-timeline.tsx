import { isActive } from "@/api/research-queries";
import type { ResearchStep } from "@/api/types";
import { cn } from "@/lib/utils";

import { type Timeline, useTimeline } from "./use-timeline";

const NAMES: Record<string, string> = {
  price: "Price researcher",
  market: "Market researcher",
  company: "Company researcher",
  news: "News researcher",
  risk: "Risk researcher",
  strategy: "Strategy researcher",
  forecast: "Forecast researcher",
  review: "Reviewer",
  bull: "Bull",
  bear: "Bear",
  risk_review: "Risk review",
};
const nameOf = (step: string): string => NAMES[step] ?? step;

type State = "waiting" | "stopped" | ResearchStep["state"];
const WORDS: Record<State, string> = {
  waiting: "Waiting",
  working: "Working",
  done: "Done",
  failed: "Failed",
  stopped: "Not finished",
};
const DOTS: Record<State, string> = {
  waiting: "border border-muted-foreground",
  working: "bg-primary motion-safe:animate-pulse",
  done: "bg-foreground/60",
  failed: "bg-destructive",
  stopped: "border border-muted-foreground",
};

const seconds = (from: string, to: string): string => {
  const taken = (Date.parse(to) - Date.parse(from)) / 1000;
  return taken < 1 ? "under 1 s" : `${Math.round(taken)} s`;
};

const stateOf = ({ status, steps }: Timeline, step: string): State => {
  const state = steps.get(step)?.state;
  if (state === "done" || state === "failed") return state;
  if (!isActive(status)) return "stopped";
  return state ?? "waiting";
};

/** Each researcher of a run and how far it is, as it happens. */
export function RunTimeline({ id }: { id: string }) {
  const { timeline, isLost } = useTimeline(id);
  if (!timeline) {
    return (
      <p className="text-xs text-muted-foreground">
        {isLost ? "The steps can't be read now. Trying again." : "Reading the steps…"}
      </p>
    );
  }
  const { order, steps } = timeline;
  const over = order.filter((step) => ["done", "failed"].includes(stateOf(timeline, step)));
  const last = [...steps.values()].filter(({ state }) => state !== "working").at(-1);
  return (
    <div className="w-full">
      {/* Only what is over, so that a screen reader isn't interrupted at every change. */}
      <p aria-live="polite" className="sr-only">
        {last && isActive(timeline.status) && `${nameOf(last.step)}: ${WORDS[last.state]}`}
      </p>
      <p className="text-xs text-muted-foreground">
        {over.length} of {order.length} steps are over.
        {isLost && " The connection was lost. Trying again."}
      </p>
      <ol aria-label="Steps" className="mt-1 flex flex-col">
        {order.map((step) => {
          const state = stateOf(timeline, step);
          const news = steps.get(step);
          return (
            <li
              key={step}
              className="grid grid-cols-[auto_minmax(0,1fr)_auto] items-baseline gap-x-2 border-b py-1 last:border-b-0"
            >
              <span aria-hidden className={cn("size-2 rounded-full", DOTS[state])} />
              <span>{nameOf(step)}</span>
              <span className={cn("text-xs", state === "failed" && "text-destructive")}>
                {WORDS[state]}
                {news && (state === "done" || state === "failed") && (
                  <span className="text-muted-foreground">
                    , {seconds(news.startedAt, news.at)}
                  </span>
                )}
              </span>
              {news?.detail && (
                <span className="col-start-2 col-end-4 text-xs break-words text-muted-foreground">
                  <bdi>{news.detail}</bdi>
                </span>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
