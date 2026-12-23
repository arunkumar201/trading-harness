import { useId } from "react";

import type { WorldEvent } from "@/api/types";
import { SymbolName } from "@/components/symbol-name";
import { formatQuantity, toneClass } from "@/lib/format";
import { labelOf } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { DIRECTION_LABELS, safeUrl, STRENGTH_LABELS } from "./event-text";

const SIGN = { up: 1, down: -1, unclear: 0 } as const;

/** The stocks an event bears on, each with its reason. Nothing when there are none. */
export function EventImpacts({ event, labelledBy }: { event: WorldEvent; labelledBy: string }) {
  const label = useId();
  const setSymbol = usePreferences((state) => state.setSymbol);
  if (!event.impacts.length) return null;
  const more = event.linked_stocks - new Set(event.impacts.map(({ symbol }) => symbol)).size;
  return (
    <>
      <span id={label} hidden>
        Linked stocks:
      </span>
      <ul aria-labelledby={`${label} ${labelledBy}`} className="mt-1 space-y-0.5 text-xs">
        {event.impacts.map(({ symbol, direction, strength, reason, source_url }) => {
          const source = safeUrl(source_url);
          return (
            <li key={`${symbol} ${reason}`} className="break-words">
              <button
                type="button"
                aria-label={`Show the ${labelOf(symbol)} chart`}
                onClick={() => setSymbol(symbol)}
                className="rounded-xs align-baseline font-medium underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
              >
                <SymbolName symbol={symbol} />
              </button>{" "}
              <span className={toneClass(SIGN[direction])}>{DIRECTION_LABELS[direction]}</span>
              <span className="text-muted-foreground">, {STRENGTH_LABELS[strength]}. </span>
              <bdi>{reason}</bdi>
              {source && (
                <>
                  {" "}
                  <a
                    href={source}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="rounded-xs text-muted-foreground underline underline-offset-2 outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    Source<span className="sr-only"> of this link (opens in a new tab)</span>
                  </a>
                </>
              )}
            </li>
          );
        })}
        {more > 0 && (
          <li className="text-muted-foreground">
            and {formatQuantity(more)} more {more === 1 ? "stock" : "stocks"}
          </li>
        )}
      </ul>
    </>
  );
}
