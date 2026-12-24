import { expect, it } from "vitest";

import { planWatchlist } from "./watchlist-plan";

const STARTING = ["TCS", "INFY"];
const plan = (change: Partial<Parameters<typeof planWatchlist>[0]>) =>
  planWatchlist({
    mine: STARTING,
    saved: null,
    person: "asha",
    theirs: null,
    symbols: ["TCS", "INFY", "ITC", "SBIN", "LT"],
    starting: STARTING,
    ...change,
  });
const saved = (...symbols: string[]) => ({ owner: "asha", symbols });

it("carries a list that this browser already had over to the account", () => {
  expect(plan({ mine: ["ITC"] })).toMatchObject({ show: ["ITC"], push: true });
});

it("doesn't save a list that nobody chose, nor add it to a chosen one", () => {
  expect(plan({})).toMatchObject({ show: STARTING, push: false });
  expect(plan({ theirs: ["ITC"] })).toMatchObject({ show: ["ITC"], push: false });
});

it("adds a second browser's old list to the account's", () => {
  expect(plan({ mine: ["LT", "ITC"], theirs: ["ITC"] })).toEqual({
    show: ["ITC", "LT"],
    base: ["ITC"],
    push: true,
  });
});

it("takes over what another computer changed", () => {
  const same = plan({ mine: ["ITC"], saved: saved("ITC"), theirs: ["ITC", "LT"] });
  expect(same).toMatchObject({ show: ["ITC", "LT"], push: false });
  const emptied = plan({ mine: ["ITC"], saved: saved("ITC"), theirs: [] });
  expect(emptied).toMatchObject({ show: [], push: false });
});

it("keeps the changes of both computers", () => {
  const both = plan({
    mine: ["TCS", "LT"],
    saved: saved("TCS", "ITC"),
    theirs: ["SBIN", "TCS", "ITC"],
  });
  expect(both).toMatchObject({ show: ["SBIN", "TCS", "LT"], push: true });
});

it("never gives one person the list of another who used this browser", () => {
  const other = { owner: "ravi", symbols: ["ITC"] };
  expect(plan({ mine: ["ITC", "LT"], saved: other })).toMatchObject({
    show: STARTING,
    push: false,
  });
  expect(plan({ mine: ["ITC", "LT"], saved: other, theirs: ["SBIN"] })).toMatchObject({
    show: ["SBIN"],
    push: false,
  });
});

it("leaves a list for another market alone until this person changes theirs", () => {
  const first = plan({ mine: ["OTHER"], saved: saved("OTHER"), theirs: ["OTHER"] });
  expect(first).toMatchObject({ show: STARTING, push: false });
  const changed = plan({
    mine: [...STARTING, "LT"],
    saved: saved(...first.base),
    theirs: ["OTHER"],
  });
  expect(changed).toMatchObject({ show: [...STARTING, "LT"], push: true });
});
