import type { ScreenerRow } from "@/api/types";
import { compareKeys, exchangeOf, tickerOf, type IndianExchange } from "@/lib/instrument";
import type { SortBy } from "@/lib/sort-param";

/** A row with the two distances traders read, worked out once per snapshot. */
export interface ScreenerItem extends ScreenerRow {
  /** Percent above (+) or below (-) the 50 day average. */
  vs_sma_50: number | null;
  /** Percent under the highest price of 52 weeks. 0 is at the high. */
  below_high: number | null;
}

export const SORT_KEYS = [
  "symbol",
  "last",
  "change_pct",
  "volume",
  "volume_ratio",
  "delivery_pct",
  "rsi_14",
  "vs_sma_50",
  "below_high",
  "sma_50",
  "high_52w",
  "low_52w",
  "sector",
] as const;
export type SortKey = (typeof SORT_KEYS)[number];

export type Sort = SortBy<SortKey>;

export const PRESET_IDS = [
  "gainers",
  "losers",
  "oversold",
  "overbought",
  "above_sma",
  "near_high",
  "high_volume",
  "high_delivery",
] as const;
export type PresetId = (typeof PRESET_IDS)[number];

interface Preset {
  id: PresetId;
  label: string;
  /** Two presets that no stock can match together. Turning one on turns the other off. */
  opposite?: PresetId;
  /** The order that puts the strongest match first. */
  sort: Sort;
  matches: (item: ScreenerItem) => boolean;
}

/**
 * The chat finds stocks with the same filters, in `harness/screener.py`. Change both, and the cases
 * that both are tested with.
 */
export const PRESETS: readonly Preset[] = [
  {
    id: "gainers",
    label: "Gainers",
    opposite: "losers",
    sort: { key: "change_pct", descending: true },
    matches: (item) => item.change_pct > 0,
  },
  {
    id: "losers",
    label: "Losers",
    opposite: "gainers",
    sort: { key: "change_pct", descending: false },
    matches: (item) => item.change_pct < 0,
  },
  {
    id: "oversold",
    label: "RSI under 30",
    opposite: "overbought",
    sort: { key: "rsi_14", descending: false },
    matches: (item) => item.rsi_14 !== null && item.rsi_14 < 30,
  },
  {
    id: "overbought",
    label: "RSI over 70",
    opposite: "oversold",
    sort: { key: "rsi_14", descending: true },
    matches: (item) => item.rsi_14 !== null && item.rsi_14 > 70,
  },
  {
    id: "above_sma",
    label: "Above SMA 50",
    sort: { key: "vs_sma_50", descending: true },
    matches: (item) => item.vs_sma_50 !== null && item.vs_sma_50 > 0,
  },
  {
    id: "near_high",
    label: "Near 52w high",
    sort: { key: "below_high", descending: false },
    matches: (item) => item.below_high !== null && item.below_high <= 5,
  },
  {
    id: "high_volume",
    label: "Volume over 1.5x usual",
    sort: { key: "volume_ratio", descending: true },
    matches: (item) => item.volume_ratio !== null && item.volume_ratio > 1.5,
  },
  {
    id: "high_delivery",
    label: "Delivery over 60%",
    sort: { key: "delivery_pct", descending: true },
    matches: (item) => item.delivery_pct !== null && item.delivery_pct > 60,
  },
];

export interface Filters {
  /** Null shows both exchanges, so most companies twice. */
  exchange: IndianExchange | null;
  text: string;
  sector: string | null;
  presets: readonly PresetId[];
}

export const NO_FILTERS: Filters = { exchange: "NSE", text: "", sector: null, presets: [] };

export function toItem(row: ScreenerRow): ScreenerItem {
  return {
    ...row,
    vs_sma_50: row.sma_50 ? (row.last / row.sma_50 - 1) * 100 : null,
    below_high:
      row.high_52w > 0 ? Math.max(0, ((row.high_52w - row.last) / row.high_52w) * 100) : null,
  };
}

export function togglePreset(active: readonly PresetId[], id: PresetId): PresetId[] {
  if (active.includes(id)) return active.filter((other) => other !== id);
  const opposite = PRESETS.find((preset) => preset.id === id)?.opposite;
  return [...active.filter((other) => other !== opposite), id];
}

/** The stocks a search starts from. */
export const listedOn = (items: readonly ScreenerItem[], exchange: IndianExchange | null) =>
  exchange ? items.filter(({ symbol }) => exchangeOf(symbol) === exchange) : items;

export function filterItems(items: readonly ScreenerItem[], filters: Filters): ScreenerItem[] {
  const text = filters.text.trim().toLowerCase();
  const presets = PRESETS.filter((preset) => filters.presets.includes(preset.id));
  return listedOn(items, filters.exchange).filter(
    (item) =>
      (!text ||
        tickerOf(item.symbol).toLowerCase().includes(text) ||
        item.name.toLowerCase().includes(text)) &&
      (filters.sector === null || item.sector === filters.sector) &&
      presets.every((preset) => preset.matches(item)),
  );
}

/** Rows with no value go last in both directions, and ties go from A to Z. */
export function sortItems(items: readonly ScreenerItem[], { key, descending }: Sort) {
  const direction = descending ? -1 : 1;
  return items.toSorted((a, b) => {
    const left = a[key];
    const right = b[key];
    if (typeof left === "string" || typeof right === "string") {
      const order = key === "symbol" ? 0 : String(left).localeCompare(String(right));
      return (
        direction * order || (key === "symbol" ? direction : 1) * compareKeys(a.symbol, b.symbol)
      );
    }
    if (left === null || right === null) {
      if (left !== right) return left === null ? 1 : -1;
    } else if (left !== right) {
      return direction * (left - right);
    }
    return compareKeys(a.symbol, b.symbol);
  });
}
