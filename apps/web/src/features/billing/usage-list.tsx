import type { Billing } from "@/api/types";
import { formatDate, formatQuantity } from "@/lib/format";
import { cn } from "@/lib/utils";

import { METER_NAME, METERS } from "./words";

const CLOSE_PCT = 80;
type Usage = Billing["usage"][number];

export function UsageList({ billing: { usage, resets_on } }: { billing: Billing }) {
  const rows = METERS.flatMap((meter) => usage.filter((one) => one.meter === meter));
  const now = rows.filter((one) => !one.monthly);
  const month = rows.filter((one) => one.monthly);
  return (
    <div className="grid gap-4">
      <Group title="This month" about={`Starts again on ${formatDate(resets_on)}.`} rows={month} />
      <Group title="In use now" about="Goes down again when you remove some." rows={now} />
    </div>
  );
}

function Group({ title, about, rows }: { title: string; about: string; rows: Usage[] }) {
  return (
    <section aria-label={title} className="grid gap-3 rounded-lg border bg-card p-4 sm:p-5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <h2 className="font-medium">{title}</h2>
        <p className="text-muted-foreground">{about}</p>
      </div>
      <ul className="grid gap-4">
        {rows.map((one) => (
          <Row key={one.meter} usage={one} />
        ))}
      </ul>
    </section>
  );
}

function Row({ usage: { meter, used, limit, monthly } }: { usage: Usage }) {
  const name = METER_NAME[meter];
  if (used === null || limit === null) {
    return (
      <li className="flex flex-wrap justify-between gap-x-3">
        <span>{name}</span>
        <span>
          <span className="font-medium tabular-nums">
            {used === null ? "Not counted here" : formatQuantity(used)}
          </span>
          <span className="text-muted-foreground">
            {limit === null ? ", no limit" : `, room for ${formatQuantity(limit)}`}
          </span>
        </span>
      </li>
    );
  }
  const share = limit === 0 ? 100 : Math.min(100, (used / limit) * 100);
  const full = used >= limit;
  const note = full
    ? monthly
      ? "Used up"
      : "All in use"
    : share >= CLOSE_PCT
      ? "Almost full"
      : null;
  const amounts = `${formatQuantity(used)} of ${formatQuantity(limit)}`;
  return (
    <li>
      <p className="flex flex-wrap justify-between gap-x-3">
        <span>{name}</span>
        <span className="tabular-nums">
          {note && (
            <span className={cn("mr-2 font-medium", full && "text-destructive")}>{note}</span>
          )}
          {amounts}
        </span>
      </p>
      <div
        role="meter"
        aria-label={name}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.floor(share)}
        aria-valuetext={amounts}
        className="mt-1.5 h-1.5 overflow-hidden rounded-sm bg-muted"
      >
        <div
          className={cn("h-full", full ? "bg-destructive" : "bg-primary")}
          style={{ width: `${share}%` }}
        />
      </div>
    </li>
  );
}
