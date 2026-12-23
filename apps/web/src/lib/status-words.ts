import type { FeedState, Health } from "@/api/types";

export const FEED_WORD: Record<FeedState, string> = {
  connecting: "Connecting",
  live: "Prices live",
  delayed: "Prices delayed",
  offline: "Prices offline",
};

export const HEALTH_WORD: Record<Health, string> = {
  ok: "Working",
  degraded: "Partly working",
  down: "Not answering",
  not_configured: "Not connected",
};
