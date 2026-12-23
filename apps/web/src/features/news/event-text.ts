import type { EventImpact, Health, WorldEvent } from "@/api/types";

/** Titles come from news feeds, so anyone can write them. Everything here treats them as text. */

export const CATEGORY_LABELS: Record<WorldEvent["category"], string> = {
  news: "News",
  economic: "Economy",
  conflict: "Conflict",
  disaster: "Disaster",
  cyber: "Cyber",
  other: "Other",
};

export const SEVERITY_LABELS: Record<WorldEvent["severity"], string> = {
  high: "High",
  medium: "Medium",
  low: "Low",
  unknown: "Not rated",
};

/** What the news may mean for the stock. Words, because colour is never the only sign. */
export const DIRECTION_LABELS: Record<EventImpact["direction"], string> = {
  up: "Positive",
  down: "Negative",
  unclear: "Direction unclear",
};

export const STRENGTH_LABELS: Record<EventImpact["strength"], string> = {
  high: "strong link",
  medium: "medium link",
  low: "weak link",
};

export const HEALTH_LABELS: Record<Health, string> = {
  ok: "Working",
  degraded: "Working in part",
  down: "Down",
  not_configured: "Not connected",
};

/** The address when it is a plain https link, otherwise null. */
export function safeUrl(url: string | null): string | null {
  if (!url || !URL.canParse(url)) return null;
  const parsed = new URL(url);
  return parsed.protocol === "https:" ? parsed.href : null;
}

const MAX_TITLE = 200;

/** One line of at most 200 characters that can't close the quotes it is put in. */
export function quotable(title: string): string {
  const line = title
    // Marks that reverse the reading direction can hide what a line really says.
    .replace(/[\u202A-\u202E\u2066-\u2069]/gu, "")
    .replace(/[\p{Cc}\s]+/gu, " ")
    .replace(/["“”]/gu, "'")
    .trim();
  const letters = [...line];
  if (letters.length <= MAX_TITLE) return line;
  return `${letters
    .slice(0, MAX_TITLE - 1)
    .join("")
    .trimEnd()}…`;
}

export function chatQuestion(title: string): string {
  return `Which Indian stocks or sectors could this headline affect, and why? The headline, quoted from a news feed: "${quotable(title)}"`;
}
