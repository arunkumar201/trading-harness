import type { AccountsPeriod, CompanyAccounts } from "@/api/types";
import { formatDate, formatPercent, formatPrice, toneClass } from "@/lib/format";
import { cn } from "@/lib/utils";

export const NOT_KNOWN = "Not known";

/** "₹ crore", "USD million" */
export function unitText({ currency, unit }: CompanyAccounts): string {
  const money = currency === "INR" ? "₹" : (currency ?? "");
  return unit && unit !== "one" ? `${money} ${unit}` : money;
}

type Figure = string | null | undefined;

const Unknown = () => <span className="text-muted-foreground">{NOT_KNOWN}</span>;
const amount = (value: Figure) => (value ? formatPrice(value as `${number}`) : <Unknown />);

function Share({ value, signed = false }: { value: Figure; signed?: boolean }) {
  if (!value) return <Unknown />;
  const percent = Number(value) * 100;
  return (
    <span className={cn(signed && toneClass(percent))}>{formatPercent(percent, { signed })}</span>
  );
}

type Publication = Pick<
  NonNullable<AccountsPeriod["results"]>,
  "published_at" | "first_published_at"
>;

function publicSince({ published_at, first_published_at }: Publication): string {
  const first = formatDate(first_published_at);
  return published_at === first_published_at
    ? first
    : `${first}, corrected ${formatDate(published_at)}`;
}

/** The results and the balance sheet can come out on different days, and then both are named. */
function Published({ results, balance }: AccountsPeriod) {
  const [of, at] = [results && publicSince(results), balance && publicSince(balance)];
  if (of && at && of !== at) {
    return (
      <>
        Results {of}
        <br />
        Debt and cash {at}
      </>
    );
  }
  return of ?? at ?? <Unknown />;
}

/** Newest first. Every amount is in the unit that the caption names. */
export function AccountsTable({
  data,
  rows,
  what,
}: {
  data: CompanyAccounts;
  rows: readonly AccountsPeriod[];
  what: "Quarter" | "Year";
}) {
  const label = `Accounts of ${data.symbol} by ${what.toLowerCase()}, in ${unitText(data)}`;
  return (
    <div // Scrolls, so the keyboard must be able to reach it.
      // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={0}
      role="region"
      aria-label={label}
      className="overflow-x-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
    >
      <table className="data-table" aria-label={label}>
        <thead>
          <tr>
            <th scope="col" className="left-0 z-2!">
              {what} to
            </th>
            {[
              "Sales",
              "Sales growth",
              "Net profit",
              "Net margin",
              "Debt",
              "Debt to equity",
              "Cash",
            ].map((head) => (
              <th key={head} scope="col" className="num text-right!">
                {head}
              </th>
            ))}
            <th scope="col">Public since</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.period_end}>
              <th scope="row" className="left-0 text-foreground!">
                {formatDate(row.period_end)}
              </th>
              <td className="num">{amount(row.results?.sales)}</td>
              <td className="num">
                <Share value={row.results?.sales_growth} signed />
              </td>
              <td className="num">{amount(row.results?.net_profit)}</td>
              <td className="num">
                <Share value={row.results?.net_margin} />
              </td>
              <td className="num">{amount(row.balance?.debt)}</td>
              <td className="num">{amount(row.balance?.debt_to_equity)}</td>
              <td className="num">{amount(row.balance?.cash)}</td>
              <td>
                <Published {...row} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** Where the figures are from, and what is wrong with them. */
export function AccountsSource({ data }: { data: CompanyAccounts }) {
  return (
    <div className="px-3 py-2 text-xs text-muted-foreground">
      <p>
        {data.meta.source}. Amounts in {unitText(data)}
        {data.basis === "consolidated" && ", for the company with its subsidiaries"}
        {data.basis === "standalone" && ", for the company without its subsidiaries"}. Growth is
        against the same period a year earlier.
      </p>
      {data.meta.issues.map((issue) => (
        <p key={issue} className="text-foreground">
          {issue}
        </p>
      ))}
    </div>
  );
}

/** Under an answer in the chat, with every figure that the answer may use. */
export function AccountsCard({ data }: { data: CompanyAccounts }) {
  return (
    <>
      {data.quarters.length > 0 && (
        <AccountsTable data={data} rows={data.quarters} what="Quarter" />
      )}
      {data.years.length > 0 && <AccountsTable data={data} rows={data.years} what="Year" />}
      <AccountsSource data={data} />
    </>
  );
}
