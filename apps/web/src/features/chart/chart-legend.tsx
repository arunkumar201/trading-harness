import { useStore } from "zustand";
import type { StoreApi } from "zustand/vanilla";

import {
  formatCompact,
  formatPercent,
  formatPrice,
  formatSignedPrice,
  toneClass,
} from "@/lib/format";
import { cn } from "@/lib/utils";

import type { BarReading } from "./chart-engine";
import { useChartSettings, type IndicatorId } from "./settings";
import type { StudyKey } from "./studies";

export interface LegendState {
  reading: BarReading | null;
}

interface Entry {
  indicator: IndicatorId;
  key: StudyKey;
  label: string;
  /** Matches the colour of the line on the chart. */
  color: string;
}

/** More would cover the candles. Orders has them all. */
const MOST_NOTES = 3;

const ENTRIES: readonly Entry[] = [
  { indicator: "sma20", key: "sma20", label: "SMA 20", color: "var(--chart-ma-fast)" },
  { indicator: "sma50", key: "sma50", label: "SMA 50", color: "var(--chart-ma-slow)" },
  { indicator: "ema200", key: "ema200", label: "EMA 200", color: "var(--chart-ma-long)" },
  { indicator: "rsi", key: "rsi14", label: "RSI 14", color: "var(--chart-ma-long)" },
  { indicator: "macd", key: "macd", label: "MACD", color: "var(--chart-ma-slow)" },
  { indicator: "macd", key: "signal", label: "Signal", color: "var(--chart-ma-fast)" },
  { indicator: "macd", key: "histogram", label: "Hist", color: "var(--muted-foreground)" },
];

/** More would cover the candles. The news panel has them all. */
const NEWS_SHOWN = 3;

/** Values of the bar under the pointer. The only part of the panel that redraws as it moves. */
export function ChartLegend({
  store,
  notes,
  hasVolume,
}: {
  store: StoreApi<LegendState>;
  /** What the paper account has in this stock. */
  notes: readonly string[];
  /** False for an index, which nobody trades. */
  hasVolume: boolean;
}) {
  const reading = useStore(store, (state) => state.reading);
  const indicators = useChartSettings((state) => state.indicators);
  if (!reading) return null;

  const { bar, previousClose, values } = reading;
  const news = [...new Set(reading.news)]; // two sources may have the same title
  const change = previousClose === null ? null : bar.close - previousClose;
  const percent = change !== null && previousClose ? (change / previousClose) * 100 : null;

  return (
    <div
      data-testid="chart-legend"
      className="pointer-events-none absolute top-1 left-2 z-10 max-w-[calc(100%-5.5rem)] text-2xs"
    >
      <div className="flex w-fit flex-wrap gap-x-2 bg-card/80">
        <Value label="O" value={formatPrice(bar.open)} />
        <Value label="H" value={formatPrice(bar.high)} />
        <Value label="L" value={formatPrice(bar.low)} />
        <Value label="C" value={formatPrice(bar.close)} />
        <span className={toneClass(change)}>
          {formatSignedPrice(change)} ({formatPercent(percent)})
        </span>
        {indicators.volume && hasVolume && <Value label="Vol" value={formatCompact(bar.volume)} />}
      </div>
      <div className="flex w-fit flex-wrap gap-x-2.5 bg-card/80">
        {ENTRIES.filter((entry) => indicators[entry.indicator]).map(({ key, label, color }) => (
          <Value key={key} label={label} value={formatPrice(values[key])} color={color} />
        ))}
      </div>
      {news.slice(0, NEWS_SHOWN).map((title) => (
        <div key={title} className="w-fit max-w-full truncate bg-card/80">
          <span className="text-muted-foreground">News</span> <bdi>{title}</bdi>
        </div>
      ))}
      {news.length > NEWS_SHOWN && (
        <div className="w-fit bg-card/80 text-muted-foreground">
          and {news.length - NEWS_SHOWN} more
        </div>
      )}
      {notes.length > 0 && (
        <ul aria-label="Paper account" className="flex w-fit flex-wrap gap-x-2.5 bg-card/80">
          {notes.slice(0, MOST_NOTES).map((note, index) => (
            // Two orders can read the same, and none of these has a state of its own.
            // oxlint-disable-next-line react/no-array-index-key
            <li key={index}>{note}</li>
          ))}
          {notes.length > MOST_NOTES && <li>and {notes.length - MOST_NOTES} more</li>}
        </ul>
      )}
    </div>
  );
}

function Value({ label, value, color }: { label: string; value: string; color?: string }) {
  return (
    <span className="flex gap-1 whitespace-nowrap">
      <span className={cn(!color && "text-muted-foreground")} style={color ? { color } : undefined}>
        {label}
      </span>{" "}
      {value}
    </span>
  );
}
