import { ApiError } from "../client";
import { MOST_LAYOUTS, readLayouts, sameName } from "../layout";
import type { Layout } from "../types";
import { JsonStore } from "./storage";

/** Saved layouts, by name. */
export class SampleLayouts {
  private readonly store: JsonStore<unknown[]>;
  private items: Layout[];

  constructor(storage: Storage | null) {
    this.store = new JsonStore(storage, "harness.sample.layouts", 1, Array.isArray);
    this.items = readLayouts(this.store.load() ?? []);
  }

  list(): Layout[] {
    return structuredClone(this.items);
  }

  save(layout: Layout): Layout {
    const others = this.items.filter((item) => !sameName(item.name, layout.name));
    if (others.length >= MOST_LAYOUTS) {
      const message = `There is room for ${MOST_LAYOUTS} layouts. Delete one first.`;
      throw new ApiError("conflict", message, 409);
    }
    this.set([...others, layout].sort((a, b) => a.name.localeCompare(b.name)));
    return layout;
  }

  remove(name: string): void {
    const left = this.items.filter((item) => !sameName(item.name, name));
    if (left.length === this.items.length) {
      throw new ApiError("not_found", "There is no layout with that name.", 404);
    }
    this.set(left);
  }

  private set(items: Layout[]): void {
    this.items = items;
    this.store.save(items);
  }
}
