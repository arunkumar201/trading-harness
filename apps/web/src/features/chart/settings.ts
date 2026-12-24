import { create } from "zustand";
import { persist } from "zustand/middleware";

import { belongsToPerson, keptForPerson } from "@/lib/belongings";

export const INDICATORS = [
  { id: "sma20", label: "SMA 20" },
  { id: "sma50", label: "SMA 50" },
  { id: "ema200", label: "EMA 200" },
  { id: "volume", label: "Volume" },
  { id: "rsi", label: "RSI 14" },
  { id: "macd", label: "MACD 12/26/9" },
] as const;

export type IndicatorId = (typeof INDICATORS)[number]["id"];
export type IndicatorSettings = Record<IndicatorId, boolean>;
export type ChartStyle = "candles" | "line";

interface ChartSettings {
  style: ChartStyle;
  indicators: IndicatorSettings;
  setStyle: (style: ChartStyle) => void;
  setIndicator: (id: IndicatorId, on: boolean) => void;
}

const DEFAULTS: IndicatorSettings = {
  sma20: true,
  sma50: true,
  ema200: false,
  volume: true,
  rsi: true,
  macd: false,
};

/** How this person likes the chart to look, kept in this browser. */
export const useChartSettings = create<ChartSettings>()(
  persist(
    (set) => ({
      style: "candles",
      indicators: DEFAULTS,
      setStyle: (style) => set({ style }),
      setIndicator: (id, on) =>
        set(({ indicators }) => ({ indicators: { ...indicators, [id]: on } })),
    }),
    {
      name: "harness.chart",
      storage: keptForPerson(),
      version: 1,
      // An indicator added in a later release starts at its default instead of undefined.
      merge: (saved, current) => {
        const kept = saved as Partial<ChartSettings> | undefined;
        return {
          ...current,
          ...kept,
          indicators: { ...current.indicators, ...kept?.indicators },
        };
      },
    },
  ),
);
belongsToPerson(useChartSettings);
