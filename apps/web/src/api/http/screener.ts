import type { CallOptions } from "../client";
import type { ScreenerData } from "../types";
import { screenerPage } from "./market-shapes";
import type { Transport } from "./transport";

/** The most the backend sends at once. The filters run here, so they need every stock. */
const MAX_ROWS = 5000;

export async function fetchScreener(
  transport: Transport,
  { signal }: CallOptions = {},
): Promise<ScreenerData> {
  const path = `/api/v1/market/screener?limit=${MAX_ROWS}`;
  const { rows, total, flows, meta } = await transport.json(path, screenerPage, { signal });
  if (rows.length >= total) return { rows, flows, meta };
  const cut = `Only the first ${rows.length} of ${total} stocks are shown.`;
  return { rows, flows, meta: { ...meta, issues: [...meta.issues, cut] } };
}
