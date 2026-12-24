import type { Billing } from "@/api/types";
import { Badge } from "@/components/ui/badge";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Progress } from "@/components/ui/progress";
import { formatDate } from "@/lib/format";

import { amountOf, METER_NAME, METERS } from "./words";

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
    <section aria-label={title}>
      <Card className="gap-4 py-5">
        <CardHeader className="border-b border-border pb-3.5">
          <CardTitle>
            <h2 className="text-base font-semibold tracking-tight">{title}</h2>
          </CardTitle>
          <CardAction>
            <CardDescription className="tabular-nums">{about}</CardDescription>
          </CardAction>
        </CardHeader>
        <CardContent>
          <ul className="grid gap-4">
            {rows.map((one) => (
              <Row key={one.meter} usage={one} />
            ))}
          </ul>
        </CardContent>
      </Card>
    </section>
  );
}

function Row({ usage: { meter, used, limit, monthly } }: { usage: Usage }) {
  const name = METER_NAME[meter];
  if (used === null || limit === null) {
    return (
      <li className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
        <span className="font-medium text-foreground">{name}</span>
        <span className="tabular-nums">
          <span className="font-medium text-foreground">
            {used === null ? "Not counted here" : amountOf(meter, used)}
          </span>
          <span className="text-muted-foreground">
            {limit === null ? ", no limit" : `, room for ${amountOf(meter, limit)}`}
          </span>
        </span>
      </li>
    );
  }
  const share = limit === 0 ? 100 : Math.min(100, (used / limit) * 100);
  const full = used >= limit;
  const close = !full && share >= CLOSE_PCT;
  const note = full ? (monthly ? "Used up" : "All in use") : close ? "Almost full" : null;
  const amounts = `${amountOf(meter, used)} of ${amountOf(meter, limit)}`;
  return (
    <li className="grid gap-2">
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-sm">
        <span className="font-medium text-foreground">{name}</span>
        <span className="flex items-center gap-2 tabular-nums">
          {note && <Badge variant={full ? "destructive" : "warning"}>{note}</Badge>}
          <span className="font-mono text-xs text-foreground">{amounts}</span>
        </span>
      </div>
      <Progress
        role="meter"
        aria-label={name}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.floor(share)}
        aria-valuetext={amounts}
        value={share}
        indicatorClassName={full ? "bg-destructive" : close ? "bg-warning" : "bg-primary"}
        className="h-2"
      />
    </li>
  );
}
