import type { GroupImperativeHandle } from "react-resizable-panels";

import type { Column } from "../sections";

/** The groups of the wide window that a person can resize. */
export type SizeGroup = "columns" | Column;
/** How much of a group each of its parts takes, in percent. */
export type Sizes = Record<string, number>;

const groups = new Map<string, GroupImperativeHandle>();

const keep = (group: SizeGroup) => (handle: GroupImperativeHandle | null) => {
  if (handle) groups.set(group, handle);
  else groups.delete(group);
};
const REFS = {
  columns: keep("columns"),
  left: keep("left"),
  centre: keep("centre"),
  right: keep("right"),
};

export const groupRef = (group: SizeGroup) => REFS[group];

/** Empty on a phone, which has nothing to resize. A group that is not laid out yet has no sizes. */
export const readSizes = (): Record<string, Sizes> =>
  Object.fromEntries(
    [...groups]
      .map(([group, handle]): [string, Sizes] => [group, handle.getLayout()])
      .filter(([, sizes]) => Object.keys(sizes).length),
  );

const sameParts = (a: Sizes, b: Sizes) =>
  Object.keys(a).length === Object.keys(b).length && Object.keys(a).every((part) => part in b);

/** Resizes the groups on screen. A group that is made of other parts now keeps its sizes. */
export function applySizes(sizes: Record<string, Sizes>): void {
  for (const [group, handle] of groups) {
    const wanted = sizes[group];
    if (wanted && sameParts(wanted, handle.getLayout())) handle.setLayout(wanted);
  }
}
