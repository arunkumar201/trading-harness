import { useId } from "react";

import type { ForecastModel } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";

import { useExperimental } from "./url-params";
import { STAGE_WORDS } from "./words";

/** Off unless someone turns it on, because these models have not passed their checks. */
export function ExperimentalSwitch() {
  const [allowed, setAllowed] = useExperimental();
  const id = useId();
  return (
    <div className="flex items-start gap-2">
      <Switch
        id={id}
        size="sm"
        className="mt-px"
        checked={allowed}
        // Off is the default, and an address need not say it.
        onCheckedChange={(next) => void setAllowed(next || null)}
        aria-describedby={`${id}-help`}
      />
      <div>
        <Label htmlFor={id} className="text-xs">
          Show experimental and retired models
        </Label>
        <p id={`${id}-help`} className="text-xs text-muted-foreground">
          They are not approved for use. Do not rely on their forecasts.
        </p>
      </div>
    </div>
  );
}

/** Stands wherever a model that isn't in use says something. */
export function StageBadge({ stage }: { stage: ForecastModel["stage"] }) {
  if (stage === "active") return null;
  return (
    <Badge variant={stage === "retired" ? "destructive" : "outline"} className="px-1.5 text-2xs">
      {STAGE_WORDS[stage]}
    </Badge>
  );
}
