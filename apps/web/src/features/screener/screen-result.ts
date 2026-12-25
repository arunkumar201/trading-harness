import { flag, list, nullable, number, object, oneOf, text } from "@/api/http/decode";
import { screenerRow } from "@/api/http/market-shapes";

import { PRESET_IDS, SORT_KEYS, type PresetId, type Sort } from "./screen";

/** What the chat's `screen_stocks` found, and the filters that the words became. */
export const screenResult = object({
  filters: object({
    text,
    sector: nullable(text),
    presets: list(oneOf<PresetId>(PRESET_IDS)),
  }),
  sort: object<Sort>({ key: oneOf(SORT_KEYS), descending: flag }),
  matches: number,
  total: number,
  rows: list(screenerRow),
});
