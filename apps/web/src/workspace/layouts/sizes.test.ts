import type { GroupImperativeHandle } from "react-resizable-panels";
import { afterEach, expect, it, vi } from "vitest";

import { applySizes, groupRef, readSizes, type SizeGroup, type Sizes } from "./sizes";

const mounted: SizeGroup[] = [];

/** jsdom gives every panel no size, so the group itself is stood in for. */
function mount(group: SizeGroup, layout: Sizes) {
  const handle = { getLayout: () => layout, setLayout: vi.fn((next: Sizes) => next) };
  groupRef(group)(handle satisfies GroupImperativeHandle);
  mounted.push(group);
  return handle;
}

afterEach(() => {
  for (const group of mounted.splice(0)) groupRef(group)(null);
});

it("reads the groups on screen, and none that is not laid out or gone", () => {
  mount("columns", { left: 19, centre: 58, right: 23 });
  mount("centre", {});
  expect(readSizes()).toEqual({ columns: { left: 19, centre: 58, right: 23 } });
  groupRef("columns")(null);
  expect(readSizes()).toEqual({});
});

it("sizes the groups that have the same parts and leaves the others alone", () => {
  const centre = mount("centre", { chart: 66, dock: 34 });
  const columns = mount("columns", { left: 19, centre: 58, right: 23 });
  const right = mount("right", {});
  applySizes({
    centre: { chart: 40, dock: 60 },
    columns: { left: 50, middle: 50 },
    right: { trade: 50, chat: 50 },
    extra: { a: 100 },
  });
  expect(centre.setLayout).toHaveBeenCalledExactlyOnceWith({ chart: 40, dock: 60 });
  expect(columns.setLayout).not.toHaveBeenCalled();
  expect(right.setLayout).not.toHaveBeenCalled();
});
