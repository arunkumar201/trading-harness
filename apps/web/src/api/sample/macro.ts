import type { MacroDetail, MacroList, MacroMeta, MacroSeries } from "../types";
import { isoDate } from "./market/session";

const DAY = 86_400_000;
const META: MacroMeta = {
  source: "Sample macro series",
  notice: "All of these numbers are made up.",
  terms_url: "",
  synthetic: true,
};
const ROWS = [
  ["SMPL10Y", "Sample 10-year yield", "rates", "%", 4.1, 0.03],
  ["SMPLOIL", "Sample crude oil", "commodities", "US$ a barrel", 72, 0.9],
  ["SMPLINR", "Sample rupees for one dollar", "currency", "₹", 86, 0.12],
] as const;

/** The same wave on every run, so that nobody takes it for a market. */
const valueAt = (base: number, step: number, day: number): number =>
  Math.round((base + step * (Math.sin(day / 9) * 6 + Math.sin(day / 41) * 10)) * 100) / 100;

function pointsOf([, , , , base, step]: (typeof ROWS)[number], now: number, days: number) {
  const today = Math.floor(now / DAY);
  return Array.from({ length: days }, (_, i) => today - days + i)
    .filter((day) => ![0, 6].includes(new Date(day * DAY).getUTCDay()))
    .map((day) => ({
      date: isoDate(day),
      value: valueAt(base, step, day),
    }));
}

function seriesOf(row: (typeof ROWS)[number], now: number): MacroSeries {
  const [id, title, group, unit] = row;
  const points = pointsOf(row, now, 45);
  return {
    id,
    title,
    group,
    unit,
    every: "day",
    owner: "Made up",
    day: points.at(-1)?.date ?? null,
    value: points.at(-1)?.value ?? null,
    previous: points.at(-2)?.value ?? null,
    recent: points.slice(-30).map(({ value }) => value),
    old: false,
  };
}

export const sampleMacroList = (now: number): MacroList => ({
  series: ROWS.map((row) => seriesOf(row, now)),
  meta: META,
});

export function sampleMacroDetail(id: string, days: number, now: number): MacroDetail | null {
  const row = ROWS.find(([one]) => one === id);
  if (!row) return null;
  return {
    series: seriesOf(row, now),
    points: pointsOf(row, now, days),
    corrected: 0,
    links: [],
    meta: META,
  };
}
