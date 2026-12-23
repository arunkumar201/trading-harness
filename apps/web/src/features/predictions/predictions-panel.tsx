import { useId } from "react";

import { useForecastHistory, useForecastRankings, useForecasts } from "@/api/queries";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { usePreferences } from "@/workspace/preferences";

import { CalibrationSection } from "./calibration-section";
import { ForecastSection } from "./forecast-section";
import { HistorySection } from "./history-section";
import { Warnings } from "./model-marks";
import { RankingsSection } from "./rankings-section";
import { HORIZONS, usePredictionSettings } from "./settings";

/**
 * The forecast for the selected stock and the rankings, never without what belongs to them: the
 * model, how often it was right, and whether the prices are real.
 */
export function PredictionsPanel() {
  const symbol = usePreferences((state) => state.symbol);
  const { horizon, allowExperimental } = usePredictionSettings();
  const rankings = useForecastRankings(horizon, allowExperimental);
  const forecasts = useForecasts(symbol, horizon);
  const history = useForecastHistory(symbol, horizon);

  const ranked = rankings.data?.model;
  const shown = [...(forecasts.data?.models ?? []), ...(ranked ? [ranked] : [])];
  const models = [...new Map(shown.map((model) => [model.id, model])).values()];
  const isSample = [rankings.data, forecasts.data, history.data].some((data) => data?.synthetic);

  return (
    <div className="@container h-full min-h-0">
      <div
        // Scrolls, so the keyboard must be able to reach it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label="Forecasts and rankings"
        className="h-full overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <Warnings models={models} isSample={isSample} />
        <Controls />
        <ForecastSection symbol={symbol} horizon={horizon} query={forecasts} />
        <RankingsSection selected={symbol} allowExperimental={allowExperimental} query={rankings} />
        {models.map((model) => (
          <CalibrationSection key={model.id} model={model} />
        ))}
        <HistorySection symbol={symbol} query={history} />
        <p className="px-2.5 py-2 text-xs text-muted-foreground">
          Forecasts are estimates and are often wrong. They are information, not advice.
        </p>
      </div>
    </div>
  );
}

function Controls() {
  const { horizon, allowExperimental } = usePredictionSettings();
  const id = useId();
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b px-2.5 py-1.5">
      <ToggleGroup
        type="single"
        size="sm"
        variant="outline"
        aria-label="How far ahead"
        value={String(horizon)}
        onValueChange={(value) => {
          const next = HORIZONS.find((item) => String(item) === value);
          if (next) usePredictionSettings.setState({ horizon: next });
        }}
      >
        {HORIZONS.map((item) => (
          <ToggleGroupItem key={item} value={String(item)} className="h-7">
            {item} sessions
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="flex items-center gap-2">
        <Switch
          id={id}
          size="sm"
          checked={allowExperimental}
          onCheckedChange={(next) => usePredictionSettings.setState({ allowExperimental: next })}
          aria-describedby={`${id}-help`}
        />
        <div>
          <Label htmlFor={id} className="text-xs">
            Rank with experimental models
          </Label>
          <p id={`${id}-help`} className="text-xs text-muted-foreground">
            They have not passed their release checks.
          </p>
        </div>
      </div>
    </div>
  );
}
