import { useState } from "react";

import { errorMessage } from "@/api/client";
import {
  isAtWork,
  useDeleteGoal,
  useGoalReport,
  useGoalRuns,
  usePauseGoal,
  useRunGoal,
} from "@/api/goal-queries";
import { useRefusal } from "@/api/roles";
import type { Goal, GoalRun } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SavedAnswer } from "@/features/chat";
import { formatDate, formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { GoalForm } from "./goal-form";
import { RUN_STATES, scheduleText, STATES } from "./words";

interface GoalViewProps {
  goal: Goal;
  /** The report that the address asks for. Null shows the newest. */
  report: string | null;
  onOpenReport: (id: string | null) => void;
  onDeleted: () => void;
}

export function GoalView({ goal, report, onOpenReport, onDeleted }: GoalViewProps) {
  const { data: runs, error, refetch } = useGoalRuns(goal.id);
  const open = runs?.find(({ id }) => id === report) ?? runs?.[0] ?? null;
  return (
    <div className="grid gap-5">
      <Summary
        goal={goal}
        isAtWork={runs?.some(isAtWork) ?? false}
        onStarted={() => onOpenReport(null)}
        onDeleted={onDeleted}
      />
      {!runs && error && <ErrorState error={error} onRetry={() => void refetch()} />}
      {!runs && !error && <LoadingState label="Loading the reports" />}
      {runs && !open && (
        <p className="text-muted-foreground">
          No report yet. The first one comes at the time you chose, or press “Run now”.
        </p>
      )}
      {runs && open && (
        <div className="grid items-start gap-5 xl:grid-cols-[13rem_1fr]">
          <nav aria-label="Reports" className="max-h-48 overflow-y-auto xl:max-h-none">
            <ul className="grid gap-0.5">
              {runs.map((run) => (
                <li key={run.id}>
                  <button
                    type="button"
                    aria-current={run.id === open.id ? "page" : undefined}
                    onClick={() => onOpenReport(run.id)}
                    className={cn(
                      "w-full rounded-md px-2 py-1.5 text-left outline-none hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring",
                      run.id === open.id && "bg-accent font-medium",
                    )}
                  >
                    {formatDateTime(run.created_at)}
                    <span
                      className={cn(
                        "block text-xs font-normal text-muted-foreground",
                        run.status === "failed" && "text-destructive",
                      )}
                    >
                      {RUN_STATES[run.status]}
                      {!run.scheduled && ", run by you"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </nav>
          <Report goal={goal.id} run={open} />
        </div>
      )}
    </div>
  );
}

function Report({ goal, run }: { goal: string; run: GoalRun }) {
  const { data, error, refetch } = useGoalReport(goal, run);
  const title = `Report of ${formatDateTime(run.created_at)}`;
  return (
    <article aria-label={title} className="grid min-w-0 gap-3 rounded-lg border bg-card p-4">
      <h4 className="font-medium">{title}</h4>
      {isAtWork(run) && (
        <p role="status" className="text-muted-foreground">
          {run.status === "waiting"
            ? "It waits for its turn. You can leave this page."
            : "The assistant is reading and writing. You can leave this page."}
        </p>
      )}
      {run.status === "failed" && (
        <p className="border-l-2 border-destructive pl-2 text-destructive">{run.error}</p>
      )}
      {!isAtWork(run) && !data && error && (
        <ErrorState error={error} onRetry={() => void refetch()} />
      )}
      {!isAtWork(run) && !data && !error && <LoadingState label="Loading the report" />}
      {data && (data.report || data.tool_calls.length > 0) && (
        <SavedAnswer id={data.id} text={data.report} steps={data.tool_calls} />
      )}
    </article>
  );
}

function Summary({
  goal,
  isAtWork,
  onStarted,
  onDeleted,
}: {
  goal: Goal;
  isAtWork: boolean;
  onStarted: () => void;
  onDeleted: () => void;
}) {
  const [asks, setAsks] = useState(false);
  const [edits, setEdits] = useState(false);
  const run = useRunGoal();
  const pause = usePauseGoal();
  const remove = useDeleteGoal();
  const canChange = useRefusal("trader", "Changing a goal") === null;
  const busy = run.isPending || pause.isPending || remove.isPending;
  const error = run.error ?? pause.error ?? remove.error;
  const isOver = goal.state === "ended";
  const begin = () => {
    run.reset();
    pause.reset();
    remove.reset();
  };
  if (edits) {
    return (
      <GoalForm goal={goal} onSaved={() => setEdits(false)} onCancel={() => setEdits(false)} />
    );
  }
  return (
    <section aria-label="Goal" className="grid gap-3">
      <h3 className="max-w-prose text-base font-medium break-words whitespace-pre-wrap">
        {goal.text}
      </h3>
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-muted-foreground">
        <Badge variant={goal.state === "active" ? "secondary" : "outline"}>
          {STATES[goal.state]}
        </Badge>
        <span>{scheduleText(goal)}</span>
        <span>
          {isOver ? "Ended" : "Until"} {formatDate(goal.ends_on)}
        </span>
        {goal.next_run_at && (
          <span>Next run: {formatDateTime(goal.next_run_at, { zoneName: true })}</span>
        )}
      </p>
      {canChange && (
        <div className="flex flex-wrap gap-2">
          {!isOver && (
            <>
              <Button
                size="sm"
                disabled={busy || isAtWork}
                onClick={() => {
                  begin();
                  run.mutate(goal.id, { onSuccess: onStarted });
                }}
              >
                Run now
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => {
                  begin();
                  pause.mutate({ id: goal.id, paused: goal.state === "active" });
                }}
              >
                {goal.state === "active" ? "Pause" : "Take up again"}
              </Button>
            </>
          )}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setEdits(true)}>
            Edit
          </Button>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsks(true)}>
            Delete
          </Button>
        </div>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
      <AlertDialog open={asks} onOpenChange={setAsks}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete this goal?</AlertDialogTitle>
            <AlertDialogDescription>
              It is deleted for good, with all of its reports. Alerts that you set from a report
              stay.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Keep it</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                begin();
                remove.mutate(goal.id, { onSuccess: onDeleted });
              }}
            >
              Delete goal
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
