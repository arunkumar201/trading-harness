import { TriangleAlertIcon } from "lucide-react";

import type { ForecastModel } from "@/api/types";
import { SampleBadge } from "@/components/sample-badge";
import { Badge } from "@/components/ui/badge";

const STAGE: Record<ForecastModel["stage"], string | null> = {
  active: null,
  shadow: "On trial: this model has not been approved for use. Do not rely on its forecasts.",
  candidate: "Not in use: this model has not been approved for use. Do not rely on its forecasts.",
  retired: "Retired model: it is not used any more. Do not rely on its forecasts.",
};

export const RetiredBadge = () => <Badge variant="destructive">Retired model</Badge>;

/** What a reader must know before the numbers. Stays in view above them while they scroll. */
export function Warnings({
  models,
  isSample,
}: {
  models: readonly ForecastModel[];
  isSample: boolean;
}) {
  const lines = new Set<string>();
  if (isSample) lines.add("Made from invented prices. It says nothing about real stocks.");
  for (const { stage, track_record } of models) {
    const said = STAGE[stage];
    if (said) lines.add(said);
    if (!track_record.enough) {
      lines.add(
        `The track record is too short to judge this model: ${track_record.finished} finished forecasts, and it takes ${track_record.needed}.`,
      );
    }
  }
  if (!lines.size) return null;
  return (
    <div
      role="note"
      aria-label="Warning"
      className="sticky top-0 z-10 flex items-start gap-2 border-b bg-card px-2.5 py-1.5 text-xs"
    >
      <TriangleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0 text-sample" />
      <div className="min-w-0 flex-1 wrap-anywhere">
        {[...lines].map((line) => (
          <p key={line}>{line}</p>
        ))}
        <p className="mt-1 flex flex-wrap gap-1 empty:hidden">
          {isSample && <SampleBadge />}
          {models.some(({ stage }) => stage === "retired") && <RetiredBadge />}
          {models.some(({ stage }) => stage === "shadow" || stage === "candidate") && (
            <Badge variant="outline">Experimental model</Badge>
          )}
        </p>
      </div>
    </div>
  );
}
