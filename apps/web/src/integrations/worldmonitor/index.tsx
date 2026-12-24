import { lazy } from "react";

import type { IntegrationPanel } from "@/features/integrations/panels";

export const PANEL: IntegrationPanel = {
  title: "World markets",
  about: "World shares, commodities, crypto and Gulf markets to read beside the news.",
  panel: lazy(() => import("./world-markets")),
};
