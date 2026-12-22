/*
 * Copied from Vibe-Trading, MIT License, Copyright (c) 2026 Vibe-Trading Contributors.
 * https://github.com/HKUDS/Vibe-Trading, frontend/src/lib/tearsheet.ts
 * at commit 5dc5c03acc4b36211cf2fcf1e65fe936c71a6ade. The license is beside this file.
 *
 * Changed here: only the monthly returns and the drawdown list are kept, equity points carry no
 * drawdown field, the bar time mode is gone because our dates are plain days, and index checks are
 * added for noUncheckedIndexedAccess.
 */

export interface NormalizedEquityPoint {
  time: string;
  equity: number;
}

/** Calendar-month return; null when not computable (gap month or bad base). */
export interface MonthlyReturn {
  year: number;
  /** 1-12 */
  month: number;
  ret: number | null;
}

/** One drawdown episode detected by the running-peak algorithm. */
export interface DrawdownEpisode {
  peakTime: string;
  troughTime: string;
  recoveryTime: string | null;
  /** Negative fraction, e.g. -0.15 = -15%. */
  depth: number;
  peakToTroughDays: number | null;
  troughToRecoveryDays: number | null;
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

/**
 * Safari-safe date parse: "YYYY-MM-DD HH:MM:SS" -> "YYYY-MM-DDTHH:MM:SS".
 *
 * A bare "YYYY-MM-DD" is specified to parse as UTC midnight while every getter
 * below (`getFullYear`, `getMonth`) reads local time, so west of UTC the whole
 * series shifts back a day and each month-boundary bar lands in the previous
 * month. Daily backtests write exactly that shape — pandas drops `00:00:00`
 * when every bar is midnight — so pin date-only input to local midnight, which
 * is also how the "YYYY-MM-DD HH:MM:SS" form already parses.
 */
function parseTime(time: string): Date | null {
  const normalized = DATE_ONLY.test(time) ? `${time}T00:00:00` : time.replace(" ", "T");
  const d = new Date(normalized);
  return Number.isNaN(d.getTime()) ? null : d;
}

function calendarPeriod(time: string) {
  const date = parseTime(time);
  return date && { year: date.getFullYear(), month: date.getMonth() + 1 };
}

/**
 * Tearsheet monthly returns: group by calendar month, return =
 * lastEquityOfMonth / prevMonthLastEquity - 1. Start at pre-trade cash when
 * recorded, otherwise at the first close. Calendar months strictly between the
 * first and last populated month are emitted with ret: null when empty or when
 * the prior calendar month has no data / a non-positive base. No padding
 * before the first or after the last populated month.
 */
export function computeMonthlyReturns(
  points: NormalizedEquityPoint[],
  initialCash?: number,
): MonthlyReturn[] {
  if (points.length === 0) return [];
  const monthEnd = new Map<number, number>();
  let firstIdx: number | null = null;
  let lastIdx: number | null = null;
  let seriesBase = initialCash;
  for (const p of points) {
    const period = calendarPeriod(p.time);
    if (!period) continue;
    if (seriesBase === undefined) seriesBase = p.equity;
    const idx = period.year * 12 + period.month - 1;
    monthEnd.set(idx, p.equity);
    if (firstIdx === null || idx < firstIdx) firstIdx = idx;
    if (lastIdx === null || idx > lastIdx) lastIdx = idx;
  }
  if (firstIdx === null || lastIdx === null) return [];
  const result: MonthlyReturn[] = [];
  for (let idx = firstIdx; idx <= lastIdx; idx += 1) {
    const year = Math.floor(idx / 12);
    const month = (idx % 12) + 1;
    const endEquity = monthEnd.get(idx);
    if (endEquity === undefined) {
      result.push({ year, month, ret: null });
      continue;
    }
    const base = idx === firstIdx ? seriesBase : monthEnd.get(idx - 1);
    if (base === undefined || !Number.isFinite(base) || base <= 0 || !Number.isFinite(endEquity)) {
      result.push({ year, month, ret: null });
    } else {
      result.push({ year, month, ret: endEquity / base - 1 });
    }
  }
  return result;
}

function daySpan(fromTime: string, toTime: string): number | null {
  const from = parseTime(fromTime);
  const to = parseTime(toTime);
  if (!from || !to) return null;
  return Math.round((to.getTime() - from.getTime()) / 86_400_000);
}

/**
 * Top-N drawdown episodes via the running-peak algorithm. An episode starts at
 * the first bar below the running peak (peakTime = the peak bar's time), ends
 * when equity >= the episode's peak level (recoveryTime = that bar's time), or
 * stays open (recoveryTime = null) if the series ends mid-episode.
 * Depth = trough/peak - 1. Sorted deepest first, capped at n.
 */
export function computeTopDrawdowns(
  points: NormalizedEquityPoint[],
  n = 5,
  initialCash?: number,
): DrawdownEpisode[] {
  const first = points[0];
  if (!first || n <= 0) return [];
  const episodes: DrawdownEpisode[] = [];
  let peakEquity = initialCash ?? Number.NEGATIVE_INFINITY;
  // The first bar contains both the opening cash and the first observed close.
  let peakTime = first.time;
  let inEpisode = false;
  let epPeak = 0;
  let epPeakTime = "";
  let trough = 0;
  let troughTime = "";

  const closeEpisode = (recoveryTime: string | null) => {
    const depth = epPeak > 0 ? trough / epPeak - 1 : 0;
    episodes.push({
      peakTime: epPeakTime,
      troughTime,
      recoveryTime,
      depth,
      peakToTroughDays: daySpan(epPeakTime, troughTime),
      troughToRecoveryDays: recoveryTime ? daySpan(troughTime, recoveryTime) : null,
    });
    inEpisode = false;
  };

  for (const p of points) {
    if (p.equity > peakEquity) {
      peakEquity = p.equity;
      peakTime = p.time;
    }
    if (p.equity < peakEquity) {
      if (!inEpisode) {
        inEpisode = true;
        epPeak = peakEquity;
        epPeakTime = peakTime;
        trough = p.equity;
        troughTime = p.time;
      } else if (p.equity < trough) {
        trough = p.equity;
        troughTime = p.time;
      }
    } else if (inEpisode && p.equity >= epPeak) {
      closeEpisode(p.time);
    }
  }
  if (inEpisode) closeEpisode(null);

  episodes.sort((a, b) => a.depth - b.depth);
  return episodes.slice(0, n);
}
