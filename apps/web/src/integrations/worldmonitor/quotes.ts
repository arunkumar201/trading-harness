import { useQuery } from "@tanstack/react-query";

import { useApi } from "@/api/context";
import { list, nullable, number, object, text } from "@/api/http/decode";
import { runTool } from "@/api/tool-queries";

export interface WorldQuote {
  symbol: string;
  name: string | null;
  asset_class: string;
  price: number;
  change_pct: number | null;
}

const worldQuotes = object({
  quotes: list(
    object<WorldQuote>({
      symbol: text,
      name: nullable(text),
      asset_class: text,
      price: number,
      change_pct: nullable(number),
    }),
  ),
  sentiment: nullable(object({ score: number, label: nullable(text) })),
  health: text,
});

/** The backend keeps one copy for everybody, so asking each minute costs its source nothing more. */
export const useWorldQuotes = () => {
  const api = useApi();
  return useQuery({
    queryKey: ["worldmonitor", "quotes"],
    queryFn: ({ signal }) =>
      runTool(api, "get_world_market_data", { limit: 100 }, worldQuotes, { signal }),
    refetchInterval: 60_000,
  });
};
