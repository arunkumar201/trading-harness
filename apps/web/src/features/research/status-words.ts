import type { ResearchStatus } from "@/api/types";

export const STATUS_WORDS: Record<ResearchStatus, string> = {
  queued: "Waiting",
  running: "Running",
  done: "Done",
  failed: "Failed",
  cancelled: "Stopped",
};
