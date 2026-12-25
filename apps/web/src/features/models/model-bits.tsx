import type { TrainedModel } from "@/api/types";
import { Badge } from "@/components/ui/badge";

import { STAGES } from "./words";

export const StageBadge = ({ model }: { model: TrainedModel }) => (
  <Badge variant={model.stage === "active" ? "default" : "outline"}>
    {STAGES[model.stage]}
    {model.moving_to && `, changing to ${STAGES[model.moving_to].toLowerCase()}`}
  </Badge>
);

export function CheckCount({ model: { checks, failed_checks } }: { model: TrainedModel }) {
  const failed = failed_checks.length;
  if (!failed) return <>All passed</>;
  return <>{checks ? `${checks - failed} of ${checks} passed` : `${failed} failed`}</>;
}
