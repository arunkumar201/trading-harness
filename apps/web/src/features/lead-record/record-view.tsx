import { useLeadRecord } from "@/api/lead-queries";
import { NotAdvice } from "@/components/not-advice";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { formatDate, formatQuantity } from "@/lib/format";

import { RecordTable } from "./record-table";
import { Total } from "./total";

/** How past leads did, all of them, beside the average stock. */
export function LeadRecordView() {
  const { data, error, isRefetchError, refetch } = useLeadRecord();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading the past leads" />
    );
  }
  const { synthetic, needed, count, totals, rows, evenings } = data;
  const { saved, expected, missing } = evenings;
  return (
    <div className="flex flex-col gap-2 py-2">
      {synthetic && <SampleBadge className="mx-3 self-start" />}
      {isRefetchError && (
        <p role="alert" className="px-3 text-xs text-destructive">
          Refresh failed. This is the last answer.
        </p>
      )}
      {expected > 0 && (
        <p className="px-3 text-xs">
          {formatQuantity(saved)} of {formatQuantity(expected)} evenings saved
          {missing.length > 0 && `, missing: ${missing.map((day) => formatDate(day)).join(", ")}`}.
        </p>
      )}
      {count === 0 ? (
        <EmptyState title="No past leads yet">
          Every lead stays here once its list is saved, whether it did well or not.
        </EmptyState>
      ) : (
        <>
          {totals.length ? (
            <div className="@container px-3">
              <div className="grid gap-x-6 gap-y-3 @lg:grid-cols-2">
                {totals.map((total) => (
                  <Total key={total.horizon} total={total} needed={needed} />
                ))}
              </div>
            </div>
          ) : (
            <p className="px-3">No results are worked out yet.</p>
          )}
          <p className="px-3 text-xs text-muted-foreground">
            A result runs from the open after the lead to the end of the time span, less charges.
            The average is of all stocks that the rules looked at, over the same days and less the
            same charges.
            {rows.length < count &&
              ` The newest ${formatQuantity(rows.length)} of ${formatQuantity(count)} leads are listed. The totals count all of them.`}
          </p>
          <RecordTable rows={rows} horizons={totals.map(({ horizon }) => horizon)} />
        </>
      )}
      <NotAdvice className="px-3" />
    </div>
  );
}
