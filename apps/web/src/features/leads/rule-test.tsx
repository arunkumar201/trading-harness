import type { ReactNode } from "react";

import { errorMessage } from "@/api/client";
import { useRuleTest } from "@/api/lead-queries";
import type { LeadRule, LeadRuleReport, LeadRuleResult } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Button } from "@/components/ui/button";
import { sessionsText } from "@/lib/forecast-words";
import { formatDate, formatPercent, formatQuantity, toneClass } from "@/lib/format";

const RULES = {
  breakout: "Breakout rule",
  announcement: "Announcement rule",
} as const satisfies Record<LeadRule, string>;

/** A list may name a rule that this version of the app does not know yet. */
export const isRule = (rule: string): rule is LeadRule => Object.hasOwn(RULES, rule);

/** Asks for the test as soon as it is on the screen, and shows its report. */
export function RuleTest({ rule, day }: { rule: LeadRule; day: string }) {
  const { data, error, refetch, isFetching } = useRuleTest(rule, day);
  const failure =
    data?.state === "failed"
      ? (data.error ?? "The test did not finish.")
      : !data && error && errorMessage(error);
  return (
    <section aria-label={RULES[rule]} className="flex w-full flex-col gap-2 border-t pt-2">
      <div className="flex flex-wrap items-center gap-x-2">
        <h4 className="text-xs font-semibold">{RULES[rule]} on past prices</h4>
        {data?.report?.synthetic && <SampleBadge />}
      </div>
      {data?.report ? (
        <Report report={data.report} />
      ) : failure ? (
        <div role="alert" className="flex flex-col items-start gap-1.5 text-xs">
          <p className="wrap-anywhere">{failure}</p>
          <Button size="xs" variant="outline" disabled={isFetching} onClick={() => void refetch()}>
            Try again
          </Button>
        </div>
      ) : (
        <p role="status" className="text-xs text-muted-foreground">
          {data?.state === "running"
            ? "Testing every past session. It can take a few minutes."
            : "Waiting for its turn. You can leave this page."}
        </p>
      )}
    </section>
  );
}

function Report({ report }: { report: LeadRuleReport }) {
  const { first, last, days, quiet_days, stocks, needed, results, charges, cautions } = report;
  return (
    <>
      {report.synthetic && (
        <p className="text-xs font-medium">
          These prices are made up, so this proves nothing about the rule.
        </p>
      )}
      <p className="text-xs">
        {formatDate(first)} to {formatDate(last)}: {sessionsText(days)},{" "}
        {formatQuantity(quiet_days)} of them without a lead, over {formatQuantity(stocks)} stocks
      </p>
      {results.map((result) => (
        <Result key={result.horizon} result={result} needed={needed} />
      ))}
      <p className="text-xs">
        <span className="font-semibold">Charges taken off:</span> {charges}
      </p>
      <ul aria-label="Read this with care" className="list-disc pl-4 text-xs text-muted-foreground">
        {cautions.map((caution) => (
          <li key={caution}>{caution}</li>
        ))}
      </ul>
    </>
  );
}

function Result({ result, needed }: { result: LeadRuleResult; needed: number }) {
  const { horizon, leads, lead_days, open, without_result, difference_pct, error_pct } = result;
  const title = `After ${sessionsText(horizon)}`;
  return (
    <section aria-label={title}>
      <h5 className="text-xs font-semibold">{title}</h5>
      <p className="text-xs text-muted-foreground">
        {formatQuantity(leads)} finished {leads === 1 ? "lead" : "leads"} on{" "}
        {formatQuantity(lead_days)} {lead_days === 1 ? "day" : "days"}
        {open > 0 && `, ${formatQuantity(open)} not over`}
        {without_result > 0 && `, ${formatQuantity(without_result)} without a result`}
      </p>
      {leads < needed && (
        <p className="text-xs">
          Too few results to judge: {formatQuantity(leads)} of the {formatQuantity(needed)} it
          takes.
        </p>
      )}
      {leads > 0 && (
        <dl className="mt-1 grid grid-cols-2 gap-x-3 gap-y-1">
          <Figure label="Average difference">
            <span className={toneClass(difference_pct)}>{formatPercent(difference_pct)}</span>
            {error_pct !== null && (
              <span className="text-xs font-normal text-muted-foreground">
                {" "}
                ± {formatPercent(error_pct, { signed: false })}
              </span>
            )}
          </Figure>
          <Figure label="Beat the average">
            {formatPercent(result.beat_average_pct, { signed: false })}
          </Figure>
          <Figure label="Leads, mean">{formatPercent(result.mean_return_pct)}</Figure>
          <Figure label="Average stock">{formatPercent(result.mean_average_pct)}</Figure>
        </dl>
      )}
    </section>
  );
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-2xs text-muted-foreground">{label}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}
