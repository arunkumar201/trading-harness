import { useSession } from "./queries";
import { ROLES, type Role } from "./types";

/**
 * Why this person may not do something, in words to show beside it, or null when they may.
 *
 * It only keeps the screen honest: the backend checks every call itself. So when the role is not
 * known, as with the sample or an older backend, nothing is held back here.
 */
export function useRefusal(needed: Role, what: string): string | null {
  const role = useSession().data?.role;
  if (!role || ROLES.indexOf(role) >= ROLES.indexOf(needed)) return null;
  return `${what} needs ${withArticle(needed)}. You are signed in as ${withArticle(role)}.`;
}

/** Unlike `useRefusal` this needs a known role: the admin screen has nothing to show without one. */
export const useIsAdmin = (): boolean => useSession().data?.role === "admin";

/** Runs the server. What is the same for every customer, such as the integrations, is theirs alone. */
export const useIsOperator = (): boolean => useSession().data?.operator === true;

const withArticle = (role: Role): string => (role === "admin" ? "an admin" : `a ${role}`);
