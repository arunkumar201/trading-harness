import type { Side } from "@/api/types";
import { formatMoney, formatQuantity } from "@/lib/format";
import { currencyOf, isIndian, labelOf, toKey } from "@/lib/instrument";

/** What a short phrase in the search box asks for. It only ever fills in a form or opens a panel. */
export type Phrase =
  | { kind: "ticket"; symbol: string; side: Side; quantity?: number; price?: number }
  | { kind: "alert"; symbol: string; side: "above" | "below"; level: number }
  | { kind: "research" | "forecast"; symbol: string };

const STOCK = "([a-z0-9&._:-]+)(?:\\s+(nse|bse|nyse|nasdaq))?";
const NUMBER = "(?:₹|\\$|rs\\.?\\s*)?([\\d,]+(?:\\.\\d+)?)";
const TICKET = new RegExp(
  `^(buy|sell)\\s+${STOCK}(?:\\s+(\\d{1,9}))?(?:\\s+(?:limit|at|@)\\s*${NUMBER})?$`,
  "i",
);
const ALERT = new RegExp(`^alert\\s+${STOCK}\\s+(above|below)\\s+${NUMBER}$`, "i");
const OPEN = new RegExp(`^(research|forecast)\\s+${STOCK}$`, "i");

const positive = (text: string | undefined): number | undefined => {
  const value = Number(text?.replaceAll(",", ""));
  return value > 0 ? value : undefined;
};

/**
 * Understands `buy TCS 10`, `sell INFY 5 limit 1500`, `alert TCS above 4200`, `research TCS` and
 * `forecast TCS`. Null for anything else, and for a stock that this market doesn't have. A US share can
 * only be traded: there are no alerts, forecasts or research on one.
 */
export function readPhrase(text: string, symbols: readonly string[]): Phrase | null {
  const typed = text.trim();
  const find = (name = "", exchange = ""): string | null => {
    const key = toKey(exchange ? `${exchange}:${name}` : name);
    return symbols.includes(key) ? key : null;
  };

  const ticket = TICKET.exec(typed);
  if (ticket) {
    const [, side, name, exchange, quantity, price] = ticket;
    const symbol = find(name, exchange);
    // "buy TCS 0" is a slip, and one share is not what it means.
    if (!symbol || (quantity && !positive(quantity)) || (price && !positive(price))) return null;
    const [count, limit] = [positive(quantity), positive(price)];
    return {
      kind: "ticket",
      symbol,
      side: side?.toLowerCase() === "sell" ? "SELL" : "BUY",
      ...(count && { quantity: count }),
      ...(limit && { price: limit }),
    };
  }
  const alert = ALERT.exec(typed);
  if (alert) {
    const [, name, exchange, side, price] = alert;
    const [symbol, level] = [find(name, exchange), positive(price)];
    if (!symbol || !level || !isIndian(symbol)) return null;
    return {
      kind: "alert",
      symbol,
      side: side?.toLowerCase() === "below" ? "below" : "above",
      level,
    };
  }
  const open = OPEN.exec(typed);
  const symbol = open && find(open[2], open[3]);
  if (!symbol || !isIndian(symbol)) return null;
  return { kind: open[1]?.toLowerCase() === "research" ? "research" : "forecast", symbol };
}

/** What a press will do, in words that leave no doubt that nothing is sent. */
export function phraseTitle(phrase: Phrase): string {
  const stock = labelOf(phrase.symbol);
  switch (phrase.kind) {
    case "ticket": {
      const side = phrase.side === "BUY" ? "Buy" : "Sell";
      const count = phrase.quantity ? `${formatQuantity(phrase.quantity)} ` : "";
      const price = phrase.price
        ? `, limit ${formatMoney(phrase.price, currencyOf(phrase.symbol))}`
        : "";
      return `Fill the ticket: ${side} ${count}${stock}${price}`;
    }
    case "alert":
      return `Fill in an alert: ${stock} ${phrase.side} ${formatMoney(phrase.level, currencyOf(phrase.symbol))}`;
    case "research":
      return `Open research on ${stock}`;
    case "forecast":
      return `Open the forecast for ${stock}`;
  }
}
