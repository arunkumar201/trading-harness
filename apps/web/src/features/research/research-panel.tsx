import { useEffect, useRef, useState } from "react";

import { ApiError } from "@/api/client";
import { useResearchRefusal, useResearchRuns } from "@/api/research-queries";
import { EmptyState } from "@/components/panel-states";
import { RunRefused } from "@/components/run-refused";
import { Button } from "@/components/ui/button";
import { useIntents } from "@/workspace/preferences";

import { ReportView } from "./report-view";
import { RunList } from "./run-list";
import { StartForm } from "./start-form";

/** Not `openResearch`: a run that starts must not pull the person back from another tab. */
const select = (researchId: string) => useIntents.setState({ researchId });

/** Starts research on the selected stock, lists the runs and shows the report of one. */
export function ResearchPanel() {
  const wanted = useIntents((state) => state.researchId);
  const runs = useResearchRuns();
  const newest = runs.data?.data.runs[0]?.run_id ?? null;
  const [first, setFirst] = useState(newest);
  // Kept, because the list refreshes: a run that someone else starts must not replace what is being read.
  if (first === null && newest !== null) setFirst(newest);
  const refusal = useResearchRefusal(wanted);
  const selectedId = refusal ? first : (wanted ?? first);
  const page = useRef<HTMLDivElement>(null);
  const report = useRef<HTMLElement>(null);

  // On a narrow panel the report is below the runs, so go to it. A wide panel has nothing to scroll.
  useEffect(() => {
    if (!wanted || !page.current || !report.current) return;
    page.current.scrollTop = report.current.offsetTop;
    report.current.scrollTop = 0;
  }, [wanted]);

  if (runs.error instanceof ApiError && runs.error.status === 404) {
    return (
      <EmptyState
        title="The backend doesn't have research yet."
        action={
          <Button size="sm" variant="outline" onClick={() => void runs.refetch()}>
            Check again
          </Button>
        }
      />
    );
  }

  return (
    <div className="@container h-full min-h-0">
      <div
        ref={page}
        className="relative h-full overflow-y-auto @3xl:grid @3xl:grid-cols-[17rem_minmax(0,1fr)] @3xl:divide-x @3xl:overflow-hidden"
      >
        <div className="border-b @3xl:overflow-y-auto @3xl:border-b-0">
          <StartForm onStarted={select} />
          <section
            aria-label="Runs"
            className="max-h-48 overflow-y-auto @3xl:max-h-none @3xl:overflow-visible"
          >
            <RunList query={runs} selectedId={selectedId} onSelect={select} />
          </section>
        </div>
        <section
          ref={report}
          aria-label="Report"
          // Scrolls, so the keyboard must be able to reach it.
          // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
          tabIndex={0}
          className="min-w-0 outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset @3xl:overflow-y-auto"
        >
          {refusal && <RunRefused error={refusal} hasNewest={first !== null} />}
          {selectedId ? (
            <ReportView key={selectedId} id={selectedId} />
          ) : (
            <EmptyState title="No research to show">
              Start research on a stock. Several researchers look at prices, the market and news,
              and a reviewer checks what they claim.
            </EmptyState>
          )}
        </section>
      </div>
    </div>
  );
}
