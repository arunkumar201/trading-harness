import type { useResearchReport, useResearchRuns } from "@/api/research-queries";
import { isActive, useStartResearch } from "@/api/research-queries";
import { errorMessage } from "@/api/client";
import { useServices } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import type { ResearchClaim, ResearchReport, ResearchRun } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { formatDateTime, formatSession, withPlainDates } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { safeUrl } from "@/lib/safe-url";
import { useIntents } from "@/workspace/preferences";

import { QueryNote, Section } from "./parts";

/** More are in the report itself. */
const MOST = 3;

const SIDES = [
  ["for", "For"],
  ["against", "Against"],
] as const;

interface Props {
  symbol: string;
  runs: ReturnType<typeof useResearchRuns>;
  /** The newest run on this stock, whether it is done or not. */
  newest: ResearchRun | undefined;
  /** The newest finished one. */
  report: ReturnType<typeof useResearchReport>;
  sample: boolean;
}

/** What the research agents found for and against the stock. All of its text comes from outside. */
export function ResearchSection({ symbol, runs, newest, report, sample }: Props) {
  const openResearch = useIntents((state) => state.openResearch);
  const run = report.data?.data;
  return (
    <Section
      title="For and against"
      sample={sample}
      aside={
        run?.report && (
          <Button
            size="xs"
            variant="ghost"
            className="-mr-2"
            onClick={() => openResearch(run.run_id)}
          >
            Open the report
          </Button>
        )
      }
    >
      <p className="text-xs text-muted-foreground">
        Evidence from research, beside the forecast. The model did not use it.
      </p>
      <QueryNote query={runs} what="research" />
      {runs.data && (
        <>
          {newest && isActive(newest.status) && (
            <p role="status">
              Research on {labelOf(symbol)} is {newest.status === "queued" ? "waiting" : "running"}.
              {run && " Until it is done, this is the report before it."}
            </p>
          )}
          {newest?.status === "failed" && (
            <p>
              The newest research failed.{" "}
              <Button size="xs" variant="outline" onClick={() => openResearch(newest.run_id)}>
                See why
              </Button>
            </p>
          )}
          {run?.report && <Claims report={run.report} />}
          {report.isEnabled && !run?.report && <QueryNote query={report} what="the report" />}
          {!newest && <p>Nobody has researched {labelOf(symbol)} yet.</p>}
          {!(newest && isActive(newest.status)) && (
            <Start symbol={symbol} again={newest !== undefined} />
          )}
        </>
      )}
    </Section>
  );
}

function Start({ symbol, again }: { symbol: string; again: boolean }) {
  const { mutate, isPending, error } = useStartResearch();
  const refusal = useRefusal("trader", "Starting research");
  const costs = useServices().data?.chat.mode === "gemini";
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
      <Button
        size="xs"
        variant="outline"
        disabled={isPending || refusal !== null}
        onClick={() => mutate({ symbol, question: "", depth: "standard" })}
      >
        {isPending ? "Starting…" : again ? "Research again" : "Start research"}
      </Button>
      <p className="text-xs text-muted-foreground">
        {refusal ?? (costs ? "Each run uses the AI model, which costs money." : null)}
      </p>
      {error && !isPending && (
        <p role="alert" className="w-full text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </div>
  );
}

function Claims({ report }: { report: ResearchReport }) {
  const others = report.claims.filter(({ side }) => side === "neutral").length;
  return (
    <>
      <p className="text-xs text-muted-foreground">
        Research of {formatDateTime(report.created_at, { zoneName: true })}. Model:{" "}
        <bdi className="break-words">{report.model}</bdi>.
      </p>
      <div className="grid gap-x-4 gap-y-2 @md:grid-cols-2">
        {SIDES.map(([side, title]) => {
          const claims = report.claims.filter((claim) => claim.side === side);
          return (
            <div key={side} className="min-w-0">
              <h4 className="mb-0.5 text-xs font-semibold">{title}</h4>
              {claims.length ? (
                <ul aria-label={`Claims ${side}`} className="flex flex-col gap-1.5">
                  {claims.slice(0, MOST).map((claim, i) => (
                    // Two claims can say the same, and the list is never reordered.
                    // oxlint-disable-next-line react/no-array-index-key
                    <Claim key={i} claim={claim} report={report} />
                  ))}
                </ul>
              ) : (
                <p className="text-muted-foreground">Nothing found.</p>
              )}
              {claims.length > MOST && (
                <p className="text-xs text-muted-foreground">
                  {claims.length - MOST} more in the report.
                </p>
              )}
            </div>
          );
        })}
      </div>
      {others > 0 && (
        <p className="text-xs text-muted-foreground">
          {others} other {others === 1 ? "claim takes" : "claims take"} no side. See the report.
        </p>
      )}
    </>
  );
}

/** Opens to its sources: who said it, when, and whether that is sample data. */
function Claim({ claim, report }: { claim: ResearchClaim; report: ResearchReport }) {
  const sources = report.sources.filter(({ id }) => claim.sources.includes(id));
  const isOpinion = claim.opinion || !sources.length;
  return (
    <li className="border-l-2 pl-2">
      <p className="break-words">
        <bdi>{withPlainDates(claim.text)}</bdi>
      </p>
      <div className="flex flex-wrap items-center gap-x-1.5 text-xs text-muted-foreground">
        {isOpinion && <span className="font-semibold text-foreground">Opinion.</span>}
        <span>Confidence: {claim.confidence}</span>
        {!sources.length && <span>No source</span>}
      </div>
      {sources.length > 0 && (
        <Collapsible className="text-xs">
          <CollapsibleTrigger className="w-fit cursor-pointer rounded-xs text-muted-foreground outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring">
            {sources.length === 1 ? "1 source" : `${sources.length} sources`}
          </CollapsibleTrigger>
          <CollapsibleContent>
            <ul className="flex flex-col gap-1 pt-0.5">
              {sources.map((source) => {
                const href = safeUrl(source.url);
                return (
                  <li key={source.id} className="break-words">
                    <OutsideLink href={href}>
                      <bdi>{source.title}</bdi>
                    </OutsideLink>
                    <span className="flex flex-wrap items-center gap-x-2 text-muted-foreground">
                      <bdi>{source.provider}</bdi>
                      {/* A title can claim to be anyone, so say where the link really goes. */}
                      {href && <span>{new URL(href).hostname}</span>}
                      <span>{source.as_of ? formatSession(source.as_of) : "No date given"}</span>
                      {source.synthetic && <SampleBadge label="Sample" />}
                    </span>
                  </li>
                );
              })}
            </ul>
          </CollapsibleContent>
        </Collapsible>
      )}
    </li>
  );
}
