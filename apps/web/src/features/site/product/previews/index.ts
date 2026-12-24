import type { ComponentType } from "react";

import { Assistant, Forecasts, Goals, Research } from "./intelligence";
import { Alerts, MarketDesk, News } from "./market";
import { DailyLeads, StockTimeline } from "./leads";
import { Team } from "./team";
import { Backtests, PaperTrading, RiskLimitsPreview } from "./trading";

/** The picture for each feature, by its address. */
export const PREVIEWS: Record<string, ComponentType> = {
  "market-desk": MarketDesk,
  "paper-trading": PaperTrading,
  "risk-limits": RiskLimitsPreview,
  research: Research,
  backtests: Backtests,
  forecasts: Forecasts,
  alerts: Alerts,
  news: News,
  assistant: Assistant,
  goals: Goals,
  team: Team,
  "daily-leads": DailyLeads,
  "stock-timeline": StockTimeline,
};
