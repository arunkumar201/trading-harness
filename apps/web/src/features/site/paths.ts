import { isAccountPath } from "@/features/account";
import { isPublicPath } from "@/features/info";
import { isOnTheWayIn, isWorkspacePath, WELCOME_PATH } from "@/lib/route";

const PAGES = [
  WELCOME_PATH,
  "/features",
  "/integrations",
  "/pricing",
  "/security",
  "/about",
  "/contact",
  "/docs",
  "/changelog",
  "/signup",
];
const GROUPS = ["/features/", "/solutions/"];

/** Screens of the app that somebody who isn't signed in is sent to the sign-in for. */
const APP_PAGES = ["/start", "/help"];

/**
 * Whether the public site answers this address. It does for its own pages, and, when nobody is signed
 * in, for the status page, the notices and an address that no screen has.
 */
export function isSitePage(path: string, isOutside: boolean): boolean {
  if (PAGES.includes(path) || GROUPS.some((group) => path.startsWith(group))) return true;
  if (!isOutside) return false;
  if (path === "/status" || isPublicPath(path)) return true;
  const isHelp = APP_PAGES.some((page) => path === page || path.startsWith(`${page}/`));
  return !(isWorkspacePath(path) || isAccountPath(path) || isHelp || isOnTheWayIn(path));
}
