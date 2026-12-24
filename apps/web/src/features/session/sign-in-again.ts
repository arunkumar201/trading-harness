import type { HarnessApi } from "@/api/client";
import type { Session } from "@/api/types";

/** The same person again. Without the name it would be the owner's password. */
export function signInAgain(api: HarnessApi, password: string, session: Session | undefined) {
  const name = session?.name;
  if (!name) return api.signIn(password);
  const slug = session.organisation?.slug;
  return slug ? api.signIn(password, name, slug) : api.signIn(password, name);
}
