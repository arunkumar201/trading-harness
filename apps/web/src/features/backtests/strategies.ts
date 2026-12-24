import type { BacktestReport, BrokerCosts, Strategy } from "@/api/types";

export const STRATEGY_INFO: Record<Strategy, { title: string; plain: string }> = {
  momentum: {
    title: "Momentum",
    plain: "Buys the stocks that rose the most over the lookback.",
  },
  mean_reversion: {
    title: "Mean reversion",
    plain: "Buys the stocks that fell the most over the lookback, hoping they recover.",
  },
  equal_weight: {
    title: "Equal weight",
    plain: "Puts the same amount in each stock. A simple yardstick for the other two.",
  },
};

/** The two ways to test give different returns for one strategy, so each result says which it is. */
export const engineWords = (engine: BacktestReport["engine"]): string =>
  engine === "paper" ? "Full test, with risk limits" : "Quick estimate, no risk limits";

const delivery = (broker: string) => ({
  title: broker,
  plain: `Brokerage, taxes and fees use ${broker} delivery rates.`,
});

export const COSTS_INFO: Record<BrokerCosts, { title: string; plain: string }> = {
  zerodha: delivery("Zerodha"),
  upstox: delivery("Upstox"),
  fyers: delivery("Fyers"),
  dhan: delivery("Dhan"),
  full_service: {
    title: "Full-service broker",
    plain: "Brokerage, taxes and fees use the delivery rates of a full-service broker.",
  },
  zero: {
    title: "No charges",
    plain: "Leaves out brokerage, taxes and fees. A real account always pays them.",
  },
};
