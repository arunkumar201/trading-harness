import { ApiError } from "../../client";
import type { ToolResult } from "../../types";
import type { SampleMonitoring } from "./monitoring";

type Run = (args: never) => ToolResult;

/** The tools that panels run by name. The chat has its own way to the others. */
export function sampleTools(monitoring: SampleMonitoring) {
  const tools: Record<string, Run> = {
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
