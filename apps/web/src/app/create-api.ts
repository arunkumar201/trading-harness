import type { HarnessApi } from "@/api/client";

/**
 * Picks the data source once, from VITE_DATA_SOURCE. It never falls back from one to the other:
 * sample prices must not appear because the real backend went away.
 */
export async function createApi(): Promise<HarnessApi> {
  const source = import.meta.env.VITE_DATA_SOURCE || "sample";
  if (source === "api") return (await import("@/api/http")).createHttpApi();
  if (source !== "sample") throw new Error(`VITE_DATA_SOURCE must be sample or api, not ${source}`);
  const { createSampleApi } = await import("@/api/sample");
  const tickMs = Number(import.meta.env.VITE_SAMPLE_TICK_MS);
  return createSampleApi(tickMs > 0 ? { tickMs } : {});
}
