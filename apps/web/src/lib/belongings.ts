/**
 * What this browser keeps for a person: alerts, drawings, settings, and the chat of this tab. Several
 * people may use one computer, also from different organisations, so each has keys of their own.
 *
 * Without a sign-in there is only one person, and the keys have no addition. Data under such a key from
 * before the organisations goes to the first person of the first organisation who signs in here.
 */

import { useSyncExternalStore } from "react";
import { createJSONStorage, type StateStorage } from "zustand/middleware";

import type { Session } from "@/api/types";

const FIRST_ORGANISATION = "default";

let person = "";
let switching = false;

/** Names a person across all organisations. Empty without a sign-in. */
export function personOf(session: Session | undefined): string {
  if (!session?.authenticated || !session.required) return "";
  // A backend from before the organisations sends none. There is one, then.
  return `${session.organisation?.slug ?? FIRST_ORGANISATION}/${session.name ?? ""}`;
}

export const personalKey = (key: string): string => (person ? `${key}@${person}` : key);

/** Deletes all of it, for someone who closed their account. What others keep here stays. */
export function forgetPerson(): void {
  const mine = personalKey("");
  if (!mine) return;
  for (const storage of [() => localStorage, () => sessionStorage]) {
    try {
      const kept = storage();
      for (const key of Object.keys(kept)) if (key.endsWith(mine)) kept.removeItem(key);
    } catch {
      // The browser keeps nothing for this page.
    }
  }
}

/** Storage for `persist` under the key of whoever is signed in. */
function personalStorage(storage: () => Storage): StateStorage {
  return {
    getItem: (key) => storage().getItem(personalKey(key)),
    setItem: (key, value) => {
      if (!switching) storage().setItem(personalKey(key), value);
    },
    removeItem: (key) => storage().removeItem(personalKey(key)),
  };
}

/** For good, in this browser. */
export const keptForPerson = <T>() =>
  createJSONStorage<T>(() => personalStorage(() => localStorage));
/** Until this tab closes. */
export const keptForTab = <T>() =>
  createJSONStorage<T>(() => personalStorage(() => sessionStorage));

interface Kept {
  forget: () => void;
  load: () => void;
}
const stores: Kept[] = [];

interface PersistedStore<T> {
  getInitialState: () => T;
  setState: (state: T, replace: true) => void;
  persist: { rehydrate: () => Promise<void> | void };
}

/** Makes a store change hands when someone else signs in. Give it one of the storages above. */
export function belongsToPerson<T>(store: PersistedStore<T>): void {
  stores.push({
    forget: () => store.setState(store.getInitialState(), true),
    load: () => void store.persist.rehydrate(),
  });
}

const TAKEN_OVER = [
  "harness.alerts",
  "harness.drawings",
  "harness.chart",
  "harness.preferences",
  "harness.news",
];

function takeOver(): void {
  try {
    for (const key of TAKEN_OVER) {
      const old = localStorage.getItem(key);
      if (old === null) continue;
      if (localStorage.getItem(personalKey(key)) === null) {
        localStorage.setItem(personalKey(key), old);
      }
      localStorage.removeItem(key);
    }
  } catch {
    // Without storage there is nothing to take over.
  }
}

const watchers = new Set<() => void>();
const watch = (watcher: () => void): (() => void) => {
  watchers.add(watcher);
  return () => watchers.delete(watcher);
};
/** Whose belongings the stores hold now. */
export const useHolder = (): string => useSyncExternalStore(watch, () => person);

/** From here on the stores hold what `next` kept. Call it before any screen of theirs shows. */
export function handOver(next: string): void {
  if (next === person) return;
  person = next;
  if (next.startsWith(`${FIRST_ORGANISATION}/`)) takeOver();
  // Emptied first and without saving, or a person with nothing kept would get the last one's.
  switching = true;
  try {
    for (const { forget } of stores) forget();
  } finally {
    switching = false;
  }
  for (const { load } of stores) load();
  for (const watcher of watchers) watcher();
}
