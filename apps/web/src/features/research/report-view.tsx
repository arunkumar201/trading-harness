import { PanelRightOpenIcon } from "lucide-react";
import { type ReactNode, useId } from "react";

import { errorMessage } from "@/api/client";
import { isActive, isHeadline, useCancelResearch, useResearchReport } from "@/api/research-queries";
import { useRefusal } from "@/api/roles";
import type { ResearchClaim, ResearchReport, ResearchSide, ResearchSource } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { SymbolName } from "@/components/symbol-name";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { formatDate, formatDateTime, withPlainDates } from "@/lib/format";
import { safeUrl } from "@/lib/safe-url";
import { openDrawer } from "@/workspace/drawer-store";

import { ResearchProgress } from "./progress";
import { STATUS_WORDS } from "./status-words";

/** What the backend and the sample write in place of a model's name. */
const NO_MODEL = /^facts only\b/;
const isAboutNoModel = (warning: string) => warning.startsWith("No AI model is connected");

/** One run: how far it is, and its report once it is done. */
export function ReportView({ id }: { id: string }) {
  const { data, error, isRefetchError, refetch } = useResearchReport(id);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading the research" />;
  }
  const { status, report } = data.data;
  return (
    <>
      <p role="status" className="sr-only">
        Research: {STATUS_WORDS[status]}
      </p>
      {isRefetchError && (
        <p role="alert" className="px-3 pt-2 text-xs text-muted-foreground">
          Last refresh failed. This may be old.
        </p>
      )}
      {report ? (
        <Report runId={id} report={report} />
      ) : (
        <div className="flex flex-col items-start gap-1.5 px-3 py-3">
          <p className="font-medium">{STATUS_WORDS[status]}</p>
          {/* The reason of a failed run is only in here. */}
          <p className="max-w-prose break-words text-muted-foreground">
            <bdi>{withPlainDates(data.summary)}</bdi>
          </p>
          <ResearchProgress steps={data.data.progress} />
          {isActive(status) && <StopButton id={id} />}
        </div>
      )}
    </>
  );
}

function StopButton({ id }: { id: string }) {
  const helpId = useId();
  const refusal = useRefusal("trader", "Stopping research");
  const { mutate, isPending, isSuccess, error } = useCancelResearch();
  // A run that is under way takes a moment to stop after the backend has said yes.
  const isStopping = isPending || isSuccess;
  return (
    <>
      <Button
        size="sm"
        variant="outline"
        disabled={isStopping || refusal !== null}
        aria-describedby={refusal ? helpId : undefined}
        onClick={() => mutate(id)}
      >
        {isStopping ? "Stopping…" : "Stop research"}
      </Button>
      {refusal && (
        <p id={helpId} className="text-xs text-muted-foreground">
          {refusal}
        </p>
      )}
      {error && !isPending && (
        <p role="alert" className="text-destructive">
          {errorMessage(error)}
        </p>
      )}
    </>
  );
}

/** Every word of a claim or a source is outside text. React shows it as it is, never as markup. */
function Report({ runId, report }: { runId: string; report: ResearchReport }) {
  const id = useId();
  const sourceId = (index: number) => `${id}-source-${index}`;
  const hasModel = !NO_MODEL.test(report.model);
  // The note says it already, in the same words.
  const noModelWarning = hasModel ? undefined : report.warnings.find(isAboutNoModel);
  const limits = report.warnings.filter((warning) => warning !== noModelWarning);
  const headlines = report.claims.filter(isHeadline);
  const claimsOn = (side: ResearchSide) =>
    report.claims.filter((claim) => claim.side === side && !isHeadline(claim));
  const other = claimsOn("neutral");
  const shared = { sources: report.sources, sourceId };
  return (
    <article className="flex flex-col gap-3 px-3 py-2">
      <header className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="flex flex-wrap items-center gap-2 font-medium">
            <SymbolName symbol={report.symbol} />
            {report.synthetic && <SampleBadge />}
          </h3>
          {report.question && (
            <p className="break-words">
              <bdi>{report.question}</bdi>
            </p>
          )}
          <p className="text-xs text-muted-foreground">
            {formatDateTime(report.created_at)} IST. {!hasModel && "No AI model"}
            {hasModel && (
              <>
                Written by the AI model <bdi>{report.model}</bdi>
              </>
            )}
          </p>
        </div>
        <Button
          size="xs"
          variant="ghost"
          className="text-muted-foreground"
          onClick={() => openDrawer("research", runId)}
        >
          <PanelRightOpenIcon aria-hidden />
          Inspect
        </Button>
      </header>
      {!hasModel && (
        <p role="note" className="border-l-2 border-foreground/40 pl-2">
          <strong className="font-medium">No AI model wrote this.</strong>{" "}
          {noModelWarning ?? "It lists what was found, without analysing it."}
        </p>
      )}
      {limits.length > 0 && (
        <Section title="Limits of this report">
          <TextList label="Limits" items={limits} />
        </Section>
      )}
      {/* Side by side where there is room, and both always there, so neither stands alone. */}
      <div className="grid grid-cols-[repeat(auto-fit,minmax(min(14rem,100%),1fr))] gap-3">
        <Section title="For the stock">
          <Claims label="Claims for the stock" claims={claimsOn("for")} {...shared} />
        </Section>
        <Section title="Against the stock">
          <Claims label="Claims against the stock" claims={claimsOn("against")} {...shared} />
        </Section>
      </div>
      {other.length > 0 && (
        <Section title="Neither for nor against">
          <Claims label="Other claims" claims={other} {...shared} />
        </Section>
      )}
      {headlines.length > 0 && (
        <Section title="Related headlines, not checked">
          <Claims label="Related headlines" claims={headlines} {...shared} />
        </Section>
      )}
      {report.points_to_weigh.length > 0 && (
        <Section title="Points to weigh">
          <TextList label="Points to weigh" items={report.points_to_weigh} />
        </Section>
      )}
      <Section title="Taken out by the reviewer and the checks">
        {report.removed.length ? (
          <TextList label="Taken out" items={report.removed} />
        ) : (
          <p className="text-muted-foreground">Nothing was taken out.</p>
        )}
      </Section>
      <Section title="Sources">
        <ol aria-label="Sources" className="flex flex-col gap-2">
          {report.sources.map((source, i) => (
            <Source key={source.id} source={source} number={i + 1} id={sourceId(i)} />
          ))}
        </ol>
      </Section>
      <p className="text-xs text-muted-foreground">
        Research is information, not advice. Check the sources before you rely on it.
      </p>
    </article>
  );
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h4 className="mb-1 border-b pb-0.5 text-xs font-medium text-muted-foreground">{title}</h4>
      {children}
    </section>
  );
}

