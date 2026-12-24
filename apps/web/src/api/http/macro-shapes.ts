import type { MacroDetail, MacroList, MacroMeta, MacroSeries } from "../types";
import { flag, list, nullable, number, object, oneOf, text } from "./decode";

const series = object<MacroSeries>({
  id: text,
  title: text,
  group: oneOf(["rates", "commodities", "currency", "inflation", "india"] as const),
  unit: text,
  every: oneOf(["day", "month"] as const),
  owner: text,
  day: nullable(text),
  value: nullable(number),
  previous: nullable(number),
  recent: list(number),
  old: flag,
});

const meta = object<MacroMeta>({ source: text, notice: text, terms_url: text, synthetic: flag });

export const macroList = object<MacroList>({ series: list(series), meta });

export const macroDetail = object<MacroDetail>({
  series,
  points: list(object({ date: text, value: number })),
  corrected: number,
  links: list(
    object({
      symbol: nullable(text),
      sector: nullable(text),
      when_up: oneOf(["up", "down", "unclear"] as const),
      strength: text,
      reason: text,
      source_url: text,
    }),
  ),
  meta,
});
