import type { TrackRecord } from "@/api/types";
import { formatPercent, formatQuantity } from "./format";

/** A fraction as a signed return: 0.012 is +1.20% */
export const formatReturn = (fraction: number): string => formatPercent(fraction * 100);

/** A fraction as a chance or a cost: 0.56 is 56.00% */
export const formatShare = (fraction: number): string =>
  formatPercent(fraction * 100, { signed: false });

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
