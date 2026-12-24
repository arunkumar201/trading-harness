import { toKey } from "@/lib/instrument";

import { STRATEGIES, type Side, type Strategy } from "../../types";

export type Command =
  | { kind: "help" | "market" | "portfolio" | "news" | "services" }
  | { kind: "price" | "quote" | "forecast"; symbol: string }
  | { kind: "backtest"; strategy: Strategy }
  | { kind: "order"; side: Side; symbol: string; quantity: number; limit: number | null }
  | { kind: "cancel"; id: string }
  | { kind: "alert"; symbol: string; side: "above" | "below"; level: number }
  | { kind: "watchlist"; action: "add" | "remove"; symbols: string[] }
  /** Words that are not a command. */
  | { kind: "talk" }
  /** A command written in a way that can't be run, with what to change. */
  | { kind: "wrong"; message: string };

export const HELP = [
  "`/market` how the market is doing",
  "`/quote SYMBOL` the newest price. `quote SYMBOL` works too",
  "`/price SYMBOL` recent prices",
  "`/forecast SYMBOL` the newest forecast, with how often such forecasts were right",
  "`/backtest STRATEGY` momentum, mean_reversion or equal_weight",
  "`/portfolio` your paper account",
  "`/buy SYMBOL QTY` or `/buy SYMBOL QTY limit PRICE`",
  "`/sell SYMBOL QTY` or `/sell SYMBOL QTY limit PRICE`",
  "`/cancel ID` stop a waiting order",
  "`/news` world events",
  "`/services` what is connected",
  "`/help` this list",
]
  .map((line) => `- ${line}`)
  .join("\n");

const wrong = (message: string): Command => ({ kind: "wrong", message });

const amount = (text: string | undefined): number =>
  text && /^\d[\d,]*(\.\d+)?$/.test(text) ? Number(text.replaceAll(",", "")) : Number.NaN;

function order(side: Side, words: string[]): Command {
  const [symbol, quantityText, limitWord, limitText, ...rest] = words;
  const usage = `Write it like \`/${side.toLowerCase()} RELIANCE 10\` or \`/${side.toLowerCase()} RELIANCE 10 limit 1200\`.`;
  if (!symbol || !quantityText || rest.length) return wrong(usage);
  const quantity = amount(quantityText);
  if (Number.isNaN(quantity)) return wrong(`${quantityText} is not a quantity. ${usage}`);
  if (limitWord === undefined) {
    return { kind: "order", side, symbol: toKey(symbol), quantity, limit: null };
  }
  const limit = amount(limitText);
  // Never fall back to a market order: a mistyped limit would trade at a price nobody asked for.
  if (limitWord.toLowerCase() !== "limit" || Number.isNaN(limit)) return wrong(usage);
  return { kind: "order", side, symbol: toKey(symbol), quantity, limit };
}

export function parseCommand(message: string): Command {
  const [name = "", ...words] = message.trim().split(/\s+/);
  const first = words[0];
  if (name.toLowerCase() === "quote" && first && words.length === 1) {
    return { kind: "quote", symbol: toKey(first) };
  }
  if (!name.startsWith("/")) return { kind: "talk" };
  switch (name.toLowerCase()) {
    case "/help":
      return { kind: "help" };
    case "/market":
      return { kind: "market" };
    case "/portfolio":
      return { kind: "portfolio" };
    case "/news":
      return { kind: "news" };
    case "/services":
      return { kind: "services" };
    case "/quote":
      return first
        ? { kind: "quote", symbol: toKey(first) }
        : wrong("Name a stock, like `/quote RELIANCE`.");
    case "/price":
      return first
        ? { kind: "price", symbol: toKey(first) }
        : wrong("Name a stock, like `/price RELIANCE`.");
    case "/forecast":
      return first
        ? { kind: "forecast", symbol: toKey(first) }
        : wrong("Name a stock, like `/forecast RELIANCE`.");
    case "/backtest": {
      const strategy = STRATEGIES.find((item) => item === first?.toLowerCase().replace("-", "_"));
      return strategy
        ? { kind: "backtest", strategy }
        : wrong(`Pick a strategy: ${STRATEGIES.map((item) => `\`${item}\``).join(", ")}.`);
    }
    case "/buy":
      return order("BUY", words);
    case "/sell":
      return order("SELL", words);
    case "/cancel":
      return first
        ? { kind: "cancel", id: first.toUpperCase() }
        : wrong("Give the order's id, like `/cancel S-4`.");
    case "/analyze":
    case "/impacts":
    case "/scan":
    case "/replay":
      return wrong(`${name} needs the full app. This sample in your browser doesn't have it.`);
    default:
      return wrong(`I don't know ${name}. These work:\n\n${HELP}`);
  }
}
