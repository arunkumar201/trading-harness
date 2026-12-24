import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "Macro",
  about:
    "US rates, oil and gas, the rupee and inflation, each with its past and the Indian stocks it bears on.",
  panel: lazy(() => import("./macro-panel")),
};
