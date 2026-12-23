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
      name: "analyst",
      title: "Research agents",
      health: "degraded",
      detail: "No AI model: reports list facts about the simulated prices.",
      tools: ["start_research", "get_research_report", "list_research_runs", "cancel_research"],
    },
    {
      name: "paper",
      title: "Paper trading",
      health: "ok",
      detail: "A practice account kept in this browser. No order reaches a broker.",
      tools: ["get_paper_account", "draft_paper_order", "cancel_paper_order"],
    },
    {
      name: "news",
      title: "News and events",
      health: "ok",
      detail: "Invented events, each marked as a sample.",
      tools: ["get_world_events"],
    },
    {
      name: "prediction",
      title: "Stock predictions",
      health: "degraded",
      detail: "Random numbers in place of forecasts. The sample model has passed no checks.",
      tools: ["get_stock_forecast", "get_stock_rankings"],
    },
    {
      name: "monitoring",
      title: "Alerts",
      health: "ok",
      detail: "Alerts on the simulated prices, kept in this browser.",
      tools: [
        "create_alert",
        "list_alerts",
        "set_alert_enabled",
        "delete_alert",
        "list_notifications",
        "mark_notifications_read",
      ],
    },
  ],
  chat: { mode: "commands", model: null },
  live_trading: false,
};
