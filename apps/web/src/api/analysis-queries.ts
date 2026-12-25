import { keepPreviousData, useInfiniteQuery, useQuery } from "@tanstack/react-query";

import { toInstrumentId } from "@/lib/instrument";

import { useApi } from "./context";
import { analysisEvents, liveAnalysis, type ScanQuery } from "./http/analysis-shapes";
import { runTool } from "./tool-queries";

/** The reading of one stock is read through the tools of the live analysis, the scan by its route. */

const SECOND = 1000;
const EVENTS = 5;
const SCAN_PAGE = 100;

/** The reading of one stock. Follows the price while the market is open. */
export const useLiveAnalysis = (symbol: string, enabled = true) => {
  const api = useApi();
  return useQuery({
    enabled,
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
export const useAnalysisEvents = (symbol: string, enabled = true) => {
  const api = useApi();
  return useQuery({
    enabled,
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

/** Every stock's reading, a page at a time. The backend filters and sorts. */
export const useReadingScan = (query: Omit<ScanQuery, "offset" | "limit">) => {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: ["analysis", "scan", query],
    queryFn: ({ signal, pageParam }) =>
      api.scanReadings({ ...query, offset: pageParam, limit: SCAN_PAGE }, { signal }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const seen = pages.reduce((sum, { rows }) => sum + rows.length, 0);
      return last.rows.length > 0 && seen < last.total ? seen : undefined;
    },
    placeholderData: keepPreviousData,
    // Rows must not move under someone who reads them, so only a history still loading is polled.
    refetchInterval: ({ state }) => (state.data?.pages.at(-1)?.loading ? 2 * SECOND : false),
  });
};
