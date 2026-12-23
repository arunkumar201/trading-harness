import type {
  IPrimitivePaneRenderer,
  IPrimitivePaneView,
  ISeriesPrimitive,
  ISeriesPrimitiveAxisView,
  Logical,
  SeriesAttachedParameter,
  Time,
} from "lightweight-charts";

import { formatPrice } from "@/lib/format";

import type { ChartModel } from "../chart-model";
import { fade, type ChartColors } from "../colors";
import { describeChange, type Drawing } from "./drawing";
import { shapeOf, type Shape } from "./geometry";

type Canvas = Parameters<IPrimitivePaneRenderer["draw"]>[0];

const DASH = [4, 3];
const DOT = 3;
const LABEL_GAP = 4;

/** Draws what the person drew, over the price. Attached to the price series. */
export class DrawingsPlot implements ISeriesPrimitive<Time> {
  private colors: ChartColors;
  private model: ChartModel | null = null;
  private drawings: readonly Drawing[] = [];
  /** The one being drawn. It follows the pointer or the arrow keys. */
  private draft: Drawing | null = null;
  private host: SeriesAttachedParameter<Time> | null = null;
  private labels: readonly ISeriesPrimitiveAxisView[] = [];
  private readonly views: readonly IPrimitivePaneView[] = [
    { zOrder: () => "top", renderer: () => ({ draw: (target) => this.draw(target) }) },
  ];

  constructor(colors: ChartColors) {
    this.colors = colors;
  }

  attached(host: SeriesAttachedParameter<Time>): void {
    this.host = host;
  }

  detached(): void {
    this.host = null;
  }

  paneViews(): readonly IPrimitivePaneView[] {
    return this.views;
  }

  priceAxisViews(): readonly ISeriesPrimitiveAxisView[] {
    return this.labels;
  }

  setModel(model: ChartModel): void {
    this.model = model;
    this.host?.requestUpdate();
  }

  setColors(colors: ChartColors): void {
    this.colors = colors;
    this.host?.requestUpdate();
  }

  setDrawings(drawings: readonly Drawing[]): void {
    this.drawings = drawings;
    this.labels = drawings.flatMap((drawing) =>
      drawing.kind === "level" ? [this.label(drawing.price)] : [],
    );
    this.host?.requestUpdate();
  }

  setDraft(draft: Drawing | null): void {
    this.draft = draft;
    this.host?.requestUpdate();
  }

  private label(price: number): ISeriesPrimitiveAxisView {
    return {
      coordinate: () => this.host?.series.priceToCoordinate(price) ?? -100,
      text: () => formatPrice(price),
      textColor: () => this.colors.surface,
      backColor: () => this.colors.text,
    };
  }

  private draw(target: Canvas): void {
    target.useMediaCoordinateSpace(({ context, mediaSize }) => {
      context.save();
      for (const drawing of this.drawings) this.drawOne(context, mediaSize.width, drawing);
      if (this.draft) {
        context.setLineDash(DASH);
        this.drawOne(context, mediaSize.width, this.draft);
      }
      context.restore();
    });
  }

  private drawOne(context: CanvasRenderingContext2D, width: number, drawing: Drawing): void {
    const { model } = this;
    const shape = model && shapeOf(drawing, model.bars, model.timeframe);
    if (!shape) return;
    context.strokeStyle = this.colors.text;
    context.fillStyle = this.colors.text;
    if (shape.kind === "level") {
      const y = this.y(shape.price);
      if (y === null) return;
      context.lineWidth = 1;
      line(context, 0, y, width, y);
      return;
    }
    this.drawBetween(context, shape);
  }

  private drawBetween(
    context: CanvasRenderingContext2D,
    { kind, from, to }: Exclude<Shape, { kind: "level" }>,
  ): void {
    const [x1, y1, x2, y2] = [
      this.x(from.index),
      this.y(from.price),
      this.x(to.index),
      this.y(to.price),
    ];
    if (x1 === null || y1 === null || x2 === null || y2 === null) return;
    if (kind === "trend") {
      context.lineWidth = 2;
      line(context, x1, y1, x2, y2);
      for (const [x, y] of [
        [x1, y1],
        [x2, y2],
      ] as const) {
        context.beginPath();
        context.arc(x, y, DOT, 0, 2 * Math.PI);
        context.fill();
      }
      return;
    }
    const left = Math.min(x1, x2);
    const top = Math.min(y1, y2);
    const box = [left, top, Math.abs(x2 - x1), Math.abs(y2 - y1)] as const;
    context.lineWidth = 1;
    context.strokeRect(...box);
    context.fillStyle = fade(this.colors.text, 0.08);
    // A colour that can't be made see-through would hide the candles.
    if (context.fillStyle !== context.strokeStyle) context.fillRect(...box);
    context.fillStyle = this.colors.text;
    context.font = `11px ${this.colors.font}`;
    context.textBaseline = "bottom";
    context.fillText(describeChange(from.price, to.price), left, top - LABEL_GAP);
  }

  /** The library draws only the bars in view but can tell the place of any of them. */
  private x(index: number): number | null {
    return this.host?.chart.timeScale().logicalToCoordinate(index as Logical) ?? null;
  }

  private y(price: number): number | null {
    return this.host?.series.priceToCoordinate(price) ?? null;
  }
}

function line(
  context: CanvasRenderingContext2D,
  x1: number,
  y1: number,
  x2: number,
  y2: number,
): void {
  context.beginPath();
  context.moveTo(x1, y1);
  context.lineTo(x2, y2);
  context.stroke();
}
