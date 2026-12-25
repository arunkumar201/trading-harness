const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
  maximumFractionDigits: 4,
});

/** What an AI model costs, in US dollars: $0.25, or $0.0021. */
export const formatUsd = (value: number): string => dollars.format(value);
