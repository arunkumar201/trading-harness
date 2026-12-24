import { readFileSync } from "node:fs";
import { expect, it } from "vitest";

const css = readFileSync("src/styles/index.css", "utf8");

const TEXT = [
  "foreground",
  "muted-foreground",
  "primary",
  "up",
  "down",
  "destructive",
  "warning",
  "info",
];
const SURFACES = ["background", "card", "popover", "accent", "muted", "sidebar", "sidebar-accent"];
const PAIRS = [
  ...TEXT.flatMap((text) => SURFACES.map((surface) => [text, surface] as const)),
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
] as const;

function luminance(hex: string): number {
  const [r = 0, g = 0, b = 0] = [1, 3, 5].map((at) => {
    const part = parseInt(hex.slice(at, at + 2), 16) / 255;
    return part <= 0.04045 ? part / 12.92 : ((part + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

/** WCAG AA asks for 4.5 to 1 for text of this size. */
it.each([":root", ".dark"])("keeps text readable in %s", (selector) => {
  const block = css.slice(css.indexOf(`${selector} {`)).split("}")[0] ?? "";
  const colour = (name: string) => {
    const hex = new RegExp(`--${name}: (#[0-9a-f]{6});`).exec(block)?.[1];
    if (!hex) throw new Error(`${selector} has no --${name}`);
    return luminance(hex);
  };
  const weak = PAIRS.filter(([text, surface]) => {
    const [dark = 0, light = 0] = [colour(text), colour(surface)].sort((a, b) => a - b);
    return (light + 0.05) / (dark + 0.05) < 4.5;
  });
  expect(weak).toEqual([]);
});
