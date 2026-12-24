import { useIsAdmin, useIsOperator } from "@/api/roles";
import { HAS_INTEGRATION_PANELS } from "@/features/integrations/panels";

/** Which panels this person can open. The backend checks each call itself. */
export function useIsAllowed(): (id: string) => boolean {
  const isAdmin = useIsAdmin();
  const isOperator = useIsOperator();
  return (id) => {
    if (id === "admin") return isAdmin || isOperator;
    return id !== "integrations" || HAS_INTEGRATION_PANELS;
  };
}
