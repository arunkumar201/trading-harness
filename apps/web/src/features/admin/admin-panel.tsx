import { ApiError } from "@/api/client";
import { useUsers } from "@/api/queries";
import { useRefusal } from "@/api/roles";
import { EmptyState } from "@/components/panel-states";

import { LimitsSection } from "./limits-section";
import { SampleAdmin } from "./sample-admin";
import { UsersSection } from "./users-section";

/** Who may sign in, and the risk limits. The workspace shows it to admins only. */
export function AdminPanel() {
  const refusal = useRefusal("admin", "Managing users and limits");
  if (refusal) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return <UsersAndLimits />;
}

function UsersAndLimits() {
  const { error } = useUsers();
  // The sample has no users to manage, and says so when it is asked for them.
  if (error instanceof ApiError && error.code === "unsupported") return <SampleAdmin />;
  return (
    <div className="@container h-full min-h-0">
      <div className="h-full overflow-y-auto @3xl:grid @3xl:grid-cols-2 @3xl:divide-x @3xl:overflow-hidden">
        <UsersSection />
        <LimitsSection />
      </div>
    </div>
  );
}
