import { useAccount, usePerformance } from "@/api/queries";
import type { AccountSnapshot, Metric, PaperPerformance } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import {
  formatDate,
  formatSession,
  formatPercent,
  formatPrice,
  formatQuantity,
} from "@/lib/format";

import { EquityChart } from "./equity-chart";

/** The API sends fractions, and the formatters want percent. */
const percent = ({ value }: Metric, signed = true) =>
  formatPercent(value === null ? null : value * 100, { signed });

const selectHasDollars = (account: AccountSnapshot) => account.total !== null;

/** How the paper account did since it opened, beside a benchmark. */
export function PerformancePanel() {
  const { data, error, isRefetchError, refetch } = usePerformance();
  const hasDollars = useAccount(selectHasDollars).data === true;
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading performance" />;
  }
  if (!data.points.length) {
    return (
      <EmptyState title="No performance yet">
        The first figures come after the account&apos;s first session.
      </EmptyState>
    );
  }
  return (
    <div className="@container flex h-full min-h-0 flex-col">
      <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-0.5 border-b px-3 py-1 text-xs">
        <span>
          {formatDate(data.since)} to {formatSession(data.as_of)}
        </span>
        <span className="text-muted-foreground">
          {formatQuantity(data.sessions)} {data.sessions === 1 ? "session" : "sessions"}
        </span>
        {isRefetchError && (
          <span role="alert" className="w-full text-destructive">
            Last refresh failed. These figures may be old.
          </span>
        )}
      </div>
      {/* Nothing but the chart's link takes focus, so the scroll area must, or the keyboard can't scroll it. */}
      <div
        role="region"
        aria-label="Paper performance"
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        className="min-h-0 flex-1 overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
      >
        <div className="border-b @3xl:grid @3xl:grid-cols-[23rem_minmax(0,1fr)]">
          <Figures data={data} />
          {data.points.length > 1 ? (
            <EquityChart points={data.points} />
          ) : (
            <p className="p-3 text-muted-foreground">
              The curve starts with the account&apos;s second session.
            </p>
          )}
        </div>
        <p className="px-3 py-2 text-xs text-muted-foreground">
          {hasDollars &&
            "The whole account in rupees, with its dollars at the exchange rate of each day. "}
          Returns are after charges. Benchmark: {data.benchmark.name}. {data.benchmark.note} Prices:{" "}
          {data.source}.
        </p>
      </div>
    </div>
  );
}

function Figures({ data }: { data: PaperPerformance }) {
  const items: { name: string; metric: Metric; value: string; note: string }[] = [
    {
      name: "Total return",
      metric: data.total_return,
      value: percent(data.total_return),
      note: "Since the account opened",
    },
    {
      name: "Benchmark return",
      metric: data.benchmark.total_return,
      value: percent(data.benchmark.total_return),
      note: "Over the same sessions",
    },
    {
      name: "Against the benchmark",
      metric: data.excess_return,
      value: percent(data.excess_return),
      note: "The gap between the two",
    },
    {
      name: "Largest fall",
      metric: data.max_drawdown,
      value: percent(data.max_drawdown),
      note: "From the highest value so far",
    },
    {
      name: "Volatility a year",
      metric: data.volatility,
      value: percent(data.volatility, false),
      note: "How much the value moves",
    },
    {
      name: "Sharpe ratio",
      metric: data.sharpe,
      value: formatPrice(data.sharpe.value),
      note: "Return for each unit of risk",
    },
  ];
  return (
    <dl className="grid grid-cols-2 gap-px border-b bg-border @md:grid-cols-3 @3xl:grid-cols-2 @3xl:border-r @3xl:border-b-0">
      {items.map(({ name, metric, value, note }) => (
        <div key={name} className="flex min-w-0 flex-col bg-card px-3 py-1">
          <dt className="text-xs text-muted-foreground">{name}</dt>
          <dd className="text-base font-semibold">{value}</dd>
          <dd className="text-xs text-muted-foreground">
            {metric.value === null ? (metric.reason ?? "No reason was given.") : note}
          </dd>
        </div>
      ))}
    </dl>
  );
}
