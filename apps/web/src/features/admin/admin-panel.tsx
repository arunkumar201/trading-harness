import { useQueryState } from "nuqs";

import { ApiError } from "@/api/client";
import { useUsers } from "@/api/queries";
import { useIsOperator, useRefusal } from "@/api/roles";
import { EmptyState } from "@/components/panel-states";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { AiUsageSection } from "@/features/ai-usage";
import { IntegrationsSection } from "@/features/integrations";
import { PlatformHealth } from "@/features/platform-health";
import { ADMIN_VIEW_PARAM, ADMIN_VIEWS, type AdminView } from "@/features/integrations/url-params";
import { ModelsPanel } from "@/features/models";

import { LimitsSection } from "./limits-section";
import { SampleAdmin } from "./sample-admin";
import { UsersSection } from "./users-section";

const TITLES: Record<AdminView, string> = {
  people: "Users and limits",
  integrations: "Integrations",
  ai: "AI usage",
  models: "Models",
  health: "Platform health",
};

/** What is the same for every customer of this server. The others are about the own organisation. */
const OF_THE_SERVER: ReadonlySet<AdminView> = new Set(["integrations", "models", "health"]);

/** Who may sign in, the risk limits and what the AI costs, and for an operator what runs the server. */
export function AdminPanel() {
  const refusal = useRefusal("admin", "Managing users and limits");
  const isOperator = useIsOperator();
  if (refusal && !isOperator) return <EmptyState title="For admins only">{refusal}</EmptyState>;
  return <Views />;
}

function Views() {
  const { error } = useUsers();
  const isRefused = useRefusal("admin", "Managing users and limits") !== null;
  const isOperator = useIsOperator();
  const [asked, setView] = useQueryState("admin_view", ADMIN_VIEW_PARAM);
  const views = ADMIN_VIEWS.filter((id) => (OF_THE_SERVER.has(id) ? isOperator : !isRefused));
  const view = views.find((id) => id === asked) ?? views[0];
  // The sample has no users to manage, and says so when it is asked for them.
  if (error instanceof ApiError && error.code === "unsupported") return <SampleAdmin />;
  return (
    <div className="flex h-full min-h-0 flex-col">
      <ToggleGroup
        type="single"
        size="sm"
        aria-label="Admin"
        value={view ?? ""}
        // Pressing the open one again gives an empty value. One is always open here.
        onValueChange={(value) => {
          const next = views.find((id) => id === value);
          if (next) void setView(next);
        }}
        className="w-full shrink-0 justify-start border-b px-1.5 py-0.5"
      >
        {views.map((id) => (
          <ToggleGroupItem key={id} value={id} className="h-7 px-1.5 text-xs text-muted-foreground">
            {TITLES[id]}
          </ToggleGroupItem>
        ))}
      </ToggleGroup>
      <div className="min-h-0 flex-1">
        {view === "people" && <UsersAndLimits />}
        {view === "integrations" && <IntegrationsSection />}
        {view === "models" && <ModelsPanel />}
        {view === "ai" && <AiUsageSection />}
        {view === "health" && <PlatformHealth />}
      </div>
    </div>
  );
}

const UsersAndLimits = () => (
  <div className="@container h-full min-h-0">
    <div className="h-full overflow-y-auto @3xl:grid @3xl:grid-cols-2 @3xl:divide-x @3xl:overflow-hidden">
      <UsersSection />
      <LimitsSection />
    </div>
  </div>
);
