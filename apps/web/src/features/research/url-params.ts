import { parseAsStringLiteral } from "nuqs";

/** `research_view`: which part of a committee's report is shown. */
export const REPORT_VIEWS = ["committee", "evidence"] as const;
export type ReportView = (typeof REPORT_VIEWS)[number];
export const REPORT_VIEW_PARAM = parseAsStringLiteral(REPORT_VIEWS).withDefault("committee");
