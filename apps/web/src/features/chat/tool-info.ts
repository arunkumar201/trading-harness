import type { ToolCallView } from "./store";

const NAMES: Record<string, string> = {
  get_quote: "Price",
  get_quotes: "Prices",
  get_price: "Price",
  get_overview: "Market overview",
  market_overview: "Market overview",
  get_bars: "Price history",
  get_portfolio: "Paper portfolio",
  portfolio: "Paper portfolio",
  get_account: "Paper account",
  place_order: "Paper order",
  place_paper_order: "Paper order",
  paper_order: "Paper order",
  cancel_order: "Cancel paper order",
  cancel_paper_order: "Cancel paper order",
  run_backtest: "Backtest",
  backtest: "Backtest",
  get_events: "News and events",
  get_news: "News",
  world_events: "News and events",
  list_services: "Connected services",
  services: "Connected services",
};

/** `market.get_quote`, `market__get_quote` and `get_quote` are all "Price". */
export function toolTitle(name: string): string {
  const last = name.split(/\.|__|\//).at(-1) || name;
  const known = NAMES[last];
  if (known) return known;
  const words = last.replace(/[_-]+/g, " ").trim();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : "Tool";
}

export const changesAccount = (name: string): boolean =>
  /order|buy|sell|trade|cancel|paper|kill/i.test(name);

export const changesBacktests = (name: string): boolean => /backtest/i.test(name);

/** Sending these a second time could trade a second time. */
const placesOrder = (name: string): boolean =>
  changesAccount(name) && !/(^|[._])(get|list|show|read)_/i.test(name);

export const mayHaveTraded = (tools: readonly ToolCallView[]): boolean =>
  tools.some((tool) => tool.state !== "failed" && placesOrder(tool.name));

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

export function resultBacktestId(tool: ToolCallView): string | null {
  if (!tool.result) return null;
  const { data } = tool.result;
  const named = findText(data, ["backtest_id", "run_id"]);
  if (named || !changesBacktests(tool.name)) return named;
  return findText(data, ["id"]);
}
