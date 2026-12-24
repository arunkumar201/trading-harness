import { useQueryState } from "nuqs";
import { Suspense } from "react";

import { useIntegrations } from "@/api/queries";
import { ErrorBoundary } from "@/components/error-boundary";
import { EmptyState, LoadingState } from "@/components/panel-states";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";

import { IntegrationGate } from "./integration-gate";
import { INTEGRATION_PANELS } from "./panels";
import { PANEL_PARAM } from "./url-params";

/** The screens of the integrations, one at a time. Those that are on stand first. */
export function IntegrationPanels({
  panels = INTEGRATION_PANELS,
}: {
  panels?: typeof INTEGRATION_PANELS;
}) {
  const [asked, setAsked] = useQueryState("integration_panel", PANEL_PARAM);
  const { data } = useIntegrations();
  const isOn = (id: string) => data?.some((item) => item.id === id && item.on) ?? false;
  const inOrder = [...panels.filter(({ id }) => isOn(id)), ...panels.filter(({ id }) => !isOn(id))];
  const shown = panels.find(({ id }) => id === asked) ?? inOrder[0];
  if (!shown) return <EmptyState title="No integration has a screen here" />;
  const { id, title, panel: Panel } = shown;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="Integration"
        value={id}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(next) => next && void setAsked(next)}
        className="w-full shrink-0 flex-wrap justify-start border-b px-1.5 py-0.5"
      >
        {inOrder.map((one) => (
          <ToggleGroupItem
            key={one.id}
            value={one.id}
            className="h-7 px-1.5 text-xs text-muted-foreground"
          >
            {one.title}
            {data && !isOn(one.id) && " (off)"}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="min-h-0 flex-1">
        <ErrorBoundary key={id} name={title}>
          <IntegrationGate id={id}>
            <Suspense fallback={<LoadingState label={`Loading ${title}`} />}>
              <Panel />
            </Suspense>
          </IntegrationGate>
        </ErrorBoundary>
      </div>
    </div>
  );
}
