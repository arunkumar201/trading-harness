import { MAX_RUNS, type useResearchRuns } from "@/api/research-queries";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SymbolName } from "@/components/symbol-name";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

import { STATUS_WORDS } from "./status-words";

interface RunListProps {
  query: ReturnType<typeof useResearchRuns>;
  selectedId: string | null;
  onSelect: (id: string) => void;
}

export function RunList({ query, selectedId, onSelect }: RunListProps) {
  const { data, error, isRefetchError, refetch } = query;
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading research runs" rows={3} />;
  }
  const { runs } = data.data;
  if (!runs.length) {
    return <p className="p-3 text-muted-foreground">Research you start is listed here.</p>;
  }
  return (
    <>
      {isRefetchError && (
        <p role="alert" className="px-3 pt-2 text-xs text-muted-foreground">
          Last refresh failed. This list may be old.
        </p>
      )}
      <ul aria-label="Research runs">
        {runs.map((run) => (
          <li key={run.run_id} className="border-b">
            <button
              type="button"
              aria-current={run.run_id === selectedId ? "true" : undefined}
              onClick={() => onSelect(run.run_id)}
              className={cn(
                "flex w-full min-w-0 flex-col gap-0.5 px-3 py-1.5 text-left hover:bg-accent",
                "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset",
                "aria-[current]:bg-accent aria-[current]:shadow-[inset_2px_0_var(--primary)]",
              )}
            >
              <span className="flex w-full items-baseline justify-between gap-2">
                <SymbolName symbol={run.symbol} className="min-w-0 font-medium" />
                <span className={cn("shrink-0", run.status === "failed" && "text-destructive")}>
                  {STATUS_WORDS[run.status]}
                </span>
              </span>
              {run.question && <bdi className="w-full truncate text-xs">{run.question}</bdi>}
              <span className="text-xs text-muted-foreground">
                {formatDateTime(run.created_at)}
                {run.depth === "committee" && ", Committee"}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {runs.length === MAX_RUNS && (
        <p className="px-3 py-2 text-xs text-muted-foreground">
          Only the newest {MAX_RUNS} are listed.
        </p>
      )}
    </>
  );
}
