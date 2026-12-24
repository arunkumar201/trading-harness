import { parseAsStringLiteral, useQueryState } from "nuqs";

import { errorMessage } from "@/api/client";
import { useCompanyAccounts } from "@/api/queries";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { labelOf, tickerOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { AccountsSource, AccountsTable, unitText } from "./accounts-table";
import { ResultsChart } from "./results-chart";

const VIEWS = ["quarters", "years"] as const;
const TITLES = { quarters: "Quarters", years: "Years" } as const;
/** A tab inside the panel, so Back returns to the one before it. */
const VIEW_PARAM = parseAsStringLiteral(VIEWS)
  .withDefault("quarters")
  .withOptions({ history: "push" });

/** What the company behind the chosen stock sold, earned, owes and holds. */
export function CompanyPanel() {
  const symbol = usePreferences((state) => state.symbol);
  const [view, setView] = useQueryState("company", VIEW_PARAM);
  // The accounts are the company's, whichever exchange the share is looked at on.
  const { data, error, refetch } = useCompanyAccounts(tickerOf(symbol));
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex shrink-0 flex-wrap items-center gap-x-2 border-b px-1.5 py-0.5">
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="Periods"
          value={view}
          // Pressing the open one again gives an empty value. One is always open here.
          onValueChange={(value) => {
            const next = VIEWS.find((id) => id === value);
            if (next) void setView(next);
          }}
        >
          {VIEWS.map((id) => (
            <ToggleGroupItem
              key={id}
              value={id}
              className="h-7 px-1.5 text-xs text-muted-foreground"
            >
              {TITLES[id]}
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
        <h3 className="min-w-0 flex-1 truncate font-medium">{labelOf(symbol)}</h3>
        {data?.meta.synthetic && <SampleBadge />}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {error && data && (
          <div role="alert" className="flex items-center gap-2 px-3 py-1 text-xs text-destructive">
            Last refresh failed. {errorMessage(error)}
            <Button size="xs" variant="outline" onClick={() => void refetch()}>
              Try again
            </Button>
          </div>
        )}
        {data ? (
          <Accounts key={`${symbol} ${view}`} data={data} view={view} />
        ) : error ? (
          <ErrorState error={error} onRetry={() => void refetch()} />
        ) : (
          <LoadingState label="Loading the accounts" />
        )}
      </div>
    </div>
  );
}

function Accounts({
  data,
  view,
}: {
  data: NonNullable<ReturnType<typeof useCompanyAccounts>["data"]>;
  view: (typeof VIEWS)[number];
}) {
  const rows = data[view];
  if (!rows.length) {
    return (
      <EmptyState title={`No accounts of ${data.symbol} by ${view.slice(0, -1)}`}>
        {data.meta.synthetic
          ? "Only the companies of the sample market have accounts, and those are made up."
          : "The source of the accounts has none for this company."}
      </EmptyState>
    );
  }
  return (
    <>
      <ResultsChart rows={rows} unit={unitText(data)} />
      <AccountsTable data={data} rows={rows} what={view === "quarters" ? "Quarter" : "Year"} />
      <AccountsSource data={data} />
    </>
  );
}
