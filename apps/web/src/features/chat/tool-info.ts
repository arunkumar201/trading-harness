import { readDraft } from "@/api/order-draft";
import type { OrderDraft } from "@/api/types";

import { readProposal, type Proposal } from "./proposal";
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
  get_forecast_rankings: "Forecast rankings",
  get_daily_leads: "Daily leads",
  get_lead_record: "How past leads did",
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
  get_broker_holdings: "Your brokers",
  draft_paper_order: "Paper order draft",
  place_paper_order: "Paper order",
  cancel_paper_order: "Cancel paper order",
  get_world_events: "News and events",
  get_world_market_data: "World markets",
  get_stock_news: "News about a stock",
  get_event_impacts: "Headlines linked by a rule",
  get_company_announcements: "Company announcements",
  get_stock_timeline: "What happened to a stock",
  get_live_analysis: "Live analysis",
  scan_live_analysis: "Live analysis ranking",
  screen_stocks: "Screener",
  get_analysis_events: "Live analysis changes",
  get_service_status: "Services",
  load_skill: "Open a skill",
  propose_schedule: "Suggested schedule",
  propose_memory: "Suggested memory",
  propose_alert: "Suggested alert",
  propose_watchlist_change: "Suggested watchlist change",
  create_alert: "New alert",
  list_alerts: "Alerts",
  set_alert_enabled: "Pause or resume an alert",
  delete_alert: "Delete an alert",
  list_notifications: "Alert messages",
  mark_notifications_read: "Mark alert messages as read",
  list_audit_log: "Alert changes",
  plan_research: "Research plan",
  start_research: "Research",
  get_research_report: "Research report",
  list_research_runs: "Research runs",
  cancel_research: "Stop research",
};

export const baseName = (name: string): string => name.split(/\.|__|\//).at(-1) || name;

/** `market.get_quote`, `market__get_quote` and `get_quote` are all "Price". */
export function toolTitle(name: string): string {
  const last = baseName(name);
  const known = NAMES[last];
  if (known) return known;
  const words = last.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Tool";
}

/** While it runs, and once it is done. `$` is the stock or the strategy that it is about. */
const STEPS: Record<string, readonly [string, string]> = {
  list_instruments: ["Looking through the stock list", "Looked through the stock list"],
  get_quote: ["Looking up the price of $", "Looked up the price of $"],
  get_live_quote: ["Looking up the price of $", "Looked up the price of $"],
  get_price_history: ["Reading the price history of $", "Read the price history of $"],
  get_market_overview: ["Looking at the whole market", "Looked at the whole market"],
  get_market_regime: ["Judging the state of the market", "Judged the state of the market"],
  get_stock_forecast: ["Looking for a forecast for $", "Looked for a forecast for $"],
  get_forecast_rankings: ["Ranking stocks by their forecast", "Ranked stocks by their forecast"],
  get_daily_leads: ["Reading the daily leads", "Read the daily leads"],
  get_lead_record: ["Checking how past leads did", "Checked how past leads did"],
  run_backtest: ["Testing $ on past prices", "Tested $ on past prices"],
  start_backtest: ["Starting a backtest of $", "Started a backtest of $"],
  get_backtest: ["Looking up the backtest", "Looked up the backtest"],
  replay_backtest: ["Replaying $ order by order", "Replayed $ order by order"],
  get_paper_account: ["Opening your paper account", "Read your paper account"],
  get_paper_performance: ["Measuring your paper account", "Measured your paper account"],
  get_broker_holdings: ["Reading your brokers", "Read your brokers"],
  draft_paper_order: ["Checking the order for $", "Checked the order for $"],
  cancel_paper_order: ["Cancelling the paper order", "Cancelled the paper order"],
  get_world_events: ["Reading world news", "Read world news"],
  get_stock_news: ["Looking for news about $", "Looked for news about $"],
  get_event_impacts: ["Matching headlines to stocks", "Matched headlines to stocks"],
  get_company_announcements: ["Reading announcements of $", "Read announcements of $"],
  get_stock_timeline: ["Reading what happened to $", "Read what happened to $"],
  get_live_analysis: ["Analysing the prices of $", "Analysed the prices of $"],
  scan_live_analysis: ["Ranking the watched stocks", "Ranked the watched stocks"],
  screen_stocks: ["Filtering the stocks", "Filtered the stocks"],
  get_service_status: ["Checking what is connected", "Checked what is connected"],
  propose_alert: ["Preparing an alert for $", "Prepared an alert for $"],
  propose_watchlist_change: ["Preparing a watchlist change", "Prepared a watchlist change"],
  list_alerts: ["Reading your alerts", "Read your alerts"],
  plan_research: ["Planning research on $", "Planned research on $"],
  start_research: ["Starting research on $", "Started research on $"],
  get_research_report: ["Opening the research report", "Opened the research report"],
  list_research_runs: ["Listing your research", "Listed your research"],
};

/** What a step does, as a sentence: "Read the price history of TCS". */
export function stepText({ name, arguments: args, state }: ToolCallView): string {
  const words = STEPS[baseName(name)];
  if (!words) return toolTitle(name);
  const about = [args["symbol"], args["strategy"]].find((value) => typeof value === "string");
  const text = words[state === "done" ? 1 : 0];
  return typeof about === "string"
    ? text.replace("$", about.replaceAll("_", " "))
    : text.replace(/ (?:of|for|on|about|to) \$/, "").replace("$ ", "");
}

/** A draft is only a proposal. The person places it from its card. */
export const isDraftTool = (name: string): boolean => /(^|[._/])draft_/i.test(name);

export const changesAccount = (name: string): boolean =>
  !isDraftTool(name) &&
  !baseName(name).startsWith("propose_") &&
  /order|buy|sell|trade|cancel|paper|kill/i.test(name);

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

/** A change that a person makes with a press on its card, or null for any other step. */
export const resultProposal = (tool: ToolCallView): Proposal | null =>
  baseName(tool.name).startsWith("propose_") ? readProposal(tool.result?.data["proposal"]) : null;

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

/** A tool that drafts, places or cancels a paper order. The question that ran it stays as it was. */
export const isOrderTool = (name: string): boolean =>
  ["draft_paper_order", "place_paper_order", "cancel_paper_order"].includes(baseName(name));
