import { useQueryState } from "nuqs";

import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { IntegrationGate } from "@/features/integrations";

import { ExperimentsSection } from "./experiments-section";
import { ModelsSection } from "./models-section";
import { MODEL_VIEW_PARAM, MODEL_VIEWS } from "./url-params";

const TITLES = { models: "Forecast models", experiments: "Experiments" } as const;

/** Admin > Models: what makes the forecasts, how it was tested, and every training run. */
export function ModelsPanel() {
  const [view, setView] = useQueryState("models_view", MODEL_VIEW_PARAM);
  return (
    <div className="flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="Models"
        value={view}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => {
          const next = MODEL_VIEWS.find((id) => id === value);
          if (next) void setView(next);
        }}
        className="w-full shrink-0 justify-start border-b px-1.5 py-0.5"
      >
        {MODEL_VIEWS.map((id) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {TITLES[id]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="min-h-0 flex-1">
        {view === "models" ? (
          <IntegrationGate
            id="lightgbm"
            about="It trains the models behind the forecasts and tests them."
          >
            <ModelsSection />
          </IntegrationGate>
        ) : (
          <IntegrationGate
            id="mlflow"
            about="It keeps every training run, so that you can compare them."
          >
            <ExperimentsSection />
          </IntegrationGate>
        )}
      </div>
    </div>
  );
}
