import { ApiError } from "../../client";
import type { ToolResult } from "../../types";
import type { SampleMarket } from "../market/market";
import type { SampleMonitoring } from "./monitoring";
import type { SampleResearch } from "./research";
import { stockForecast, stockRankings } from "./predictions";

type Run = (args: never) => ToolResult;

/** The tools that panels run by name. The chat has its own way to the others. */
export function sampleTools(
  market: SampleMarket,
  seed: number,
  monitoring: SampleMonitoring,
  research: SampleResearch,
) {
  const tools: Record<string, Run> = {
    get_stock_forecast: (args) => stockForecast(market, seed, args),
    get_stock_rankings: (args) => stockRankings(market, seed, args),
    start_research: (args) => research.start(args),
    list_research_runs: (args) => research.list(args),
    get_research_report: (args) => research.report(args),
    cancel_research: (args) => research.cancel(args),
    create_alert: (args) => monitoring.create(args),
    list_alerts: () => monitoring.list(),
    set_alert_enabled: (args) => monitoring.setEnabled(args),
    delete_alert: (args) => monitoring.delete(args),
    list_notifications: () => monitoring.notifications(),
    mark_notifications_read: (args) => monitoring.markRead(args),
  };
  return (name: string, args: object): ToolResult => {
    const run = Object.hasOwn(tools, name) ? tools[name] : undefined;
    if (!run) throw new ApiError("not_found", "There is no tool with that name.", 404);
    return run(args as never);
  };
}
