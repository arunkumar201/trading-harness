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

export const WORKSPACE_PATH = "/workspace";
export const WELCOME_PATH = "/welcome";

export const isWorkspacePath = (path: string): boolean =>
  path === "/" || path === WORKSPACE_PATH || path.startsWith(`${WORKSPACE_PATH}/`);

/** The workspace's own address holds its view: the stock, the tabs and the filters. */
let workspace: string = WORKSPACE_PATH;
export const backToWorkspace = (): void => navigate(workspace);

export function navigate(to: string, { replace = false }: { replace?: boolean } = {}): void {
  if (isWorkspacePath(location.pathname)) {
    workspace = `${location.pathname}${location.search}`;
  }
  // The next person to sign in starts with a view of their own.
  if (isOnTheWayIn(to.split("?")[0] ?? "")) workspace = WORKSPACE_PATH;
  if (replace) history.replaceState(history.state, "", to);
  else history.pushState(null, "", to);
  window.dispatchEvent(new Event(CHANGED));
}

/** Screens that only show on the way in. Nobody goes back to one. */
const ON_THE_WAY_IN = ["/sign-in", "/setup"];
export const isOnTheWayIn = (path: string): boolean =>
  ON_THE_WAY_IN.includes(path) ||
  path === JOIN_PATH ||
  organisationIn(path) !== null ||
  isForgot(path) ||
  companyReturn(path) !== null;

/** Opened with an invitation link. Its secret stands after the `#`, which no browser sends. */
export const JOIN_PATH = "/join";
export const joinAddress = (secret: string): string => `${location.origin}${JOIN_PATH}#${secret}`;

/** Each organisation signs in at an address of its own, `/o/<slug>`. */
export const organisationIn = (path: string): string | null =>
  /^\/o\/([a-z0-9-]{1,32})\/?$/.exec(path)?.[1] ?? null;
export const isSignIn = (path: string): boolean =>
  path === "/sign-in" || organisationIn(path) !== null;

/** For a forgotten password: `/forgot`, or `/o/<slug>/forgot`. */
export const isForgot = (path: string): boolean =>
  path === "/forgot" || (path.endsWith("/forgot") && organisationIn(path.slice(0, -7)) !== null);
export const forgotPath = (organisation: string | null): string =>
  organisation ? `/o/${organisation}/forgot` : "/forgot";
/** Whose it is, from either of the two. */
export const forgotOrganisation = (path: string): string | null =>
  organisationIn(path.slice(0, -"/forgot".length));

/** The company's sign-in sends the browser back to `/o/<slug>/company`. */
export const companyReturn = (path: string): string | null =>
  path.endsWith("/company") ? organisationIn(path.slice(0, -"/company".length)) : null;

const FIRST_ORGANISATION = "default";
/** Where an organisation signs in. */
export const signInOf = (slug: string | null): string =>
  slug === null || slug === FIRST_ORGANISATION ? "/sign-in" : `/o/${slug}`;

const AFTER_COMPANY = "harness.after-company";

/** To the company's sign-in, which is another site, and later back to this page. */
export function leaveFor(url: string): void {
  try {
    const here = location.pathname + location.search;
    sessionStorage.setItem(AFTER_COMPANY, isOnTheWayIn(location.pathname) ? nextPlace() : here);
  } catch {
    // They then come back to the start.
  }
  location.assign(url);
}

/** Where they were before `leaveFor`. */
export function placeBefore(): string {
  try {
    const place = sessionStorage.getItem(AFTER_COMPANY) ?? "/";
    sessionStorage.removeItem(AFTER_COMPANY);
    return nextPlace(`?${new URLSearchParams({ next: place })}`);
  } catch {
    return "/";
  }
}

const LAST_ORGANISATION = "harness.organisation";

/** So that a session that ends leads back to the sign-in of the same organisation. */
export function rememberOrganisation(slug: string): void {
  try {
    if (slug === FIRST_ORGANISATION) localStorage.removeItem(LAST_ORGANISATION);
    else localStorage.setItem(LAST_ORGANISATION, slug);
  } catch {
    // The person then needs the full address again.
  }
}

/** The sign-in of the organisation that this browser was last used for. */
export function signInPath(): string {
  try {
    const address = `/o/${localStorage.getItem(LAST_ORGANISATION) ?? ""}`;
    return organisationIn(address) ? address : "/sign-in";
  } catch {
    return "/sign-in";
  }
}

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
  onTheWay(signInPath(), new URLSearchParams(reason && { reason }));

/** The question to make the first admin. */
export const setupAddress = (): string => onTheWay("/setup");
