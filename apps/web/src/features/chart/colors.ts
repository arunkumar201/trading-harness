export interface ChartColors {
  surface: string;
  text: string;
  mutedText: string;
  grid: string;
  crosshair: string;
  primary: string;
  up: string;
  down: string;
  fast: string;
  slow: string;
  long: string;
  font: string;
}

function clamp255(value: number): number {
  return Math.max(0, Math.min(255, Math.round(value * 255)));
}

function toHexByte(value: number): string {
  return value.toString(16).padStart(2, "0");
}

function linearToSrgb(c: number): number {
  const clamped = Math.max(0, Math.min(1, c));
  return clamped <= 0.0031308 ? 12.92 * clamped : 1.055 * clamped ** (1 / 2.4) - 0.055;
}

/** Converts CSS `oklch(...)`, `rgb(...)`, or `#hex` values to `#rrggbb` for canvas libraries. */
export function resolveCssColor(raw: string, fallback = "#808080"): string {
  const value = raw.trim();
  if (!value) return fallback;
  if (/^#[0-9a-f]{6}$/i.test(value)) return value;
  const shortHex = /^#([0-9a-f])([0-9a-f])([0-9a-f])$/i.exec(value);
  if (shortHex) {
    const [, r, g, b] = shortHex;
    return `#${r}${r}${g}${g}${b}${b}`;
  }
  const rgbMatch = /^rgba?\(\s*([0-9.]+)[,\s]+([0-9.]+)[,\s]+([0-9.]+)/i.exec(value);
  if (rgbMatch) {
    const r = Math.max(0, Math.min(255, Math.round(Number(rgbMatch[1]))));
    const g = Math.max(0, Math.min(255, Math.round(Number(rgbMatch[2]))));
    const b = Math.max(0, Math.min(255, Math.round(Number(rgbMatch[3]))));
    return `#${toHexByte(r)}${toHexByte(g)}${toHexByte(b)}`;
  }
  const oklchMatch = /^oklch\(\s*([0-9.]+)(%?)\s+([0-9.]+)\s+([0-9.]+)(?:deg)?/i.exec(value);
  if (oklchMatch) {
    const L = Number(oklchMatch[1]) / (oklchMatch[2] === "%" ? 100 : 1);
    const C = Number(oklchMatch[3]);
    const H = Number(oklchMatch[4]);
    const rad = (H * Math.PI) / 180;
    const a = C * Math.cos(rad);
    const b = C * Math.sin(rad);

    const lRoot = L + 0.3963377774 * a + 0.2158037573 * b;
    const mRoot = L - 0.1055613458 * a - 0.0638541728 * b;
    const sRoot = L - 0.0894841775 * a - 1.291485548 * b;

    const l = lRoot ** 3;
    const m = mRoot ** 3;
    const s = sRoot ** 3;

    const r = clamp255(linearToSrgb(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s));
    const g = clamp255(linearToSrgb(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s));
    const bVal = clamp255(linearToSrgb(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s));
    return `#${toHexByte(r)}${toHexByte(g)}${toHexByte(bVal)}`;
  }
  return value;
}

/** The canvas can't use CSS variables, so their current values are read and resolved here. */
export function readColors(root: HTMLElement = document.documentElement): ChartColors {
  const style = getComputedStyle(root);
  const read = (name: string, fallback?: string) =>
    resolveCssColor(style.getPropertyValue(name), fallback);
  return {
    surface: read("--card", "#ffffff"),
    text: read("--foreground", "#1e293b"),
    mutedText: read("--muted-foreground", "#64748b"),
    grid: read("--border", "#e2e8f0"),
    crosshair: read("--input", "#94a3b8"),
    primary: read("--primary", "#b78836"),
    up: read("--up", "#0b6b49"),
    down: read("--down", "#b32d1e"),
    fast: read("--chart-ma-fast", "#a05a00"),
    slow: read("--chart-ma-slow", "#3f5fb8"),
    long: read("--chart-ma-long", "#8a3f8f"),
    font: getComputedStyle(document.body).fontFamily,
  };
}

/** `alpha` is 0 to 1. The variables are resolved to #rrggbb before adding alpha. */
export function fade(color: string, alpha: number): string {
  const hex = resolveCssColor(color);
  if (!/^#[\da-f]{6}$/i.test(hex)) return color;
  return `${hex}${Math.round(alpha * 255)
    .toString(16)
    .padStart(2, "0")}`;
}

/** Calls back when the theme class on <html> changes. */
export function watchTheme(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}
