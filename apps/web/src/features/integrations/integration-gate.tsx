import { useQueryState } from "nuqs";
import type { ReactNode } from "react";

import { useIsOperator } from "@/api/roles";
import type { IntegrationState } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Button } from "@/components/ui/button";
import { useIntents } from "@/workspace/preferences";

import { ADMIN_VIEW_PARAM, INTEGRATION_PARAM } from "./url-params";
import { useIntegration } from "./use-integration";

/** Takes an operator to the switch of an integration. Shows nothing to anyone else. */
export function OpenIntegration({ id, children }: { id: string; children: ReactNode }) {
  const isOperator = useIsOperator();
  const openPanel = useIntents((state) => state.openPanel);
  const [, setView] = useQueryState("admin_view", ADMIN_VIEW_PARAM);
  const [, setOpen] = useQueryState("integration", INTEGRATION_PARAM);
  if (!isOperator) return null;
  const open = () => {
    void setView("integrations");
    void setOpen(id);
    openPanel("admin");
  };
  return (
    <Button size="sm" variant="outline" onClick={open}>
      {children}
    </Button>
  );
}

const WORDS: Record<IntegrationState, { is: string; button: string }> = {
  off: { is: "is off", button: "Turn it on" },
  needs_setup: { is: "needs a key or an address", button: "See what is missing" },
  starting: { is: "is starting", button: "See its state" },
  live: { is: "is starting", button: "See its state" },
  degraded: { is: "is starting", button: "See its state" },
  error: { is: "could not start", button: "See why" },
};

interface Props {
  id: string;
  /** What it is for, in a sentence, for whoever finds it off. */
  children: ReactNode;
  about?: string;
}

/** Shows its children while the integration is on, and otherwise why not and what to do about it. */
export function IntegrationGate({ id, about, children }: Props) {
  const { isOn, isLoading, error, summary, retry } = useIntegration(id);
  const isOperator = useIsOperator();
  if (isOn) return children;
  if (isLoading) return <LoadingState label="Loading" />;
  if (error) return <ErrorState error={error} onRetry={retry} />;
  if (!summary) return <EmptyState title="This is not part of this version">{about}</EmptyState>;
  const { is, button } = WORDS[summary.state];
  return (
    <EmptyState
      title={`${summary.title} ${is}`}
      action={isOperator && <OpenIntegration id={id}>{button}</OpenIntegration>}
    >
      {about} {!isOperator && "Ask whoever runs this server."}
    </EmptyState>
  );
}
