import { numberFormat } from "@/lib/format";

const NUMBER = numberFormat({ minimumFractionDigits: 2, maximumFractionDigits: 3 });

/** The unit stands beside it, as these are rates, dollars and index points. */
export const formatValue = (value: number | null): string =>
  value === null ? "–" : NUMBER.format(value);
