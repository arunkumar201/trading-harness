import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "Technical scan",
  about:
    "Every stock by a technical score from its past prices, with filters for trend, pattern and sector.",
  panel: lazy(() => import("./scan-panel")),
};
