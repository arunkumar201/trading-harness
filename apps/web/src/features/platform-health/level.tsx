import { CircleAlertIcon, CircleCheckIcon, CircleMinusIcon, CircleXIcon } from "lucide-react";

import type { HealthLevel } from "@/api/types";

const LEVELS = {
  ok: { Icon: CircleCheckIcon, word: "Working", tone: "text-muted-foreground" },
  warning: { Icon: CircleAlertIcon, word: "Needs a look", tone: "text-foreground" },
  down: { Icon: CircleXIcon, word: "Down", tone: "text-destructive" },
  not_configured: { Icon: CircleMinusIcon, word: "Not set up", tone: "text-muted-foreground" },
} as const;

/** A word and a sign, so that it never depends on the colour. */
export function Level({ level }: { level: HealthLevel }) {
  const { Icon, word, tone } = LEVELS[level];
  return (
    <span className="inline-flex items-center gap-1 font-medium">
      <Icon aria-hidden className={`size-3.5 ${tone}`} />
      {word}
    </span>
  );
}
