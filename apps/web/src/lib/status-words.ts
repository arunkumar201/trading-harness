import type { Health } from "@/api/types";
import type { LiveState } from "@/live/feed";

export const FEED_WORD: Record<LiveState, string> = {
  connecting: "Connecting",
  live: "Prices live",
  delayed: "Prices delayed",
  offline: "Prices offline",
  stopped: "Prices stopped",
};

export const HEALTH_WORD: Record<Health, string> = {
  ok: "Working",
  degraded: "Partly working",
  down: "Not answering",
  not_configured: "Not connected",
};
