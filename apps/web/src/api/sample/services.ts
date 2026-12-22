import type { ServicesData } from "../types";

export const SAMPLE_SERVICES: ServicesData = {
  services: [
    {
      name: "market",
      title: "Market data",
      health: "ok",
      detail: "Simulated prices, made in your browser. The market never closes.",
      tools: ["get_market_overview", "get_price_history"],
    },
    {
      name: "research",
      title: "Research",
      health: "ok",
      detail: "Backtests on the simulated history.",
      tools: ["run_backtest"],
    },
    {
      name: "paper",
      title: "Paper trading",
      health: "ok",
      detail: "A practice account kept in this browser. No order reaches a broker.",
      tools: ["get_paper_account", "place_paper_order", "cancel_paper_order"],
    },
    {
      name: "news",
      title: "News and events",
      health: "ok",
      detail: "Invented events, each marked as a sample.",
      tools: ["get_world_events"],
    },
  ],
  chat: { mode: "commands", model: null },
  live_trading: false,
};
