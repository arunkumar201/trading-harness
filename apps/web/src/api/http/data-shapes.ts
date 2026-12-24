import type { Backfill, DailySource } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

const source = oneOf(["sample", "nse", "bse"] as const satisfies readonly DailySource["source"][]);

export const dailySources = object({
  sources: list(
    object<DailySource>({
      source: oneOf(["sample", "nse", "bse", "announcements"]),
      synthetic: flag,
      collecting: flag,
      on_screen: flag,
      last_complete_session: nullable(text),
      expected_session: nullable(text),
      late: flag,
      gap_count: number,
      gaps: list(
        object({
          day: text,
          status: oneOf(["waiting", "missing", "failed"] as const),
          detail: nullable(text),
        }),
      ),
      rows: number,
      rejected_rows: number,
      rejected: list(object({ line: number, symbol: text, reason: text })),
      updated_at: nullable(text),
      problem: nullable(text),
    }),
  ),
});

export const backfill = object<Backfill>({
  id: text,
  source,
  start: text,
  end: text,
  status: oneOf(["queued", "running", "done", "failed", "cancelled"] as const),
  stopping: flag,
  sessions: nullable(number),
  done: number,
  not_ok: number,
  error: nullable(text),
});

export const backfillList = object({ backfills: list(backfill) });
