import { useState } from "react";

import { Choice } from "./bits";

const ROLES = ["Viewer", "Trader", "Admin"] as const;
/** What each role can do, and the lowest role that can. */
const CAN = [
  ["Read prices, news and reports", 0],
  ["Place paper orders and stop trading", 1],
  ["Manage people and risk limits", 2],
] as const;
const LOG = [
  "09:20 Asha signed in with a code",
  "09:42 Ravi sent a paper order for ZELQORA",
  "10:05 Meera changed a risk limit",
] as const;

export function Team() {
  const [role, setRole] = useState<(typeof ROLES)[number]>("Trader");
  const level = ROLES.indexOf(role);
  return (
    <div className="grid gap-4 p-4">
      <Choice label="Role" options={ROLES} value={role} onChange={setRole} />
      <ul className="grid gap-2">
        {CAN.map(([what, needs]) => (
          <li key={what} className="flex justify-between gap-3 text-sm">
            <span>{what}</span>
            <span className={level >= needs ? "text-up" : "text-muted-foreground"}>
              {level >= needs ? "Yes" : "No"}
            </span>
          </li>
        ))}
      </ul>
      <ol
        aria-label="Activity log"
        className="grid gap-2 border-t border-border pt-3 text-sm text-muted-foreground"
      >
        {LOG.map((entry) => (
          <li key={entry}>{entry}</li>
        ))}
      </ol>
    </div>
  );
}

const LEADS = [
  ["ZELQORA", "Volume well above its average, and a new announcement."],
  ["OSTRIVANE", "Closed above its highest price of the last month."],
  ["KAVERIN", "Results date set, price steady before it."],
] as const;

export function DailyLeads() {
  return (
    <div className="grid gap-3 p-4">
      <p className="text-sm text-muted-foreground">
        A drawing of the plan. This screen is not released.
      </p>
      <ul className="divide-y divide-border">
        {LEADS.map(([symbol, reason]) => (
          <li key={symbol} className="grid gap-1 py-3">
            <p className="text-sm font-medium">{symbol}</p>
            <p className="text-sm text-muted-foreground">{reason}</p>
          </li>
        ))}
      </ul>
    </div>
  );
}

const EVENTS = [
  ["09:15", "Opened above the last close"],
  ["11:30", "Company announcement: results date"],
  ["14:05", "Your price alert was met"],
  ["18:00", "Evening brief written"],
] as const;

export function StockTimeline() {
  return (
    <div className="grid gap-3 p-4">
      <p className="text-sm text-muted-foreground">
        A drawing of the plan. This screen is not released.
      </p>
      <ol className="grid gap-3 border-l border-border pl-4">
        {EVENTS.map(([time, what]) => (
          <li key={time} className="grid gap-0.5 text-sm">
            <span className="num text-xs text-muted-foreground">{time}</span>
            {what}
          </li>
        ))}
      </ol>
    </div>
  );
}
