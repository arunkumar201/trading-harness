import { beforeEach, expect, it } from "vitest";

import { usePreferences } from "./preferences";

beforeEach(() => usePreferences.setState(usePreferences.getInitialState(), true));

it("starts again with stocks the market has when it knows none of the saved ones", () => {
  usePreferences.getState().fitToMarket(["ZEL", "NIM"]);
  expect(usePreferences.getState()).toMatchObject({ symbol: "ZEL", watchlist: ["ZEL", "NIM"] });
});

it("keeps the person's list when the market knows part of it", () => {
  usePreferences.setState({ symbol: "GONE", watchlist: ["GONE", "TCS"] });
  usePreferences.getState().fitToMarket(["ABC", "TCS"]);
  expect(usePreferences.getState()).toMatchObject({ symbol: "TCS", watchlist: ["GONE", "TCS"] });
});

it("keeps an empty list empty", () => {
  usePreferences.setState({ watchlist: [] });
  usePreferences.getState().fitToMarket(["ABC"]);
  expect(usePreferences.getState().watchlist).toEqual([]);
});
