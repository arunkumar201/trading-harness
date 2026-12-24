import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "Factor lab",
  about: "Pick a price or volume factor and see whether it ranked stocks by what they did next.",
  panel: lazy(() => import("./factor-lab")),
};
