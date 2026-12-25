import type { ToolResult } from "../../types";

/** All invented, with names that can't be taken for a real market. */
const QUOTES = [
  ["SMP-US", "Sample US index", "equity", 5120.4, 0.6],
  ["SMP-EU", "Sample Europe index", "equity", 2410.15, -0.3],
  ["SMP-JP", "Sample Japan index", "equity", 38110, 1.1],
  ["SMP-OIL", "Sample crude oil", "commodity", 71.35, -1.8],
  ["SMP-AU", "Sample gold", "commodity", 2650.2, 0.2],
  ["SMP-CU", "Sample copper", "commodity", 4.21, null],
  ["SMP-COIN", "Sample coin", "crypto", 60120, 2.4],
  ["SMP-GULF", "Sample Gulf index", "gulf", 11890.6, -0.1],
] as const;

export const sampleWorldMarkets = (): ToolResult => ({
  summary: `${QUOTES.length} made-up world market quotes.`,
  data: {
    quotes: QUOTES.map(([symbol, name, asset_class, price, change_pct]) => ({
      symbol,
      name,
      asset_class,
      price,
      change_pct,
    })),
    sentiment: null,
    health: "ok",
  },
  source: "Sample world markets",
  as_of: null,
  synthetic: true,
});
