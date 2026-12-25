import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const css = readFileSync("src/styles/index.css", "utf8");

const TEXT_LIGHT = [
  "foreground",
  "muted-foreground",
  "link",
  "up",
  "down",
  "destructive",
  "warning",
  "info",
] as const;

// In dark mode, warm gold --primary also meets >= 4.5:1 as text on every dark surface.
const TEXT_DARK = [...TEXT_LIGHT, "primary"] as const;

const SURFACES = [
  "background",
  "card",
  "popover",
  "accent",
  "muted",
  "sidebar",
  "sidebar-accent",
] as const;

const FIXED_PAIRS = [
  ["card-foreground", "card"],
  ["popover-foreground", "popover"],
  ["accent-foreground", "accent"],
  ["up", "up-fill"],
  ["down", "down-fill"],
  ["destructive", "destructive-fill"],
  ["sample", "sample-fill"],
  ["warning", "warning-fill"],
  ["info", "info-fill"],
  ["primary-foreground", "primary"],
  ["secondary-foreground", "secondary"],
  ["destructive-foreground", "destructive"],
  ["sidebar-foreground", "sidebar"],
  ["sidebar-primary-foreground", "sidebar-primary"],
  ["sidebar-accent-foreground", "sidebar-accent"],
  ["chart-ma-fast", "card"],
  ["chart-ma-slow", "card"],
  ["chart-ma-long", "card"],
] as const;

function clamp01(value: number): number {
  return Math.min(1, Math.max(0, value));
}

function hexLuminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
    const part = parseInt(hex.slice(at, at + 2), 16) / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function oklchLuminance(raw: string): number {
  const match = /^oklch\(\s*([0-9.]+)(%?)\s+([0-9.]+)\s+([0-9.]+)(?:deg)?\s*\)$/i.exec(raw);
  if (!match) throw new Error(`Unsupported oklch colour: ${raw}`);

  const L = parseFloat(match[1] ?? "0") / (match[2] === "%" ? 100 : 1);
  const C = parseFloat(match[3] ?? "0");
  const H = parseFloat(match[4] ?? "0");
  const rad = (H * Math.PI) / 180;
  const a = C * Math.cos(rad);
  const b = C * Math.sin(rad);

  const lRoot = L + 0.3963377774 * a + 0.2158037573 * b;
  const mRoot = L - 0.1055613458 * a - 0.0638541728 * b;
  const sRoot = L - 0.0894841775 * a - 1.291485548 * b;

  const l = lRoot ** 3;
  const m = mRoot ** 3;
  const s = sRoot ** 3;

  const r = clamp01(4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s);
  const g = clamp01(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s);
  const bLin = clamp01(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s);

  return 0.2126 * r + 0.7152 * g + 0.0722 * bLin;
}

function luminance(raw: string): number {
  const value = raw.trim();
  if (/^#[0-9a-f]{6}$/i.test(value)) return hexLuminance(value);
  if (/^oklch\(/i.test(value)) return oklchLuminance(value);
  throw new Error(`Unsupported colour format: ${value}`);
}

/** WCAG AA asks for 4.5 to 1 for text of this size. */
it.each([":root", ".dark"] as const)("keeps text readable in %s", (selector) => {
  const marker = `\n${selector} {`;
  const start = css.startsWith(`${selector} {`) ? 0 : css.indexOf(marker);
  if (start === -1) throw new Error(`Missing ${selector} block`);
  const block = css.slice(start).split("}")[0] ?? "";

  const colour = (name: string) => {
    const match = new RegExp(`(?:^|\\s)--${name}:\\s*([^;]+);`).exec(block);
    const value = match?.[1]?.trim();
    if (!value) throw new Error(`${selector} has no --${name}`);
    return luminance(value);
  };

  const textTokens = selector === ":root" ? TEXT_LIGHT : TEXT_DARK;
  const pairs = [
    ...textTokens.flatMap((text) => SURFACES.map((surface) => [text, surface] as const)),
    ...FIXED_PAIRS,
  ];

  const weak = pairs.filter(([text, surface]) => {
    const [dark = 0, light = 0] = [colour(text), colour(surface)].sort((a, b) => a - b);
    return (light + 0.05) / (dark + 0.05) < 4.5;
  });
  expect(weak).toEqual([]);
});
