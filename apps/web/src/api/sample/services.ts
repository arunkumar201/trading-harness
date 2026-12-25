import { isoDate } from "./market/session";
import type { ServicesData, StatusData, StatusPart } from "../types";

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
      tools: [
        "plan_research",
        "start_research",
        "get_research_report",
        "list_research_runs",
        "cancel_research",
      ],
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
      name: "forecasts",
      title: "Forecasts",
      health: "degraded",
      detail: "Random numbers in place of forecasts. The sample models have passed no checks.",
      tools: ["get_stock_forecast"],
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

const STATE: Record<ServicesData["services"][number]["health"], StatusPart["state"]> = {
  ok: "ok",
  degraded: "limited",
  down: "down",
  not_configured: "off",
};

export const sampleStatus = (session: number, now: number): StatusData => ({
  overall: "limited",
  checked_at: new Date(now).toISOString(),
  parts: SAMPLE_SERVICES.services.map(({ name, title, health, detail }) => ({
    key: name,
    title,
    state: STATE[health],
    detail,
  })),
  data: [
    {
      key: "daily",
      title: "Daily prices",
      state: "sample",
      as_of: isoDate(session),
      at: null,
      detail: "Made-up prices for trying the app. They are no real market prices.",
    },
    {
      key: "live",
      title: "Live prices",
      state: "sample",
      as_of: null,
      at: new Date(now).toISOString(),
      detail: "Made-up prices that move, also when the market is closed.",
    },
  ],
});
