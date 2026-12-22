import { useOverview } from "@/api/queries";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { formatQuantity } from "@/lib/format";
import { useFeedStatus } from "@/live/hooks";

/** How many stocks rose and fell, above the list. */
export function MarketLine() {
  const { data, isError, refetch } = useOverview();
  const livePricesAreSample = useFeedStatus((status) => status.meta?.synthetic ?? false);

  return (
    <div className="flex min-h-8 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b px-3 py-1 text-xs">
      {data ? (
        <dl className="flex gap-3">
          <Count label="Advances" value={data.breadth.advances} tone="text-up" />
          <Count label="Declines" value={data.breadth.declines} tone="text-down" />
        </dl>
      ) : isError ? (
        <span role="alert" className="flex items-center gap-2 text-muted-foreground">
          Market summary didn't load.
          <Button size="xs" variant="outline" onClick={() => void refetch()}>
            Try again
          </Button>
        </span>
      ) : (
        <span role="status" className="text-muted-foreground">
          Loading market summary
        </span>
      )}
      {(livePricesAreSample || data?.meta.synthetic) && (
        <SampleBadge label="Sample" className="ml-auto" />
      )}
    </div>
  );
}

function Count({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="flex gap-1">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className={`font-semibold ${tone}`}>{formatQuantity(value)}</dd>
    </div>
  );
}
