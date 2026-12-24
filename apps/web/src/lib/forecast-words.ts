import type { TrackRecord } from "@/api/types";
import { formatPercent, formatQuantity } from "./format";

/** A fraction as a signed return: 0.012 is +1.20% */
export const formatReturn = (fraction: number): string => formatPercent(fraction * 100);

/** A fraction as a chance or a cost: 0.56 is 56.00% */
export const formatShare = (fraction: number): string =>
  formatPercent(fraction * 100, { signed: false });

/** A chance the way a person should read it: 0.573 is 57%. The models are not more exact than that. */
export const formatChance = (fraction: number): string => `${Math.round(fraction * 100)}%`;

/** "1 session", "5 sessions" */
export const sessionsText = (count: number): string =>
  `${count} ${count === 1 ? "session" : "sessions"}`;

/** The track record in one line, to stand right under a chance. */
export function shortRecord(record: TrackRecord): string {
  const { finished, right_share, gain_share, needed, enough } = record;
  if (!enough || right_share === null || gain_share === null) {
    return `Too few results to judge: ${formatQuantity(finished)} of the ${formatQuantity(needed)} it takes.`;
  }
  return `Right ${formatChance(right_share)} of ${formatQuantity(finished)}. A gain followed ${formatChance(gain_share)} of the time anyway.`;
}

/** How often a gain followed when the model gave a chance like this one. Null when nobody can say. */
export function pastOfChance(record: TrackRecord, probability: number): string | null {
  if (!record.enough) return null;
  // The last group holds a chance of exactly 1 as well.
  const group = record.calibration.find(
    ({ low, high }) => probability >= low && (probability < high || high === 1),
  );
  if (!group) return null;
  const { low, high, gain_share, forecasts } = group;
  return `When it said ${chanceRange(low, high)}, a gain followed ${formatChance(gain_share)} of ${formatQuantity(forecasts)} times.`;
}

/** 0.6 to 0.7 is "60 to 70%" */
export const chanceRange = (low: number, high: number): string =>
  `${Math.round(low * 100)} to ${formatChance(high)}`;

/** How often a model was right, in words that never sound surer than the numbers. */
export function recordText({
  finished,
  right,
  right_share,
  gain_share,
  sessions,
  needed,
  enough,
}: TrackRecord): string {
  if (!finished || right_share === null || gain_share === null) {
    return "The track record is too short: none of this model's forecasts is finished yet.";
  }
  const counts = `${formatQuantity(right)} of its ${formatQuantity(finished)} finished forecasts were right`;
  if (!enough) return `The track record is too short: ${counts}, and it takes ${needed} to judge.`;
  return `${counts} (${formatShare(right_share)}), on ${sessions} different ${sessions === 1 ? "day" : "days"}. A gain followed ${formatShare(gain_share)} of them all.`;
}
