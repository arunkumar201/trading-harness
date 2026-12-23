import { afterEach, describe, expect, it, vi } from "vitest";

import { fade, readColors, watchTheme } from "./colors";
import { day, ist, makeBar } from "./fixtures";
import { formatCrosshairTime, formatTick, toChartTime } from "./time";
import { carryRange, revealBar, zoomRange } from "./view-range";

const bars = (from: number, to: number) =>
  Array.from({ length: to - from + 1 }, (_, i) => makeBar(from + i, 1));

describe("carryRange", () => {
  it("keeps the newest bar in view", () => {
    expect(carryRange({ from: 5, to: 12 }, bars(1, 10), bars(1, 12))).toEqual({ from: 7, to: 14 });
  });

  it("keeps the same bars in view when the person had scrolled back", () => {
    // The new history starts three bars earlier and ends one bar later.
    expect(carryRange({ from: 2, to: 6 }, bars(4, 13), bars(1, 14))).toEqual({ from: 5, to: 9 });
  });
});

it("zoomRange holds the right edge and stops at a few bars", () => {
  expect(zoomRange({ from: 0, to: 100 }, 0.5)).toEqual({ from: 50, to: 100 });
  expect(zoomRange({ from: 94, to: 100 }, 0.1)).toEqual({ from: 95, to: 100 });
});

it("revealBar slides only as far as the bar needs", () => {
  const range = { from: 10, to: 20 };
  expect(revealBar(range, 15)).toBe(range);
  expect(revealBar(range, 7)).toEqual({ from: 7, to: 17 });
  expect(revealBar(range, 24)).toEqual({ from: 14, to: 24 });
});

describe("times", () => {
  it("shows intraday times in IST", () => {
    const time = toChartTime(ist("2026-12-22T09:15"), "15m");
    expect(formatCrosshairTime(time, "15m")).toMatch(/22 Dec.*09:15/);
    expect(formatTick(time, 3)).toBe("09:15");
  });

  it("keeps daily bars on their own date", () => {
    const time = toChartTime(day("2026-12-22"), "1d");
    expect(formatCrosshairTime(time, "1d")).toMatch(/Tue.*22 Dec.*2026/);
    expect(formatTick(time, 2)).toBe("22");
  });
});

describe("colours", () => {
  afterEach(() => {
    document.documentElement.removeAttribute("class");
    document.documentElement.removeAttribute("style");
  });

  it("reads the CSS variables and fades hex colours only", () => {
    document.documentElement.style.setProperty("--up", " #0a6b4a");
    expect(readColors().up).toBe("#0a6b4a");
    expect(fade("#0a6b4a", 0.5)).toBe("#0a6b4a80");
    expect(fade("red", 0.5)).toBe("red");
  });

  it("hears a change of theme until it is stopped", async () => {
    const onChange = vi.fn();
    const stop = watchTheme(onChange);
    document.documentElement.classList.add("dark");
    await vi.waitFor(() => expect(onChange).toHaveBeenCalledTimes(1));
    stop();
    document.documentElement.classList.remove("dark");
    await Promise.resolve();
    expect(onChange).toHaveBeenCalledTimes(1);
  });
});
