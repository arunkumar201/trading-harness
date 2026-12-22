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

/** The canvas can't use CSS variables, so their current values are read here. */
export function readColors(root: HTMLElement = document.documentElement): ChartColors {
  const style = getComputedStyle(root);
  const read = (name: string) => style.getPropertyValue(name).trim();
  return {
    surface: read("--card"),
    text: read("--foreground"),
    mutedText: read("--muted-foreground"),
    grid: read("--border"),
    crosshair: read("--input"),
    primary: read("--primary"),
    up: read("--up"),
    down: read("--down"),
    fast: read("--chart-ma-fast"),
    slow: read("--chart-ma-slow"),
    long: read("--chart-ma-long"),
    font: getComputedStyle(document.body).fontFamily,
  };
}

/** `alpha` is 0 to 1. The variables are #rrggbb; anything else is returned as it is. */
export function fade(color: string, alpha: number): string {
  if (!/^#[\da-f]{6}$/i.test(color)) return color;
  return `${color}${Math.round(alpha * 255)
    .toString(16)
    .padStart(2, "0")}`;
}

/** Calls back when the theme class on <html> changes. */
export function watchTheme(onChange: () => void): () => void {
  const observer = new MutationObserver(onChange);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}
