import { useQuery } from "@tanstack/react-query";

import { toInstrumentId } from "@/lib/instrument";

import { useApi } from "./context";
import { analysisEvents, liveAnalysis } from "./http/analysis-shapes";
import { runTool } from "./tool-queries";

/** The live technical analysis has no endpoints of its own. It is read through its tools. */

const SECOND = 1000;
const EVENTS = 5;

/** The reading of one stock. Follows the price while the market is open. */
export const useLiveAnalysis = (symbol: string) => {
  const api = useApi();
  return useQuery({
    queryKey: ["analysis", "live", symbol],
    queryFn: ({ signal }) =>
      runTool(api, "get_live_analysis", { symbol: toInstrumentId(symbol) }, liveAnalysis, {
        signal,
      }),
    refetchInterval: ({ state }) =>
      state.data?.data.analysis.status === "live" ? 5 * SECOND : 60 * SECOND,
  });
};

/** What changed lately in that reading, oldest first. */
export const useAnalysisEvents = (symbol: string) => {
  const api = useApi();
  return useQuery({
    queryKey: ["analysis", "events", symbol],
    queryFn: ({ signal }) =>
      runTool(
        api,
        "get_analysis_events",
        { symbol: toInstrumentId(symbol), limit: EVENTS },
        analysisEvents,
        { signal },
      ),
    refetchInterval: 30 * SECOND,
  });
};
