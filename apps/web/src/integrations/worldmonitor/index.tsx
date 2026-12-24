import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "World markets",
  panel: lazy(() => import("./world-markets")),
};
