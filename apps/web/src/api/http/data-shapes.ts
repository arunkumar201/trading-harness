import type { DailySource } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

export const dailySources = object({
  sources: list(
    object<DailySource>({
      source: oneOf(["sample", "nse", "bse", "announcements"]),
      synthetic: flag,
      last_complete_session: nullable(text),
      expected_session: nullable(text),
      late: flag,
      gap_count: number,
      gaps: list(
        object({
          day: text,
          status: oneOf(["waiting", "missing", "failed"]),
          detail: nullable(text),
        }),
      ),
      rows: number,
      rejected_rows: number,
      problem: nullable(text),
    }),
  ),
});
