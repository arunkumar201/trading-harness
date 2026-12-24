import { type ReactNode, useId } from "react";

import type { Lead } from "@/api/types";
import { OutsideLink } from "@/components/outside-link";
import { SymbolName } from "@/components/symbol-name";
import { Button } from "@/components/ui/button";
import { formatDate, formatInr } from "@/lib/format";
import { labelOf, toKey } from "@/lib/instrument";
import { safeUrl } from "@/lib/safe-url";
import { usePreferences } from "@/workspace/preferences";

/** Why one stock is on the list, and just as plainly what speaks against it. */
export function LeadCard({ lead, day }: { lead: Lead; day: string }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  const symbol = toKey(lead.instrument_id);
  const label = labelOf(symbol);
  return (
    <article aria-label={label} className="flex min-w-0 flex-col gap-2 rounded-md border p-2.5">
      <div className="flex items-start gap-2">
        <div className="min-w-0 flex-1">
          <h3 className="font-semibold">
            <SymbolName symbol={symbol} />
          </h3>
          <p className="text-xs break-words text-muted-foreground">{lead.name}</p>
        </div>
        <Button size="xs" variant="outline" onClick={() => setSymbol(symbol)}>
          Open chart <span className="sr-only">of {label}</span>
        </Button>
      </div>
      <p className="text-xs">
        {formatInr(lead.close)} at the close of {formatDate(day)}
      </p>
      <Points title="Reasons" items={lead.reasons} />
      <Points title="What speaks against it" items={lead.against} />
      <div>
        <h4 className="text-xs font-semibold">What would prove it wrong</h4>
        <p>A price under {formatInr(lead.invalid_below)}</p>
      </div>
      <Points
        title="Sources"
        items={lead.sources.map(({ title, url }) => (
          // Strangers wrote the titles, so they are only ever plain text.
          <OutsideLink key={title} href={safeUrl(url)}>
            <bdi>{title}</bdi>
          </OutsideLink>
        ))}
      />
    </article>
  );
}

function Points({ title, items }: { title: string; items: readonly ReactNode[] }) {
  const id = useId();
  if (!items.length) return null;
  return (
    <div>
      <h4 id={id} className="text-xs font-semibold">
        {title}
      </h4>
      <ul aria-labelledby={id} className="list-disc pl-4 marker:text-muted-foreground">
        {items.map((item, i) => (
          // A saved list never changes its order, and two sources can have the same title.
          // oxlint-disable-next-line react/no-array-index-key
          <li key={i} className="wrap-anywhere">
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}