function TextList({ label, items }: { label: string; items: readonly string[] }) {
  return (
    <ul aria-label={label} className="flex list-disc flex-col gap-0.5 pl-4">
      {items.map((item, i) => (
        // oxlint-disable-next-line react/no-array-index-key -- texts can repeat and never move
        <li key={i} className="break-words">
          <bdi>{item}</bdi>
        </li>
      ))}
    </ul>
  );
}

/** With none, it says so: an empty column could pass for one that did not load. */
function Claims({
  label,
  claims,
  ...shared
}: Omit<ClaimProps, "claim"> & { label: string; claims: readonly ResearchClaim[] }) {
  if (!claims.length) return <p className="text-muted-foreground">Nothing was found.</p>;
  return (
    <ol aria-label={label} className="flex flex-col gap-2">
      {claims.map((claim, i) => (
        // Two claims can say the same, and the list is never reordered.
        // oxlint-disable-next-line react/no-array-index-key
        <Claim key={i} claim={claim} {...shared} />
      ))}
    </ol>
  );
}

interface ClaimProps {
  claim: ResearchClaim;
  sources: readonly ResearchSource[];
  sourceId: (index: number) => string;
}

function Claim({ claim, sources, sourceId }: ClaimProps) {
  return (
    <li className="border-l-2 pl-2">
      <p className="break-words">
        <bdi>{withPlainDates(claim.text)}</bdi>
      </p>
      <div className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <Badge variant="outline">{claim.opinion ? "Opinion" : "Shown by its sources"}</Badge>
        <span>Confidence: {claim.confidence}</span>
        <span>Researcher: {claim.agent}</span>
        {claim.sources.map((cited) => {
          const index = sources.findIndex((source) => source.id === cited);
          const source = sources[index];
          if (!source) return <span key={cited}>Source missing</span>;
          return (
            <button
              key={cited}
              type="button"
              className="rounded-xs underline underline-offset-2 outline-none hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              // Focus scrolls to it, and the keyboard goes on from there.
              onClick={() => document.getElementById(sourceId(index))?.focus()}
            >
              Source {index + 1}, {dated(source)}
            </button>
          );
        })}
      </div>
      {claim.note && (
        <p className="mt-0.5 text-xs break-words">
          Note: <bdi>{claim.note}</bdi>
        </p>
      )}
    </li>
  );
}

const dated = ({ as_of }: ResearchSource): string => (as_of ? formatDate(as_of) : "no date given");

function Source({ source, number, id }: { source: ResearchSource; number: number; id: string }) {
  const href = safeUrl(source.url);
  return (
    <li
      id={id}
      tabIndex={-1}
      className="rounded-xs outline-none focus:ring-2 focus:ring-ring focus:ring-offset-2 focus:ring-offset-card"
    >
      <p className="break-words">
        {number}.{" "}
        <OutsideLink href={href}>
          <bdi className="font-medium">{source.title}</bdi>
        </OutsideLink>
      </p>
      {source.quote && source.quote !== source.title && (
        <blockquote className="border-l-2 pl-2 break-words text-muted-foreground">
          <bdi>{source.quote}</bdi>
        </blockquote>
      )}
      <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
        <bdi>{source.provider}</bdi>
        {/* A title can claim to be anyone, so say where the link really goes. */}
        {href && <span>{new URL(href).hostname}</span>}
        <span>Dated {dated(source)}</span>
        {source.available_at && <span>First seen {formatDate(source.available_at)}</span>}
        {source.synthetic && <SampleBadge label="Sample" />}
      </p>
    </li>
  );
}
