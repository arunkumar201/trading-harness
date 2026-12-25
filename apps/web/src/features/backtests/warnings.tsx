import { TriangleAlertIcon } from "lucide-react";
import type { Ref } from "react";

import { withPlainDates } from "@/lib/format";

export interface Warning {
  text: string;
  /** Which of the compared runs it is about. Left out in the report of one run. */
  about?: string;
}

/** Above the numbers, every one in full: a result without its warnings misleads. */
export function Warnings({ items, ref }: { items: readonly Warning[]; ref?: Ref<HTMLDivElement> }) {
  return (
    <div
      ref={ref}
      tabIndex={-1}
      role="note"
      aria-label="Before you read the numbers"
      // The margin keeps it clear of the heading that stays at the top.
      className="flex scroll-mt-16 items-start gap-2 border-b px-3 py-1.5 text-xs outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      {items.length > 0 && (
        <TriangleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0 text-sample" />
      )}
      <div className="min-w-0 flex-1 wrap-anywhere">
        <p>Past results do not promise future ones.</p>
        {items.length > 0 && (
          <ul aria-label="Warnings" className="mt-1 flex list-disc flex-col gap-0.5 pl-4">
            {items.map(({ text, about }) => (
              <li key={text}>
                {about && <strong className="font-medium">{about}: </strong>}
                {withPlainDates(text)}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
