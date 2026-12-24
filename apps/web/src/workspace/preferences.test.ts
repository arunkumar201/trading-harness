import { beforeEach, expect, it, vi } from "vitest";

import { followOtherTabs, usePreferences, watchedIn } from "./preferences";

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

function changeElsewhere(key: string) {
  const state = { symbol: "INFY", watchlist: ["TCS", "INFY"] };
  const newValue = JSON.stringify({ state, version: 1 });
  window.dispatchEvent(new StorageEvent("storage", { key, newValue }));
}

it("takes over a watchlist changed in another tab, and nothing else", () => {
  usePreferences.setState({ symbol: "TCS", watchlist: ["TCS"] });
  const stop = followOtherTabs();
  changeElsewhere("harness.chart");
  expect(usePreferences.getState().watchlist).toEqual(["TCS"]);
  changeElsewhere("harness.preferences");
  expect(usePreferences.getState()).toMatchObject({ symbol: "TCS", watchlist: ["TCS", "INFY"] });
  // The next change here keeps the other tab's stock.
  usePreferences.getState().addToWatchlist("ITC");
  const saved = localStorage.getItem("harness.preferences") ?? "";
  expect(JSON.parse(saved)).toMatchObject({ state: { watchlist: ["TCS", "INFY", "ITC"] } });
  stop();
});

it("doesn't answer another tab whose list is the same", () => {
  usePreferences.setState({ watchlist: ["TCS"] });
  const stop = followOtherTabs();
  const listener = vi.fn();
  const unsubscribe = usePreferences.subscribe(listener);
  const newValue = JSON.stringify({ state: { watchlist: ["TCS"] }, version: 1 });
  window.dispatchEvent(new StorageEvent("storage", { key: "harness.preferences", newValue }));
  expect(listener).not.toHaveBeenCalled();
  unsubscribe();
  stop();
});

it("changes only the watchlist that shows", () => {
  usePreferences.setState({ watchlist: ["TCS"] });
  const { addList, addToWatchlist, setOpenList, renameList, removeList } =
    usePreferences.getState();
  addList("Banks");
  addToWatchlist("SBIN");
  expect(usePreferences.getState().watchlist).toEqual(["TCS"]);
  expect(watchedIn(usePreferences.getState())).toEqual(["SBIN"]);
  renameList("Banks", "Lenders");
  expect(watchedIn(usePreferences.getState())).toEqual(["SBIN"]);
  setOpenList("");
  addToWatchlist("ITC");
  expect(watchedIn(usePreferences.getState())).toEqual(["TCS", "ITC"]);
  setOpenList("Lenders");
  removeList("Lenders");
  expect(watchedIn(usePreferences.getState())).toEqual(["TCS", "ITC"]);
});
