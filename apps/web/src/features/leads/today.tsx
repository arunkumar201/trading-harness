import { useLeads } from "@/api/lead-queries";
import { NotAdvice } from "@/components/not-advice";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { formatDate } from "@/lib/format";

import { EmailChoice } from "./email-choice";
import { LeadCard } from "./lead-card";

/** The newest saved list: one card for each stock worth a look. */
export function TodaysLeads() {
  const { data, error, isRefetchError, refetch } = useLeads();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading the leads" />
    );
  }
  const { day, unlisted_day, leads, issues, synthetic } = data;
  return (
    <>
      {/* Stays in view while the cards scroll, so that nobody takes old prices for today's. */}
      <div className="sticky top-0 z-10 flex min-h-7 flex-wrap items-center gap-x-2 border-b bg-card px-3 py-0.5 text-xs">
        {day && <span className="font-medium">Prices of {formatDate(day)}</span>}
        {synthetic && <SampleBadge />}
        {isRefetchError && (
          <span role="alert" className="text-destructive">
            Refresh failed. This is the last answer.
          </span>
        )}
      </div>
      {unlisted_day && (
        <p className="border-b px-3 py-1 text-xs">
          This is an older list. None is saved for {formatDate(unlisted_day)} yet.
        </p>
      )}
      {leads.length > 0 && day ? (
        <div className="@container">
          <div className="grid gap-2 p-2 @2xl:grid-cols-2">
            {leads.map((lead) => (
              <LeadCard key={lead.instrument_id} lead={lead} day={day} />
            ))}
          </div>
        </div>
      ) : day ? (
        <EmptyState title="No leads that day">
          The rules found no stock worth a closer look. That is a normal answer.
        </EmptyState>
      ) : (
        <EmptyState title="No list is saved yet">
          One is saved after each session, once its closing prices are in.
        </EmptyState>
      )}
      <div className="flex flex-col gap-1 px-3 pb-3">
        {issues.length > 0 && (
          <ul aria-label="Notes on this list" className="text-xs text-muted-foreground">
            {issues.map((issue) => (
              <li key={issue} className="break-words">
                {issue}
              </li>
            ))}
          </ul>
        )}
        <EmailChoice />
        <NotAdvice />
      </div>
    </>
  );
}
