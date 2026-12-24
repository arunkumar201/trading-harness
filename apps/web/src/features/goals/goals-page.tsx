import { ArrowLeftIcon, PlusIcon } from "lucide-react";
import { useMemo } from "react";

import { useGoals } from "@/api/goal-queries";
import type { Goal } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { useLeaveForPanels } from "@/features/chat";
import { cn } from "@/lib/utils";
import { useWatchSymbols } from "@/live/hooks";
import { usePreferences } from "@/workspace/preferences";

import { GoalForm } from "./goal-form";
import { GoalView } from "./goal-view";
import { useGoalsView } from "./url-params";
import { RUN_STATES, scheduleText, STATES } from "./words";

/** What the assistant looks at by itself: every goal on the left, the open one and its reports beside it. */
export function GoalsPage() {
  const { goal: openId, report, close, openGoal, openReport } = useGoalsView();
  const { data, error, refetch } = useGoals();
  const goal = data?.goals.find(({ id }) => id === openId);
  useLeaveForPanels(close);
  // The top bar tells how the prices are, and it knows only while somebody follows some.
  const symbol = usePreferences((state) => state.symbol);
  const watchlist = usePreferences((state) => state.watchlist);
  useWatchSymbols(useMemo(() => [symbol, ...watchlist], [symbol, watchlist]));

  return (
    <div className="flex h-full min-h-0 flex-col bg-card">
      <div className="flex h-11 shrink-0 items-center gap-2 border-b px-2 sm:px-3">
        <Button size="sm" variant="ghost" onClick={close}>
          <ArrowLeftIcon aria-hidden />
          Workspace
        </Button>
        <h2 className="min-w-0 flex-1 truncate text-sm font-medium">Schedules</h2>
      </div>
      {!data && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!data && !error && <LoadingState label="Loading your goals" />}
      {data && (
        <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row md:overflow-hidden">
          <aside className="shrink-0 border-b bg-background md:w-72 md:overflow-y-auto md:border-r md:border-b-0">
            <div className="p-3">
              <Button size="sm" className="w-full" onClick={() => openGoal(null)}>
                <PlusIcon aria-hidden />
                New goal
              </Button>
            </div>
            <nav aria-label="Your goals" className="px-2 pb-3">
              {data.goals.length === 0 && (
                <p className="px-2 text-muted-foreground">Your goals will be listed here.</p>
              )}
              <ul className="grid gap-0.5">
                {data.goals.map((item) => (
                  <Row
                    key={item.id}
                    goal={item}
                    isOpen={item.id === openId}
                    onOpen={() => openGoal(item.id)}
                  />
                ))}
              </ul>
            </nav>
          </aside>
          <div className="min-w-0 flex-1 p-4 sm:p-6 md:overflow-y-auto">
            {goal ? (
              <GoalView
                key={goal.id}
                goal={goal}
                report={report}
                onOpenReport={openReport}
                onDeleted={() => openGoal(null)}
              />
            ) : openId ? (
              <EmptyState title="This goal is no longer here">
                It was deleted, or it belongs to somebody else.
              </EmptyState>
            ) : (
              // The new one is the last of the answer.
              <GoalForm onSaved={({ goals }) => openGoal(goals.at(-1)?.id ?? null)} />
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function Row({ goal, isOpen, onOpen }: { goal: Goal; isOpen: boolean; onOpen: () => void }) {
  const { newest_run: newest } = goal;
  return (
    <li>
      <button
        type="button"
        aria-current={isOpen ? "page" : undefined}
        onClick={onOpen}
        className={cn(
          "w-full rounded-md px-2 py-1.5 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring",
          isOpen && "bg-accent",
        )}
      >
        <span className={cn("line-clamp-2 break-words", isOpen && "font-medium")}>{goal.text}</span>
        <span className="block text-xs text-muted-foreground">
          {goal.state === "active" ? scheduleText(goal) : STATES[goal.state]}
          {newest && newest.status !== "done" && (
            <span className={cn(newest.status === "failed" && "text-destructive")}>
              , last run: {RUN_STATES[newest.status].toLowerCase()}
            </span>
          )}
        </span>
      </button>
    </li>
  );
}
