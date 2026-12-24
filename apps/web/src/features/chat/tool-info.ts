import { readDraft } from "@/api/order-draft";
import type { OrderDraft } from "@/api/types";

import type { ToolCallView } from "./store";

/** Tool names are in docs/contract.md. A tool added later still gets a readable name below. */
const NAMES: Record<string, string> = {
  list_instruments: "Stock list",
  get_quote: "Price",
  get_price_history: "Price history",
  get_live_quote: "Live price",
  get_intraday_bars: "Prices within the day",
  get_market_overview: "Market overview",
  get_market_regime: "Market regime",
  get_stock_forecast: "Model forecast",
  list_forecasts: "Saved forecasts",
  get_forecast: "Saved forecast",
  get_forecast_scorecard: "Forecast track record",
  list_model_states: "Forecast models",
  run_backtest: "Quick backtest",
  replay_backtest: "Backtest replay",
  start_backtest: "Start a backtest",
  get_backtest: "Backtest",
  get_factor_ic: "Factor test",
  get_paper_account: "Paper account",
  get_paper_performance: "Paper performance",
  draft_paper_order: "Paper order draft",
  place_paper_order: "Paper order",
  cancel_paper_order: "Cancel paper order",
  get_world_events: "News and events",
  get_world_market_data: "World markets",
  get_stock_news: "News about a stock",
  get_event_impacts: "Headlines linked by a rule",
  get_company_announcements: "Company announcements",
  get_live_analysis: "Live analysis",
  scan_live_analysis: "Live analysis ranking",
  get_analysis_events: "Live analysis changes",
  get_service_status: "Services",
  create_alert: "New alert",
  list_alerts: "Alerts",
  set_alert_enabled: "Pause or resume an alert",
  delete_alert: "Delete an alert",
  list_notifications: "Alert messages",
  mark_notifications_read: "Mark alert messages as read",
  list_audit_log: "Alert changes",
  start_research: "Research",
  get_research_report: "Research report",
  list_research_runs: "Research runs",
  cancel_research: "Stop research",
};

/** `market.get_quote`, `market__get_quote` and `get_quote` are all "Price". */
export function toolTitle(name: string): string {
  const last = name.split(/\.|__|\//).at(-1) || name;
  const known = NAMES[last];
  if (known) return known;
  const words = last.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Tool";
}

/** A draft is only a proposal. The person places it from its card. */
export const isDraftTool = (name: string): boolean => /(^|[._/])draft_/i.test(name);

export const changesAccount = (name: string): boolean =>
  !isDraftTool(name) && /order|buy|sell|trade|cancel|paper|kill/i.test(name);

export const changesBacktests = (name: string): boolean => /backtest/i.test(name);

const placesOrder = (name: string): boolean =>
  changesAccount(name) && !/(^|[._])(get|list|show|read)_/i.test(name);

/** Sending the question again could trade again. A step that timed out may have gone through too. */
export const mayHaveTraded = (tools: readonly ToolCallView[]): boolean =>
  tools.some((tool) => placesOrder(tool.name));

const SYMBOL = /^[A-Z0-9][A-Z0-9&-]{0,19}$/;

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Looks in the result and one level down, for shapes like `{ order: { symbol } }`. */
function findText(data: Record<string, unknown>, names: readonly string[]): string | null {
  for (const place of [data, ...Object.values(data).filter(isRecord)]) {
    for (const name of names) {
      const value = place[name];
      if (typeof value === "string" && value) return value;
    }
  }
  return null;
}

export function resultSymbol(tool: ToolCallView): string | null {
  if (!tool.result) return null;
  const found =
    findText(tool.result.data, ["symbol"]) ?? findText(tool.arguments, ["symbol"]) ?? "";
  const symbol = found.toUpperCase();
  return SYMBOL.test(symbol) ? symbol : null;
}

export const resultDraft = (tool: ToolCallView): OrderDraft | null =>
  isDraftTool(tool.name) ? readDraft(tool.result?.data["draft"]) : null;

export function resultBacktestId(tool: ToolCallView): string | null {
  if (!tool.result) return null;
  const { data } = tool.result;
  // A research run has a run_id too, and there is no backtest behind it.
  const names = changesBacktests(tool.name) ? ["backtest_id", "run_id", "id"] : ["backtest_id"];
  return names.map((name) => findText(data, [name])).find(Boolean) ?? null;
}

/** A run that a tool started, read or stopped. */
export const resultResearchId = (tool: ToolCallView): string | null =>
  tool.result && /(^|[._/])(start_research|get_research_report|cancel_research)$/.test(tool.name)
    ? findText(tool.result.data, ["run_id"])
    : null;

/** Whether the AI view of the stock shows the same, with its track record and the evidence beside it. */
export const isInAiView = (name: string): boolean =>
  /(^|[._/])(get_stock_forecast|get_live_analysis)$/.test(name);
