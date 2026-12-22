/** Every number and date the workspace shows goes through here. Indian grouping, IST times. */

const IST = "Asia/Kolkata";
const MISSING = "–";

const price = new Intl.NumberFormat("en-IN", {
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const whole = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 0 });
const oneDecimal = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 1 });

type Maybe = number | null | undefined;

const isNumber = (value: Maybe): value is number =>
  typeof value === "number" && Number.isFinite(value);

const sign = (value: number, rounded: string): string => {
  if (!/[1-9]/.test(rounded)) return "";
  return value > 0 ? "+" : "-";
};

export function formatPrice(value: Maybe): string {
  return isNumber(value) ? price.format(value) : MISSING;
}

/** Rupees with paise: ₹1,00,000.00 */
export function formatInr(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  return `${value < 0 ? "-" : ""}₹${price.format(Math.abs(value))}`;
}

/** Rupees with no paise, for totals: ₹10,00,000 */
export function formatInrWhole(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  return `${value < 0 ? "-" : ""}₹${whole.format(Math.abs(value))}`;
}

/** Profit and loss, always with its sign: +₹1,240.50 */
export function formatSignedInr(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  const digits = price.format(Math.abs(value));
  return `${sign(value, digits)}₹${digits}`;
}

export function formatSignedPrice(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  const digits = price.format(Math.abs(value));
  return `${sign(value, digits)}${digits}`;
}

/** `value` is already in percent: 1.24 gives +1.24% */
export function formatPercent(value: Maybe, options: { signed?: boolean } = {}): string {
  if (!isNumber(value)) return MISSING;
  const digits = price.format(Math.abs(value));
  const prefix = options.signed === false ? (value < 0 ? "-" : "") : sign(value, digits);
  return `${prefix}${digits}%`;
}

export function formatQuantity(value: Maybe): string {
  return isNumber(value) ? whole.format(value) : MISSING;
}

/** Short volumes and values in lakh and crore: 12.4 L, 3.1 Cr */
export function formatCompact(value: Maybe): string {
  if (!isNumber(value)) return MISSING;
  const size = Math.abs(value);
  if (size >= 1e7) return `${oneDecimal.format(value / 1e7)} Cr`;
  if (size >= 1e5) return `${oneDecimal.format(value / 1e5)} L`;
  if (size >= 1e3) return `${oneDecimal.format(value / 1e3)} K`;
  return whole.format(value);
}

type When = string | number | Date | null | undefined;

function format(value: When, options: Intl.DateTimeFormatOptions): string {
  if (value === null || value === undefined || value === "") return MISSING;
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) return MISSING;
  return new Intl.DateTimeFormat("en-IN", { timeZone: IST, ...options }).format(date);
}

/** 22 Dec 2026. A plain YYYY-MM-DD stays on its own day. */
export function formatDate(value: When): string {
  return format(value, { day: "numeric", month: "short", year: "numeric" });
}

/** 14:05:09, IST */
export function formatTime(value: When): string {
  return format(value, { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

/** 22 Dec, 14:05, IST */
export function formatDateTime(value: When): string {
  return format(value, {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

/** The class for a gain, a loss or neither. Colour is never the only sign: the number has + or -. */
export function toneClass(value: Maybe): string {
  if (!isNumber(value) || value === 0) return "text-muted-foreground";
  return value > 0 ? "text-up" : "text-down";
}
