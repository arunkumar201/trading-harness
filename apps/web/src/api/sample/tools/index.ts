import { ApiError } from "../../client";
import type { ToolResult } from "../../types";
import { SampleAnalysis } from "./analysis";
import type { SampleMonitoring } from "./monitoring";
import type { SampleResearch } from "./research";
import { sampleWorldMarkets } from "./world-markets";

type Run = (args: never) => ToolResult;

/** The tools that panels run by name. The chat has its own way to the others. */
export function sampleTools(monitoring: SampleMonitoring, research: SampleResearch) {
  const analysis = new SampleAnalysis(research.market);
  const tools: Record<string, Run> = {
    get_live_analysis: (args) => analysis.one(args),
    get_analysis_events: (args) => analysis.events(args),
    plan_research: (args) => research.plan(args),
    start_research: (args) => research.start(args),
    list_research_runs: (args) => research.list(args),
    get_research_report: (args) => research.report(args),
    cancel_research: (args) => research.cancel(args),
    create_alert: (args) => monitoring.create(args),
    list_alerts: () => monitoring.list(),
    set_alert_enabled: (args) => monitoring.setEnabled(args),
    delete_alert: (args) => monitoring.delete(args),
    list_notifications: () => monitoring.notifications(),
    get_world_market_data: () => sampleWorldMarkets(),
    mark_notifications_read: (args) => monitoring.markRead(args),
  };
  return (name: string, args: object): ToolResult => {
    const run = Object.hasOwn(tools, name) ? tools[name] : undefined;
    if (!run) throw new ApiError("not_found", "There is no tool with that name.", 404);
    return run(args as never);
  };
}
