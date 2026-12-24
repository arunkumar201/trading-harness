/**
 * The page address, for the few screens that have one of their own. The backend and nginx answer every
 * path with the same page, so a link to a screen can be opened directly.
 */

import { useSyncExternalStore } from "react";

const CHANGED = "harness:route";

const subscribe = (listener: () => void): (() => void) => {
  window.addEventListener("popstate", listener);
  window.addEventListener(CHANGED, listener);
  return () => {
    window.removeEventListener("popstate", listener);
    window.removeEventListener(CHANGED, listener);
  };
};

export const usePath = (): string => useSyncExternalStore(subscribe, () => location.pathname);

/** The workspace's own address holds its view: the stock, the tabs and the filters. */
let workspace = "/";
export const backToWorkspace = (): void => navigate(workspace);

export function navigate(to: string, { replace = false }: { replace?: boolean } = {}): void {
  if (location.pathname === "/") workspace = `/${location.search}`;
  // The next person to sign in starts with a view of their own.
  if (isOnTheWayIn(to.split("?")[0] ?? "")) workspace = "/";
  if (replace) history.replaceState(history.state, "", to);
  else history.pushState(null, "", to);
  window.dispatchEvent(new Event(CHANGED));
}

/** Screens that only show on the way in. Nobody goes back to one. */
const ON_THE_WAY_IN = ["/sign-in", "/setup"];
export const isOnTheWayIn = (path: string): boolean => ON_THE_WAY_IN.includes(path);

/** Where to go after a sign-in. An address on another site, however it is written, counts as none. */
export function nextPlace(search: string = location.search): string {
  const asked = new URLSearchParams(search).get("next");
  if (!asked?.startsWith("/")) return "/";
  try {
    const url = new URL(asked, location.origin);
    if (url.origin !== location.origin || isOnTheWayIn(url.pathname)) return "/";
    return url.pathname + url.search;
  } catch {
    return "/";
  }
}

export type SignInReason = "ended" | "signed-out" | "closed";

/** A screen on the way in, with the way back to the current page. */
function onTheWay(to: string, query = new URLSearchParams()): string {
  const here = isOnTheWayIn(location.pathname) ? nextPlace() : location.pathname + location.search;
  if (query.get("reason") !== "signed-out" && here !== "/") query.set("next", here);
  return query.size ? `${to}?${query}` : to;
}

export const signInAddress = (reason?: SignInReason): string =>
  onTheWay("/sign-in", new URLSearchParams(reason && { reason }));

/** The question to make the first admin. */
export const setupAddress = (): string => onTheWay("/setup");
