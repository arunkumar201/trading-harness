import type { IntegrationState } from "@/api/types";
import { Badge } from "@/components/ui/badge";

const WORDS: Record<IntegrationState, string> = {
  off: "Off",
  needs_setup: "Needs setup",
  starting: "Starting",
  live: "Live",
  degraded: "Partly working",
  error: "Not working",
};

const VARIANTS = {
  off: "outline",
  needs_setup: "outline",
  starting: "secondary",
  live: "default",
  degraded: "secondary",
  error: "destructive",
} as const satisfies Record<IntegrationState, string>;

export const StateBadge = ({ state }: { state: IntegrationState }) => (
  <Badge variant={VARIANTS[state]}>{WORDS[state]}</Badge>
);
