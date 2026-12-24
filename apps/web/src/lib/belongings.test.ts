import { afterEach, expect, it } from "vitest";
import { create } from "zustand";
import { persist } from "zustand/middleware";

import { belongsToPerson, handOver, keptForPerson, personalKey, personOf } from "./belongings";

const useColours = create<{ colour: string }>()(
  persist(() => ({ colour: "plain" }), {
    name: "test.colours",
    storage: keptForPerson(),
  }),
);
belongsToPerson(useColours);

afterEach(() => handOver(""));

it("gives each person only what they kept, also under one name in two organisations", () => {
  handOver("default/asha");
  useColours.setState({ colour: "red" });
  handOver("beta/asha");
  expect(useColours.getState().colour).toBe("plain");
  useColours.setState({ colour: "blue" });
  handOver("default/asha");
  expect(useColours.getState().colour).toBe("red");
  handOver("beta/asha");
  expect(useColours.getState().colour).toBe("blue");
});

it("gives what was kept before the organisations to the first person of the first one", () => {
  localStorage.setItem("harness.alerts", "old");
  handOver("beta/asha");
  expect(localStorage.getItem(personalKey("harness.alerts"))).toBeNull();
  handOver("default/ravi");
  expect(localStorage.getItem(personalKey("harness.alerts"))).toBe("old");
  expect(localStorage.getItem("harness.alerts")).toBeNull();
});

it("names nobody without a sign-in", () => {
  expect(personOf(undefined)).toBe("");
  expect(personOf({ required: false, authenticated: true })).toBe("");
  expect(personOf({ required: true, authenticated: true, name: "asha" })).toBe("default/asha");
});
