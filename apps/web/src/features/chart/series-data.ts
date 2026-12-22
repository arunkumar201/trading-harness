import type {
  CandlestickData,
  HistogramData,
  LineData,
  UTCTimestamp,
  WhitespaceData,
} from "lightweight-charts";

import type { Bar, Timeframe } from "@/api/types";

import { fade, type ChartColors } from "./colors";
import { toChartTime } from "./time";

/** Turns our bars and indicator values into the points the chart library draws. */

export const chartTime = (time: number, timeframe: Timeframe): UTCTimestamp =>
  toChartTime(time, timeframe) as UTCTimestamp;

export const candlePoint = (bar: Bar, timeframe: Timeframe): CandlestickData<UTCTimestamp> => ({
  time: chartTime(bar.time, timeframe),
  open: bar.open,
  high: bar.high,
  low: bar.low,
  close: bar.close,
});

export const closePoint = (bar: Bar, timeframe: Timeframe): LineData<UTCTimestamp> => ({
  time: chartTime(bar.time, timeframe),
  value: bar.close,
});

export const volumePoint = (
  bar: Bar,
  timeframe: Timeframe,
  colors: ChartColors,
): HistogramData<UTCTimestamp> => ({
  time: chartTime(bar.time, timeframe),
  value: bar.volume,
  color: fade(bar.close >= bar.open ? colors.up : colors.down, 0.35),
});

/** A bar with no value yet keeps its place and draws nothing. */
export const valuePoint = (
  bar: Bar,
  value: number | null,
  timeframe: Timeframe,
  color?: string,
): LineData<UTCTimestamp> | WhitespaceData<UTCTimestamp> => {
  const time = chartTime(bar.time, timeframe);
  if (value === null) return { time };
  return color ? { time, value, color } : { time, value };
};
