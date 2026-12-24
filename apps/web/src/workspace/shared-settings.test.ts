import { expect, it } from "vitest";

import { mergeSettings, NO_SETTINGS, sameSettings, type SharedSettings } from "./shared-settings";

const lists = (...names: [string, string[]][]): SharedSettings => ({
  ...NO_SETTINGS,
  watchlists: names.map(([name, symbols]) => ({ name, symbols })),
});

it("keeps what each of two computers changed", () => {
  const base = lists(["Banks", ["SBIN"]], ["IT", ["TCS"]], ["Old", []]);
  const mine = lists(["Banks", ["SBIN", "HDFCBANK"]], ["IT", ["TCS"]], ["Old", []], ["Oil", []]);
  const theirs = lists(["Banks", ["SBIN"]], ["IT", ["TCS", "INFY"]]);
  expect(mergeSettings(base, mine, theirs).watchlists).toEqual([
    { name: "Banks", symbols: ["SBIN", "HDFCBANK"] },
    { name: "IT", symbols: ["TCS", "INFY"] },
    { name: "Oil", symbols: [] },
  ]);
});

it("deletes on one computer what was deleted on the other", () => {
  const base = lists(["Banks", ["SBIN"]]);
  expect(mergeSettings(base, NO_SETTINGS, base)).toEqual(NO_SETTINGS);
  expect(mergeSettings(base, base, NO_SETTINGS)).toEqual(NO_SETTINGS);
});

it("takes the account's columns in a new browser, and gives back the usual ones", () => {
  const theirs = { ...NO_SETTINGS, columns: { screener: ["last", "sector"], holdings: ["pnl"] } };
  expect(mergeSettings(NO_SETTINGS, NO_SETTINGS, theirs)).toEqual(theirs);
  const mine = { ...theirs, columns: { holdings: ["pnl"] } };
  expect(mergeSettings(theirs, mine, theirs)).toEqual(mine);
  expect(sameSettings(theirs, mine)).toBe(false);
});
