import { useQueryState } from "nuqs";

import { useIntegrationList } from "@/api/queries";
import type { Integration } from "@/api/types";
import { EmptyState, ErrorState, LoadingState } from "@/components/panel-states";
import { Input } from "@/components/ui/input";
import { zoneTitle } from "@/lib/display";
import { formatDateTime } from "@/lib/format";

import { IntegrationDrawer } from "./integration-drawer";
import { StateBadge } from "./state-badge";
import { INTEGRATION_PARAM, SEARCH_PARAM } from "./url-params";

/** Every integration with its state, and a drawer to change the one that is open. */
export function IntegrationsSection() {
  const { data, error, refetch } = useIntegrationList();
  const [search, setSearch] = useQueryState("integration_search", SEARCH_PARAM);
  const [asked, setAsked] = useQueryState("integration", INTEGRATION_PARAM);
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading integrations" />;
  }
  const words = search.trim().toLowerCase();
  const shown = data.filter(({ title, summary, category }) =>
    `${title} ${summary} ${category}`.toLowerCase().includes(words),
  );
  const open = data.find(({ id }) => id === asked);
  return (
    <section aria-label="Integrations" className="@container flex h-full min-h-0 flex-col">
      <div className="flex min-h-9 shrink-0 items-center gap-3 border-b px-3 py-1">
        <Input
          type="search"
          aria-label="Find an integration"
          placeholder="Find an integration"
          value={search}
          onChange={(event) => void setSearch(event.target.value || null)}
          className="h-7 max-w-56"
        />
        <span role="status" className="text-xs text-muted-foreground">
          {data.filter(({ enabled }) => enabled).length} of {data.length} on
        </span>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        {shown.length ? (
          <IntegrationTable integrations={shown} onOpen={(id) => void setAsked(id)} />
        ) : (
          <EmptyState title="No integration fits this search" />
        )}
      </div>
      {open && (
        <IntegrationDrawer key={open.id} integration={open} onClose={() => void setAsked(null)} />
      )}
    </section>
  );
}

interface TableProps {
  integrations: Integration[];
  onOpen: (id: string) => void;
}

function IntegrationTable({ integrations, onOpen }: TableProps) {
  return (
    <table className="data-table">
      <caption className="sr-only">Integrations and their state</caption>
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">State</th>
          <th scope="col" className="hidden @xl:table-cell">
            Kind
          </th>
          <th scope="col" className="hidden @2xl:table-cell">
            Licence
          </th>
          <th scope="col" className="hidden @3xl:table-cell">
            Last check, {zoneTitle()}
          </th>
        </tr>
      </thead>
      <tbody>
        {integrations.map(({ id, title, state, category, licence, checked_at }) => (
          <tr key={id}>
            <th scope="row" className="static! font-normal">
              <button
                type="button"
                className="rounded-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
                onClick={() => onOpen(id)}
              >
                {title}
              </button>
            </th>
            <td>
              <StateBadge state={state} />
            </td>
            <td className="hidden text-muted-foreground @xl:table-cell">{category}</td>
            <td className="hidden max-w-48 truncate text-muted-foreground @2xl:table-cell">
              {licence}
            </td>
            <td className="hidden text-muted-foreground @3xl:table-cell">
              {checked_at ? formatDateTime(checked_at) : "–"}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
