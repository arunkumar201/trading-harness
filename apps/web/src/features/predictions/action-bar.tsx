import { useId } from "react";

import { useServices } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { Button } from "@/components/ui/button";
import { labelOf } from "@/lib/instrument";
import { useIntents } from "@/workspace/preferences";

/** What a person can do next. None of these sends anything: each opens a form for them to finish. */
export function ActionBar({ symbol }: { symbol: string }) {
  const openTicket = useIntents((state) => state.openTicket);
  const openPanel = useIntents((state) => state.openPanel);
  const askInChat = useIntents((state) => state.askInChat);
  const refusal = useRefusal("trader", "Doing any of these");
  const mode = useServices().data?.chat.mode;
  const id = useId();
  const name = labelOf(symbol);
  // Without a model the short form is one of the questions that the fixed rules answer.
  const question =
    mode === "gemini"
      ? `What speaks for and against ${name} now? Use its forecast with the track record, and the technical reading.`
      : `What speaks for and against ${name}?`;
  const off = { disabled: refusal !== null, "aria-describedby": refusal ? `${id}-why` : undefined };
  return (
    <div className="@container flex shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t px-2.5 py-1.5">
      <div role="group" aria-label={`Next steps for ${name}`} className="flex gap-1">
        {(["BUY", "SELL"] as const).map((side) => (
          <Button
            key={side}
            size="xs"
            variant="outline"
            {...off}
            onClick={() => openTicket({ symbol, side })}
          >
            {side === "BUY" ? "Buy" : "Sell"}{" "}
            {/* In a narrow panel all four must fit in one row. */}
            <span className="sr-only @sm:not-sr-only">ticket</span>
            <span className="sr-only">for {name}, to fill in</span>
          </Button>
        ))}
        <Button size="xs" variant="outline" {...off} onClick={() => openPanel("alerts")}>
          Set an alert
        </Button>
        <Button size="xs" variant="outline" {...off} onClick={() => askInChat(question)}>
          Ask about this
        </Button>
      </div>
      {refusal && (
        <p id={`${id}-why`} className="text-2xs text-muted-foreground">
          {refusal}
        </p>
      )}
      <p className="text-2xs text-muted-foreground">
        Estimates, often wrong. Information, not advice.
      </p>
    </div>
  );
}
