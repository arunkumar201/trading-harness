import type { Strategy } from "@/api/types";

export const STRATEGY_INFO: Record<Strategy, { title: string; plain: string }> = {
  momentum: {
    title: "Momentum",
    plain: "Buys the stocks that rose the most over the lookback.",
  },
  mean_reversion: {
    title: "Mean reversion",
    plain:
      "Buys the stocks furthest below their average price over the lookback, hoping they recover.",
  },
  equal_weight: {
    title: "Equal weight",
    plain: "Puts the same amount in each stock. A simple yardstick for the other two.",
  },
};
