import { useIsAdmin, useIsOperator } from "@/api/roles";

/** Which panels this person can open. The backend checks each call itself. */
export function useIsAllowed(): (id: string) => boolean {
  const isAdmin = useIsAdmin();
  const isOperator = useIsOperator();
  return (id) => id !== "admin" || isAdmin || isOperator;
}
