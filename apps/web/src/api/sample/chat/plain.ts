import { STRATEGIES } from "../../types";
import type { Command } from "./parse";

/**
 * The commonest plain questions as commands. The backend reads many more of them, in
 * `harness_api/chat/understand.py`. This only keeps the sample's own suggestions working.
 */
export function readPlain(message: string, symbols: readonly string[]): Command | null {
  const text = message.toLowerCase();
  const named = symbols.filter((symbol) =>
    new RegExp(`(^|[^\\w:&-])${symbol.toLowerCase()}($|[^\\w&-])`).test(text),
  );
  const [symbol] = named;
  const order = /^(?:please )?(buy|sell) (\d[\d,]*) (\S+)$/.exec(text.trim());
  if (order && symbol && order[3]?.toUpperCase() === symbol) {
    return {
      kind: "order",
      side: order[1] === "buy" ? "BUY" : "SELL",
      symbol,
      quantity: Number(order[2]?.replaceAll(",", "")),
      limit: null,
    };
  }
  const price = /\b(above|below) (?:₹|rs\.? ?)?(\d[\d,]*(?:\.\d+)?)(?!\s*%)/.exec(text);
  if (symbol && price && /\b(alert|notify|tell me)\b/.test(text)) {
    const side = price[1] === "above" ? "above" : "below";
    return { kind: "alert", symbol, side, level: Number(price[2]?.replaceAll(",", "")) };
  }
  if (symbol && /\bwatchlist\b/.test(text)) {
    const action = /\b(remove|delete|drop)\b/.test(text) ? "remove" : "add";
    return { kind: "watchlist", action, symbols: named };
  }
  if (/\bback-?test/.test(text)) {
    const words = text.replaceAll(/[ -]/g, "_");
    return { kind: "backtest", strategy: STRATEGIES.find((s) => words.includes(s)) ?? "momentum" };
  }
  if (symbol) {
    if (/\b(forecast|predict|chance|likely)/.test(text)) return { kind: "forecast", symbol };
    if (/\b(price|quote|for and against|how is)\b/.test(text)) return { kind: "price", symbol };
    return null;
  }
  if (/\b(portfolio|holdings|positions|my account)\b/.test(text)) return { kind: "portfolio" };
  if (/\b(news|headlines)\b/.test(text)) return { kind: "news" };
  if (/\b(market|sectors?|movers?|strongest|weakest)\b/.test(text)) return { kind: "market" };
  return null;
}
