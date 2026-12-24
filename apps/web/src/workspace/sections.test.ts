import { expect, it } from "vitest";

import {
  DEFAULT_ARRANGEMENT,
  hiddenSections,
  hideExactly,
  hideSection,
  moveSection,
  placeSection,
  readArrangement,
  shiftSection,
  showSection,
} from "./sections";

it("hides a section and shows it again in its place", () => {
  const without = hideSection(DEFAULT_ARRANGEMENT, "markets");
  expect(without.left).toEqual(["movers"]);
  expect(hiddenSections(without)).toEqual(["markets"]);
  expect(showSection(without, "markets")).toEqual(DEFAULT_ARRANGEMENT);
  expect(showSection(DEFAULT_ARRANGEMENT, "markets")).toBe(DEFAULT_ARRANGEMENT);
});

it("moves a section in its column and to another one", () => {
  expect(shiftSection(DEFAULT_ARRANGEMENT, "chart", 1).centre).toEqual(["dock", "chart"]);
  expect(shiftSection(DEFAULT_ARRANGEMENT, "chart", -1)).toBe(DEFAULT_ARRANGEMENT);
  expect(moveSection(DEFAULT_ARRANGEMENT, "ai", "left")).toMatchObject({
    left: ["markets", "movers", "ai"],
    right: ["trade"],
  });
  // The market summary is as wide as the window.
  expect(moveSection(DEFAULT_ARRANGEMENT, "strip", "left")).toBe(DEFAULT_ARRANGEMENT);
});

it("puts a dragged section before another one or at the end of a column", () => {
  expect(placeSection(DEFAULT_ARRANGEMENT, "trade", "left", "movers")).toMatchObject({
    left: ["markets", "trade", "movers"],
    right: ["ai"],
  });
  expect(placeSection(DEFAULT_ARRANGEMENT, "markets", "left").left).toEqual(["movers", "markets"]);
  expect(placeSection(DEFAULT_ARRANGEMENT, "ai", "right", "ai")).toBe(DEFAULT_ARRANGEMENT);
});

it("hides exactly the sections of an address, and changes nothing when they are hidden", () => {
  const first = hideExactly(DEFAULT_ARRANGEMENT, ["movers", "ai"]);
  expect(hiddenSections(first)).toEqual(["movers", "ai"]);
  expect(hideExactly(first, ["movers", "ai"])).toBe(first);
  expect(hiddenSections(hideExactly(first, ["strip"]))).toEqual(["strip"]);
});

it("reads what was kept, and drops what makes no sense", () => {
  expect(
    readArrangement({ top: ["strip", "chart"], left: ["ai", "ai", "heatmap"], centre: "x" }),
  ).toEqual({ top: ["strip"], left: ["ai"], centre: [], right: [] });
  for (const wrong of [null, "left", {}, { places: [] }]) expect(readArrangement(wrong)).toBeNull();
});
