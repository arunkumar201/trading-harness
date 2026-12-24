import { useIntegrations } from "@/api/queries";

import { IntegrationGate } from "./integration-gate";
import { integrationPanel, type IntegrationTab } from "./panels";

/** The screen of one integration, behind its gate. */
export function IntegrationView({ tab }: { tab: IntegrationTab }) {
  const found = integrationPanel(tab);
  if (!found) return null;
  const { id, about, panel: Panel } = found;
  return (
    <IntegrationGate id={id} about={about}>
      <Panel />
    </IntegrationGate>
  );
}

/** Says after the name of a panel that its integration is off. Nothing after any other panel. */
export function OffMark({ panel }: { panel: string }) {
  const { data } = useIntegrations();
  const id = integrationPanel(panel)?.id;
  const isOff = id !== undefined && data?.some((one) => one.id === id && !one.on);
  return isOff ? <> (off)</> : null;
}
