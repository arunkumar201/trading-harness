import type { ComponentType } from "react";

/** What `src/integrations/<id>/index.tsx` exports as `PANEL`. Load the panel itself with `lazy`. */
export interface IntegrationPanel {
  title: string;
  panel: ComponentType;
}

const found = import.meta.glob<{ PANEL: IntegrationPanel }>("../../integrations/*/index.tsx", {
  eager: true,
});

/** By the id of the integration, which is the name of its folder. There is no list to edit. */
export const INTEGRATION_PANELS: readonly (IntegrationPanel & { id: string })[] = Object.entries(
  found,
)
  .map(([path, { PANEL }]) => ({ ...PANEL, id: path.split("/").at(-2) ?? path }))
  .toSorted((a, b) => a.title.localeCompare(b.title));

export const HAS_INTEGRATION_PANELS = INTEGRATION_PANELS.length > 0;
