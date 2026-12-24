import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "Factor lab",
  panel: lazy(() => import("./factor-lab")),
};
