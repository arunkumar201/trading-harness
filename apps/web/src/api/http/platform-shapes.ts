import type {
  HealthLevel,
  JobStatus,
  PlatformBackups,
  PlatformEvents,
  PlatformJob,
  PlatformJobs,
  PlatformOverview,
} from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

const level = oneOf([
  "ok",
  "warning",
  "down",
  "not_configured",
] as const satisfies readonly HealthLevel[]);

export const JOB_STATUSES = [
  "queued",
  "running",
  "done",
  "failed",
  "cancelled",
] as const satisfies readonly JobStatus[];

export const platformOverview = object<PlatformOverview>({
  at: text,
  parts: list(
    object({
      name: oneOf(["database", "redis", "events", "jobs", "backups"] as const),
      level,
      detail: text,
    }),
  ),
  processes: list(object({ process: text, level, instances: number, heard_at: text })),
});

export const platformJob = object<PlatformJob>({
  key: text,
  kind: text,
  status: oneOf(JOB_STATUSES),
  attempts: number,
  max_attempts: number,
  cancel_requested: flag,
  error: nullable(text),
  run_after: text,
  created_at: text,
  updated_at: text,
});

export const platformJobs = object<PlatformJobs>({
  jobs: list(platformJob),
  total: number,
  counts: object({
    queued: number,
    running: number,
    done: number,
    failed: number,
    cancelled: number,
  }),
  kinds: list(text),
});

export const platformEvents = object<PlatformEvents>({
  relay: level,
  detail: text,
  waiting: number,
  lag_seconds: number,
  events: list(
    object({
      seq: number,
      event_id: text,
      type: text,
      created_at: text,
      published_at: nullable(text),
    }),
  ),
});

export const platformBackups = object<PlatformBackups>({
  level,
  detail: text,
  archiving: flag,
  last_archived_at: nullable(text),
  last_failed_at: nullable(text),
  failed_count: number,
  runs: list(object({ stamp: text, finished_at: text, size_bytes: number })),
});
