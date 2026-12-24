import {
  createParser,
  parseAsBoolean,
  parseAsInteger,
  parseAsStringLiteral,
  useQueryState,
  useQueryStates,
} from "nuqs";

import { JOB_STATUSES } from "@/api/http/platform-shapes";

export const TABS = ["overview", "jobs", "events", "backups"] as const;
export type Tab = (typeof TABS)[number];

const parseAsKind = createParser({
  parse: (value: string) => (value.length <= 64 ? value : null),
  serialize: String,
});

export const useTab = () =>
  useQueryState(
    "health_tab",
    parseAsStringLiteral(TABS).withDefault("overview").withOptions({ history: "push" }),
  );

export const useJobParams = () =>
  useQueryStates(
    {
      status: parseAsStringLiteral(JOB_STATUSES),
      kind: parseAsKind,
      page: parseAsInteger.withDefault(1),
    },
    { urlKeys: { status: "health_status", kind: "health_kind", page: "health_page" } },
  );

export const useOnlyWaiting = () =>
  useQueryState("health_waiting", parseAsBoolean.withDefault(false));
