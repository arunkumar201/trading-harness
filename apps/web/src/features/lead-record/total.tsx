import type { ReactNode } from "react";

import type { LeadTotal } from "@/api/types";
import { sessionsText } from "@/lib/forecast-words";
import { formatPercent, formatQuantity, toneClass } from "@/lib/format";

/** All leads over one time span. The count stands first, because the means are worth no more than it. */
export function Total({ total, needed }: { total: LeadTotal; needed: number }) {
  const { horizon, finished, open, without_result, beat_average, enough } = total;
  const title = `After ${sessionsText(horizon)}`;
  return (
    <section aria-label={title}>
      <h3 className="font-semibold">{title}</h3>
      <p className="text-xs text-muted-foreground">
        {formatQuantity(finished)} finished
        {open > 0 && `, ${formatQuantity(open)} not over`}
        {without_result > 0 && `, ${formatQuantity(without_result)} without a result`}
      </p>
      {!enough && (
        <p className="text-xs">
          Too few results to judge: {formatQuantity(finished)} of the {formatQuantity(needed)} it
          takes.
        </p>
      )}
      {finished > 0 && (
        <dl className="mt-1 grid grid-cols-3 gap-x-3">
          <Figure label="Leads, mean">
            <span className={toneClass(total.mean_return_pct)}>
              {formatPercent(total.mean_return_pct)}
            </span>
          </Figure>
          <Figure label="Average stock">
            <span className={toneClass(total.mean_average_pct)}>
              {formatPercent(total.mean_average_pct)}
            </span>
          </Figure>
          <Figure label="Beat the average">
            {formatQuantity(beat_average)} of {formatQuantity(finished)}
          </Figure>
        </dl>
      )}
    </section>
  );
}

function Figure({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col justify-between">
      <dt className="text-2xs text-muted-foreground">{label}</dt>
      <dd className="font-medium">{children}</dd>
    </div>
  );
}
