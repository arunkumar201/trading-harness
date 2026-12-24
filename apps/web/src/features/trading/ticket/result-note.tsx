import { XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { orderName, outcomeText, statusWord } from "@/lib/order-words";

import type { Outcome } from "./use-placement";

/** What became of the last order. Stays until it is closed or the next order is sent. */
export function ResultNote({ outcome, onClose }: { outcome: Outcome; onClose: () => void }) {
  const { title, detail, bad } = describe(outcome);
  return (
    <div
      role={bad ? "alert" : "status"}
      className="flex items-start gap-2 border-b px-3 py-1.5 text-xs"
    >
      <div className="min-w-0 flex-1">
        <p className={bad ? "font-medium text-destructive" : "font-medium"}>{title}</p>
        <p className="text-muted-foreground">{detail}</p>
      </div>
      <Button variant="ghost" size="icon-xs" aria-label="Close this message" onClick={onClose}>
        <XIcon />
      </Button>
    </div>
  );
}

function describe(outcome: Outcome): { title: string; detail: string; bad: boolean } {
  if (outcome.kind === "answered") {
    const { order } = outcome;
    return {
      title: `${statusWord(order)}: ${orderName(order)}`,
      detail: outcomeText(order),
      bad: order.status === "REJECTED" || order.state === "UNKNOWN",
    };
  }
  const name = orderName(outcome.ticket);
  if (outcome.placed === "no") {
    return { title: `Not placed: ${name}`, detail: outcome.message, bad: true };
  }
  return {
    title: `No clear answer: ${name}`,
    detail: `${outcome.message} The order may have gone through. Sending the same order again is safe, it can't be placed twice. Check Orders before you change it.`,
    bad: true,
  };
}
