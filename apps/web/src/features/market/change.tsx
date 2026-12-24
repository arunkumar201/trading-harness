import { ArrowDownIcon, ArrowUpIcon } from "lucide-react";

import { formatPercent, toneOfText } from "@/lib/format";
import { cn } from "@/lib/utils";

/** A change in percent. An arrow and the sign say up or down, so colour is never alone. */
export function ChangePct({ value, className }: { value: number | null; className?: string }) {
  const text = formatPercent(value);
  const Arrow = text.startsWith("+") ? ArrowUpIcon : text.startsWith("-") ? ArrowDownIcon : null;
  return (
    <span className={cn("inline-flex items-center gap-0.5", toneOfText(text), className)}>
      {Arrow && <Arrow aria-hidden className="size-3 shrink-0" />}
      {text}
    </span>
  );
}
