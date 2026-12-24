import { useIsAdmin } from "@/api/roles";
import { HAS_INTEGRATION_PANELS } from "@/features/integrations/panels";

/** Which panels this person can open. The backend checks each call itself. */
export function useIsAllowed(): (id: string) => boolean {
  const isAdmin = useIsAdmin();
  return (id) => {
    if (id === "admin") return isAdmin;
    return id !== "integrations" || HAS_INTEGRATION_PANELS;
  };
}
