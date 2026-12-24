import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "Macro",
  panel: lazy(() => import("./macro-panel")),
};
