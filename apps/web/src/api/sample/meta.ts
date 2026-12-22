import type { DataMeta } from "../types";
import { isoDate } from "./market/session";

export const SAMPLE_SOURCE = "Sample market (simulated in your browser)";

export const sampleMeta = (session: number): DataMeta => ({
  source: SAMPLE_SOURCE,
  as_of: isoDate(session),
  adjusted: true,
  synthetic: true,
  issues: [],
});
