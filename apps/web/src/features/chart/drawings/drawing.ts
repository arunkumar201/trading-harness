import { formatPercent, formatPrice, formatSignedPrice } from "@/lib/format";
import type { DrawingKind } from "@/workspace/preferences";

import { DAY, formatCrosshairTime, toChartTime } from "../time";

/** A place on the chart that means the same at any zoom and on any screen. Time is Unix seconds. */
export interface Point {
  time: number;
  price: number;
}

/** What a person drew. A level has no time: it is one price on every bar. */
export type Drawing =
  | { id: string; kind: "level"; price: number }
  | { id: string; kind: "trend" | "range"; from: Point; to: Point };

export const DRAWING_NAME: Record<DrawingKind, string> = {
  trend: "Trend line",
  level: "Level",
  range: "Range",
};

const isPrice = (value: unknown): value is number =>
  typeof value === "number" && Number.isFinite(value) && value > 0;

function readPoint(value: unknown): Point | null {
  if (typeof value !== "object" || value === null) return null;
  const { time, price } = value as Partial<Record<keyof Point, unknown>>;
  return typeof time === "number" && Number.isFinite(time) && isPrice(price)
    ? { time, price }
    : null;
}

/** Reads one saved drawing. Null when it is broken or of a kind this version doesn't have. */
export function readDrawing(value: unknown): Drawing | null {
  if (typeof value !== "object" || value === null) return null;
  const { id, kind, price, from, to } = value as Record<string, unknown>;
  if (typeof id !== "string") return null;
  if (kind === "level") return isPrice(price) ? { id, kind, price } : null;
  if (kind !== "trend" && kind !== "range") return null;
  const start = readPoint(from);
  const end = readPoint(to);
  return start && end ? { id, kind, from: start, to: end } : null;
}

/** Daily and weekly bars carry midnight UTC, when nothing trades, so those points show no clock. */
export const isWholeDay = (time: number): boolean => time % DAY === 0;

export function describePoint({ time, price }: Point): string {
  const timeframe = isWholeDay(time) ? "1d" : "1m";
  return `${formatCrosshairTime(toChartTime(time, timeframe), timeframe)} at ${formatPrice(price)}`;
}

export function describeDrawing(drawing: Drawing): string {
  if (drawing.kind === "level") return `Level at ${formatPrice(drawing.price)}`;
  const { kind, from, to } = drawing;
  return `${DRAWING_NAME[kind]} from ${describePoint(from)} to ${describePoint(to)}`;
}

/** How far a range goes from its first price to its second. */
export function describeChange(from: number, to: number): string {
  return `${formatSignedPrice(to - from)} (${formatPercent(((to - from) / from) * 100)})`;
}
