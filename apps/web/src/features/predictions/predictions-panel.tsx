import { TriangleAlertIcon } from "lucide-react";
import { useId } from "react";

import { ApiError, errorMessage } from "@/api/client";
import { useServices } from "@/api/queries";
import { isNotSaved, useStockForecast, useStockRankings } from "@/api/tool-queries";
import { EmptyState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Switch } from "@/components/ui/switch";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { toInstrumentId } from "@/lib/instrument";
import { usePreferences } from "@/workspace/preferences";

import { ForecastSection } from "./forecast-section";
import { RankingsSection } from "./rankings-section";
import { HORIZONS, usePredictionSettings } from "./settings";
import { ModelChecks, TrackRecord } from "./track-record-section";
import { warningIn } from "./words";

const isMissing = (error: unknown): boolean => error instanceof ApiError && error.status === 404;

/** Rankings and the forecast for the selected stock, never without the warnings that belong to them. */
export function PredictionsPanel() {
  const symbol = usePreferences((state) => state.symbol);
  const { horizon, allowExperimental } = usePredictionSettings();
  const instrumentId = toInstrumentId(symbol);
  const rankings = useStockRankings(horizon, allowExperimental);
  const forecast = useStockForecast(instrumentId, horizon);

  if (isMissing(rankings.error) || isMissing(forecast.error)) {
    return (
      <EmptyState
        title="The backend doesn't have predictions yet."
        action={
          <Button
            size="sm"
            variant="outline"
            onClick={() => {
              void rankings.refetch();
              void forecast.refetch();
            }}
          >
            Check again
          </Button>
        }
      />
    );
  }

  // Nothing is saved for any stock, so one answer is enough.
  if (isNotSaved(rankings.error)) {
    return (
      <>
        <Controls />
        <NoForecasts error={rankings.error} />
      </>
    );
  }

  const answers = [rankings.data, forecast.data].filter((answer) => answer !== undefined);
  const warnings = new Set(
    [
      rankings.data && warningIn(rankings.data.summary, rankings.data.data.note),
      forecast.data &&
        warningIn(forecast.data.summary, `${forecast.data.data.instrument_id} over `),
    ].filter((warning) => !!warning),
  );
  const isExperimental =
    rankings.data?.data.model_status === "experimental" ||
    forecast.data?.data.forecasts.some(({ model_status }) => model_status === "experimental");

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
        {warnings.size > 0 && (
          // Stays in view above the numbers while they scroll.
          <div
            role="note"
            aria-label="Warning"
            className="sticky top-0 z-10 flex items-start gap-2 border-b bg-card px-2.5 py-1.5 text-xs"
          >
            <TriangleAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0 text-sample" />
            <div className="min-w-0 flex-1 wrap-anywhere">
              {[...warnings].map((warning) => (
                <p key={warning}>{warning}</p>
              ))}
              <p className="mt-1 flex flex-wrap gap-1 empty:hidden">
                {answers.some(({ synthetic }) => synthetic) && <SampleBadge />}
                {isExperimental && <Badge variant="outline">Experimental model</Badge>}
              </p>
            </div>
          </div>
        )}
        <Controls />
        <ForecastSection symbol={symbol} horizon={horizon} query={forecast} />
        <RankingsSection selected={symbol} allowExperimental={allowExperimental} query={rankings} />
        {rankings.data?.data.model_id && (
          <ModelChecks horizon={horizon} modelId={rankings.data.data.model_id} />
        )}
        {rankings.data?.data.data_kind && (
          <TrackRecord horizon={horizon} isSample={rankings.data.data.data_kind === "sample"} />
        )}
        <p className="px-2.5 py-2 text-xs text-muted-foreground">
          Forecasts are estimates and are often wrong. They are information, not advice.
        </p>
      </div>
    </div>
  );
}

/** The backend makes forecasts in the background. It says itself how far it is. */
function NoForecasts({ error }: { error: unknown }) {
  const { data } = useServices();
  const service = data?.services.find(({ name }) => name === "prediction");
  return (
    <EmptyState title="There are no forecasts yet.">
      <p>{errorMessage(error)}</p>
      {service?.detail && <p>{service.detail}</p>}
      <p>This panel looks again by itself.</p>
    </EmptyState>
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
