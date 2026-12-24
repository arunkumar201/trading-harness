const INR = new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  maximumFractionDigits: 2,
  minimumFractionDigits: 2,
});

export const rupees = (amount: number): string => INR.format(amount);

export const percent = (change: number): string => `${change > 0 ? "+" : ""}${change.toFixed(2)}%`;
