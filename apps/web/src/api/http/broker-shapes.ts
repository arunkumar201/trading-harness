import type {
  Broker,
  BrokerHolding,
  BrokerLogin,
  BrokerPortfolio,
  McpKey,
  McpKeys,
  NewMcpKey,
} from "../types";
import {
  type Decode,
  flag,
  list,
  money,
  nullable,
  number,
  object,
  oneOf,
  ShapeError,
  text,
} from "./decode";

/** Anything but a three-letter code would make the browser's number format throw. */
const currency: Decode<string> = (value, path) => {
  if (typeof value !== "string" || !/^[A-Z]{3}$/.test(value)) throw new ShapeError(path);
  return value;
};

export const brokerList = object({
  brokers: list(
    object<Broker>({
      id: text,
      title: text,
      sample: flag,
      markets: list(text),
      currencies: list(currency),
      notice: text,
      state: oneOf(["not_connected", "waiting", "connected", "login_needed"] as const),
      account_label: nullable(text),
      connected_at: nullable(text),
      expires_at: nullable(text),
    }),
  ),
});

export const brokerLogin = object<BrokerLogin>({ state: text, login_url: nullable(text) });

export const brokerPortfolio = object<BrokerPortfolio>({
  holdings: list(
    object<BrokerHolding>({
      symbol: text,
      market: text,
      asset_type: oneOf(["equity", "etf", "currency_future"] as const),
      currency,
      quantity: money,
      multiplier: number,
      average_price: money,
      last_price: money,
      value: money,
      profit: money,
    }),
  ),
  cash: list(object({ currency, amount: money })),
  as_of: text,
});

const mcpKey = {
  id: text,
  name: text,
  created_at: text,
  expires_at: text,
  last_used_at: nullable(text),
};
export const mcpKeys = object<McpKeys>({ path: text, keys: list(object<McpKey>(mcpKey)) });
export const newMcpKey = object<NewMcpKey>({ ...mcpKey, path: text, key: text });
