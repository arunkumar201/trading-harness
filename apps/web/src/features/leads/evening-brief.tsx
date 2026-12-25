import { useIdeas } from "@/api/lead-queries";
import type { Idea, IdeaPoint } from "@/api/types";
import { NotAdvice } from "@/components/not-advice";
import { OutsideLink } from "@/components/outside-link";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { formatDate, formatInr } from "@/lib/format";
import { labelOf, toKey } from "@/lib/instrument";
import { safeUrl } from "@/lib/safe-url";
import { usePreferences } from "@/workspace/preferences";

import { Points } from "./lead-card";

/** The top leads of the session, researched and put in order by the worker. */
export function EveningBrief() {
  const { data, error, isRefetchError, refetch } = useIdeas();
  if (!data) {
    return error ? (
      <ErrorState error={error} onRetry={() => void refetch()} />
    ) : (
      <LoadingState label="Loading the brief" />
    );
  }
  const { brief, stocks, waiting_day } = data;
  return (
    <>
      <div className="sticky top-0 z-10 flex min-h-7 flex-wrap items-center gap-x-2 border-b bg-card px-3 py-0.5 text-xs">
        {brief && <span className="font-medium">Brief of {formatDate(brief.day)}</span>}
        {data.synthetic && <SampleBadge />}
        {isRefetchError && (
          <span role="alert" className="text-destructive">
            Refresh failed. This is the last answer.
          </span>
        )}
      </div>
      {waiting_day && (
        <p className="border-b px-3 py-1 text-xs">
          The leads of {formatDate(waiting_day)} have no brief yet. The worker makes it in the
          evening, until the next session opens.
        </p>
      )}
      {brief && brief.ideas.length > 0 ? (
        <>
          <p className="px-3 pt-2 text-xs text-muted-foreground">
            {brief.analysed
              ? "An AI model weighed the evidence, and fixed rules made the order: how many more proven points speak for a stock than against it."
              : "No AI model weighed these facts. They are in the order of the leads unless the facts lean one way."}
          </p>
          <ol className="grid gap-2 p-2" aria-label="Researched leads">
            {brief.ideas.map((idea) => (
              <li key={idea.instrument_id}>
                <IdeaCard idea={idea} day={brief.day} />
              </li>
            ))}
          </ol>
        </>
      ) : brief ? (
        <EmptyState title="Nothing to research that day">
          The rules found no lead, so there is no stock in this brief.
        </EmptyState>
      ) : stocks === 0 ? (
        <EmptyState title="The evening brief is turned off">
          Whoever runs this server can turn it on.
        </EmptyState>
      ) : (
        <EmptyState title="No brief is saved yet">
          Each evening the top leads are researched, once their list is saved.
        </EmptyState>
      )}
      <div className="px-3 pb-3">
        <NotAdvice />
      </div>
    </>
  );
}

function IdeaCard({ idea, day }: { idea: Idea; day: string }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  const symbol = toKey(idea.instrument_id);
  const label = labelOf(symbol);
  return (
    <article aria-label={label} className="flex min-w-0 flex-col gap-2 rounded-md border p-2.5">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="flex flex-wrap items-center gap-x-2 font-semibold">
            <span>{idea.rank}.</span>
            <SymbolName symbol={symbol} />
            {idea.synthetic && <SampleBadge />}
          </h3>
          <p className="text-xs break-words text-muted-foreground">
            {idea.name}, number {idea.lead_rank} of the leads
          </p>
        </div>
        <Button size="xs" variant="outline" onClick={() => setSymbol(symbol)}>
          Open chart <span className="sr-only">of {label}</span>
        </Button>
      </div>
      <p className="text-xs">
        {formatInr(idea.close)} at the close of {formatDate(day)}. A price under{" "}
        {formatInr(idea.invalid_below)} would prove it wrong.
      </p>
      <Points title="Why it is a lead" items={idea.reasons} />
      <Points title="What speaks against the lead" items={idea.against} />
      {idea.why_not === null ? (
        <>
          <Points title="Research: for it" items={idea.speaks_for.map(shown)} />
          <Points title="Research: against it" items={idea.speaks_against.map(shown)} />
          <Points title="Other facts" items={idea.facts.map(shown)} />
          <Points title="Not known" items={idea.unknown} />
          <Points title="About this research" items={idea.notes} />
        </>
      ) : (
        <p className="text-xs">
          <span className="font-semibold">Not researched.</span> {idea.why_not}
        </p>
      )}
    </article>
  );
}

/** A model that had read the web may have written the words, so they are only ever plain text. */
const shown = ({ text, opinion, synthetic, sources }: IdeaPoint) => (
  <>
    <bdi>{text}</bdi>
    <span className="block text-xs text-muted-foreground">
      {opinion && "Not proven. "}
      {synthetic && "Sample data. "}
      {sources.map(({ title, url }, i) => (
        // Two sources can have the same title, and a saved brief never changes its order.
        // oxlint-disable-next-line react/no-array-index-key
        <span key={i}>
          {i > 0 && ", "}
          <OutsideLink href={safeUrl(url)}>
            <bdi>{title}</bdi>
          </OutsideLink>
        </span>
      ))}
    </span>
  </>
);
