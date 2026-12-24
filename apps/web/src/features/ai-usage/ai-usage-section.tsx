import { useQuery } from "@tanstack/react-query";
import { useQueryState } from "nuqs";

import { useApi } from "@/api/context";
import type { AiFeatureUse, AiUsage, AiUsageRow } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { ToggleGroup, ToggleGroupItem } from "@/components/ui/toggle-group";
import { OpenIntegration } from "@/features/integrations";
import { formatDate, formatQuantity } from "@/lib/format";
import { formatUsd } from "@/lib/usd";

import { DAY_CHOICES, DAYS_PARAM } from "./url-params";

const REFRESH_MS = 60_000;
const FEATURES: Record<AiFeatureUse["feature"], string> = {
  chat: "Chat",
  research: "Research",
  committee: "Committee",
};

/** What the AI costs, by feature, day and person, beside the budget and the caps that hold it. For admins. */
export function AiUsageSection() {
  const api = useApi();
  const [days, setDays] = useQueryState("ai_days", DAYS_PARAM);
  const { data, error, refetch } = useQuery({
    queryKey: ["ai-usage", days],
    queryFn: ({ signal }) => api.getAiUsage(Number(days), { signal }),
    refetchInterval: REFRESH_MS,
  });
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading what the AI costs" />;
  }
  return (
    <section
      aria-label="AI usage"
      className="@container flex h-full flex-col gap-4 overflow-y-auto p-3"
    >
      <Budget usage={data} />
      <Caps usage={data} />
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="font-medium">
          {formatUsd(total(data.rows))} in {data.days} days
        </h3>
        <ToggleGroup
          type="single"
          size="sm"
          aria-label="How far back"
          value={days}
          onValueChange={(value) => {
            const next = DAY_CHOICES.find((item) => item === value);
            if (next) void setDays(next);
          }}
        >
          {DAY_CHOICES.map((item) => (
            <ToggleGroupItem key={item} value={item} className="h-7 px-1.5 text-xs">
              {item} days
            </ToggleGroupItem>
          ))}
        </ToggleGroup>
      </div>
      {data.rows.length ? (
        <div className="grid gap-4 @3xl:grid-cols-2">
          <Sums caption="By day, UTC" rows={data.rows} keyOf={({ day }) => day} show={formatDate} />
          <Sums caption="By person" rows={data.rows} keyOf={({ name }) => name} isByCost />
        </div>
      ) : (
        <p className="text-muted-foreground">
          No AI model was called in this time. What people ask it will be counted here.
        </p>
      )}
      <p className="text-xs text-muted-foreground">
        {data.model ? `Counted at the prices set for ${data.model}: ` : "No key is set. Prices: "}
        {formatUsd(data.input_usd_per_million)} for a million tokens in and{" "}
        {formatUsd(data.output_usd_per_million)} out. Set the real ones in .env. Google's bill is
        what counts.
      </p>
    </section>
  );
}

const total = (rows: readonly AiUsageRow[]): number =>
  rows.reduce((sum, row) => sum + row.cost_usd, 0);

/** The same number as on the Plan page: the caps below come on top of it. */
function Budget({ usage: { budget_used_usd: used, budget_usd: budget } }: { usage: AiUsage }) {
  return (
    <article aria-label="AI budget of the workspace" className="rounded-sm border p-2">
      <h3 className="font-medium">AI budget of the workspace</h3>
      <p>
        {formatUsd(used)}{" "}
        <span className="text-muted-foreground">
          {budget === null ? "this month, no limit" : `of ${formatUsd(budget)} this month`}
        </span>
      </p>
      <p className="text-xs text-muted-foreground">
        For all uses together, by the plan. Each use also has the limits below, and a call has to
        fit both.
      </p>
    </article>
  );
}

function Caps({ usage }: { usage: AiUsage }) {
  return (
    <div className="grid gap-3 @lg:grid-cols-3">
      {usage.features.map((item) => (
        <article key={item.feature} aria-label={item.title} className="rounded-sm border p-2">
          <h3 className="flex justify-between gap-2 font-medium">
            {item.title}
            <span className="text-xs font-normal text-muted-foreground">
              {item.state === "off" ? "Off" : item.state === "needs_setup" ? "Needs a key" : "On"}
            </span>
          </h3>
          <p>
            {formatUsd(item.month_usd)}{" "}
            <span className="text-muted-foreground">
              of {formatUsd(item.monthly_cap_usd)} this month
            </span>
          </p>
          <progress
            aria-label={`${item.title}: used of this month's limit`}
            max={item.monthly_cap_usd || 1}
            value={Math.min(item.month_usd, item.monthly_cap_usd || 1)}
            className="my-1 h-1.5 w-full accent-primary"
          />
          <p className="mb-2 text-xs text-muted-foreground">
            {formatUsd(item.daily_cap_usd_per_person)} a day for one person
          </p>
          <OpenIntegration id={item.integration}>Change the limits</OpenIntegration>
        </article>
      ))}
    </div>
  );
}

interface SumsProps {
  caption: string;
  rows: readonly AiUsageRow[];
  keyOf: (row: AiUsageRow) => string;
  show?: (key: string) => string;
  /** The dearest first. Otherwise as the backend sent them, the newest day first. */
  isByCost?: boolean;
}

function Sums({ caption, rows, keyOf, show = String, isByCost = false }: SumsProps) {
  const byKey = new Map<string, AiUsageRow[]>();
  for (const row of rows) byKey.set(keyOf(row), [...(byKey.get(keyOf(row)) ?? []), row]);
  const groups = [...byKey].map(([key, own]) => ({
    key,
    cost: total(own),
    calls: own.reduce((sum, row) => sum + row.calls, 0),
    failed: own.reduce((sum, row) => sum + row.failed, 0),
    tokens: own.reduce((sum, row) => sum + row.input_tokens + row.output_tokens, 0),
    features: [...new Set(own.map(({ feature }) => FEATURES[feature]))].join(", "),
  }));
  const shown = isByCost ? groups.toSorted((a, b) => b.cost - a.cost) : groups;
  return (
    <div className="overflow-x-auto">
      <table className="data-table">
        <caption className="pb-1 text-left text-xs text-muted-foreground">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">{caption.split(",")[0]?.replace("By ", "")}</th>
            <th scope="col">Used for</th>
            <th scope="col" className="text-right">
              Calls
            </th>
            <th scope="col" className="text-right">
              Failed
            </th>
            <th scope="col" className="text-right">
              Tokens
            </th>
            <th scope="col" className="text-right">
              Cost
            </th>
          </tr>
        </thead>
        <tbody>
          {shown.map((group) => (
            <tr key={group.key}>
              <th scope="row" className="font-normal">
                {show(group.key)}
              </th>
              <td>{group.features}</td>
              <td className="text-right">{formatQuantity(group.calls)}</td>
              <td className="text-right">{formatQuantity(group.failed)}</td>
              <td className="text-right">{formatQuantity(group.tokens)}</td>
              <td className="text-right">{formatUsd(group.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
