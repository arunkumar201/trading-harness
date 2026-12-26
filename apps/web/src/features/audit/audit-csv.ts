import type { AuditEntry } from "@/api/types";
import { csvTime, csvTimeTitle, type Column } from "@/lib/csv";
import { orderName } from "@/lib/order-words";

import { actionWords, actorWords, userWords } from "./action-words";

export const AUDIT_COLUMNS: readonly Column<AuditEntry>[] = [
  { title: "Entry", value: ({ seq }) => seq },
  { title: csvTimeTitle("Time"), value: ({ at }) => csvTime(at) },
  { title: "Who", value: ({ actor }) => actorWords(actor) },
  { title: "What", value: ({ action }) => actionWords(action) },
  { title: "About user", value: userWords },
  { title: "Integration", value: ({ integration }) => integration },
  { title: "Orders", value: ({ orders }) => orders.map(orderName).join("; ") },
  { title: "Reason", value: ({ reason }) => reason },
  { title: "Limits version", value: ({ limits_version }) => limits_version },
  { title: "Action in the log", value: ({ action }) => action },
  { title: "Actor in the log", value: ({ actor }) => actor },
  { title: "Trace id", value: ({ trace_id }) => trace_id },
];
