import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "Technical scan",
  panel: lazy(() => import("./scan-panel")),
};
