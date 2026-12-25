import { useRisk } from "@/api/queries";
import type { LimitUse, Role } from "@/api/types";
import { ErrorState, LoadingState } from "@/components/panel-states";
import { SampleBadge } from "@/components/sample-badge";
import { formatInr, formatPercent, formatQuantity } from "@/lib/format";
import { LIMIT_NAMES } from "@/lib/limit-names";

const ROLES: readonly { role: Role; may: string }[] = [
  { role: "viewer", may: "See every screen and change nothing." },
  {
    role: "trader",
    may: "Also trade on paper, stop trading, and use the chat, backtests and research.",
  },
  { role: "admin", may: "Also allow trading again, manage users and change the risk limits." },
];

/**
 * The sample runs in one browser, so it has nobody to sign in and its limits are fixed. This says so,
 * and shows what an admin of the real thing decides about.
 */
export function SampleAdmin() {
  return (
    <div
      role="region"
      aria-label="Admin in the sample"
      // Nothing in here takes focus, so the scroll area must, or the keyboard can't scroll it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      className="@container h-full overflow-y-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
    >
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b border-border bg-sample-fill/40 px-4 py-2 text-xs text-foreground">
        <SampleBadge label="Sample" />
        <span>
          This is a look at the admin screen. In the full app, an admin adds users and changes these
          limits here.
        </span>
      </p>
      <div className="@3xl:grid @3xl:grid-cols-2 @3xl:divide-x @3xl:divide-border">
        <section aria-labelledby="sample-roles">
          <h3
            id="sample-roles"
            className="border-b border-border px-4 py-2.5 text-sm font-semibold text-foreground"
          >
            What each role may do
          </h3>
          <dl className="divide-y divide-border">
            {ROLES.map(({ role, may }) => (
              <div key={role} className="flex gap-3 px-4 py-2 text-sm">
                <dt className="w-16 shrink-0 font-medium text-foreground capitalize">{role}</dt>
                <dd className="text-muted-foreground">{may}</dd>
              </div>
            ))}
          </dl>
        </section>
        <section aria-labelledby="sample-limits">
          <h3
            id="sample-limits"
            className="border-b border-border px-4 py-2.5 text-sm font-semibold text-foreground"
          >
            Risk limits of the sample account
          </h3>
          <Limits />
        </section>
      </div>
    </div>
  );
}

function Limits() {
  const { data, error, refetch } = useRisk();
  if (!data) {
    if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
    return <LoadingState label="Loading risk limits" variant="table" />;
  }
  return (
    <table className="data-table">
      <caption className="sr-only">Fixed limits that every paper order is checked against</caption>
      <tbody>
        {data.limits.map((limit) => (
          <tr key={limit.name}>
            <th scope="row" className="static! font-normal whitespace-normal!">
              {LIMIT_NAMES[limit.name] ?? limit.name.replaceAll("_", " ")}
            </th>
            <td className="num tabular-nums">{amount(limit)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function amount({ unit, limit }: LimitUse): string {
  if (unit === "inr") return formatInr(limit as `${number}`);
  const value = Number(limit);
  return unit === "percent" ? formatPercent(value, { signed: false }) : formatQuantity(value);
}
