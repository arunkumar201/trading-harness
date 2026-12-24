import type { ComponentType } from "react";

/** What `src/integrations/<id>/index.tsx` exports as `PANEL`. Load the panel itself with `lazy`. */
export interface IntegrationPanel {
  title: string;
  /** What it is for, in a sentence, for whoever finds it off. */
  about: string;
  panel: ComponentType;
}

const found = import.meta.glob<{ PANEL: IntegrationPanel }>("../../integrations/*/index.tsx", {
  eager: true,
});

/** The name of a panel of the workspace that an integration brings, in links and saved layouts too. */
export type IntegrationTab = `integration_${string}`;

/** One tab under the chart for each folder in `src/integrations`. There is no list to edit. */
export const INTEGRATION_PANELS: readonly (IntegrationPanel & {
  id: string;
  tab: IntegrationTab;
})[] = Object.entries(found)
  .map(([path, { PANEL }]) => {
    const id = path.split("/").at(-2) ?? path;
    return { ...PANEL, id, tab: `integration_${id}` as const };
  })
  .toSorted((a, b) => a.title.localeCompare(b.title));

export const INTEGRATION_TABS: readonly IntegrationTab[] = INTEGRATION_PANELS.map(({ tab }) => tab);

export const integrationPanel = (tab: string) => INTEGRATION_PANELS.find((one) => one.tab === tab);
