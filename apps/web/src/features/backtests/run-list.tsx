import { useBacktests } from "@/api/queries";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { formatDateTime, formatPercent, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";

import { toPercent } from "./comparison";
import { STRATEGY_INFO } from "./strategies";

interface RunListProps {
  selectedId: string | null;
  onSelect: (id: string) => void;
}

export function RunList({ selectedId, onSelect }: RunListProps) {
  const { data, error, refetch } = useBacktests();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading earlier backtests" rows={3} />;
  }
  if (!data.length) {
    return <p className="p-3 text-muted-foreground">Backtests you run are listed here.</p>;
  }
  return (
    <ul aria-label="Earlier backtests">
      {data.map((run) => (
        <li key={run.id} className="border-b">
          <button
            type="button"
            aria-current={run.id === selectedId ? "true" : undefined}
            onClick={() => onSelect(run.id)}
            className={cn(
              "flex w-full flex-col gap-0.5 px-3 py-1.5 text-left hover:bg-accent",
              "focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none focus-visible:ring-inset",
              "aria-[current]:bg-accent aria-[current]:shadow-[inset_2px_0_var(--primary)]",
            )}
          >
            <span className="flex w-full items-baseline justify-between gap-2">
              <span className="truncate font-medium">
                {STRATEGY_INFO[run.strategy]?.title ?? run.strategy}
              </span>
              <span className={toneClass(run.metrics.net_cagr)}>
                {formatPercent(toPercent(run.metrics.net_cagr))}
              </span>
            </span>
            <span className="flex w-full items-center justify-between gap-2 text-xs text-muted-foreground">
              {formatDateTime(run.created_at)}
              {run.synthetic && <SampleBadge label="Sample" />}
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}
