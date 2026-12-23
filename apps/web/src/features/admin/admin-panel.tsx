import { useRefusal } from "@/api/roles";
import { EmptyState } from "@/components/panel-states";

import { LimitsSection } from "./limits-section";
import { UsersSection } from "./users-section";

/** Who may sign in, and the risk limits. The workspace shows it to admins only. */
export function AdminPanel() {
  const refusal = useRefusal("admin", "Managing users and limits");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return (
    <div className="@container h-full min-h-0">
      <div className="h-full overflow-y-auto @3xl:grid @3xl:grid-cols-2 @3xl:divide-x @3xl:overflow-hidden">
        <UsersSection />
        <LimitsSection />
      </div>
    </div>
  );
}
