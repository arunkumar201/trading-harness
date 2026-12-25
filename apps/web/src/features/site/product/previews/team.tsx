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
