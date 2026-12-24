import { CheckIcon, CircleIcon, LoaderCircleIcon, MinusIcon, XIcon } from "lucide-react";

import type { ResearchStep } from "@/api/types";
import { cn } from "@/lib/utils";

const ICONS = {
  waiting: CircleIcon,
  working: LoaderCircleIcon,
  done: CheckIcon,
  failed: XIcon,
  stopped: MinusIcon,
  skipped: MinusIcon,
} as const;
const WORDS: Record<ResearchStep["state"], string> = {
  waiting: "Waiting",
  working: "At work",
  done: "Done",
  failed: "Failed",
  stopped: "Not finished",
  skipped: "Left out",
};

/** A line for each researcher and the reviewer: how far it is. */
export function ResearchProgress({ steps }: { steps: readonly ResearchStep[] }) {
  if (!steps.length) return null;
  return (
    <ul aria-label="Researchers" className="grid w-full max-w-xs gap-1 text-xs">
      {steps.map(({ name, state }) => {
        const Icon = ICONS[state];
        return (
          <li key={name} className="flex items-center gap-2">
            <Icon
              aria-hidden
              className={cn(
                "size-3.5 shrink-0 text-muted-foreground",
                state === "working" && "text-primary motion-safe:animate-spin",
                state === "failed" && "text-destructive",
              )}
            />
            <span className="capitalize">{name}</span>
            <span className="ml-auto text-muted-foreground">{WORDS[state]}</span>
          </li>
        );
      })}
    </ul>
  );
}
