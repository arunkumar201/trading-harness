import { vi } from "vitest";

/** Stands in for lightweight-charts in tests: jsdom has no canvas to draw on. */

interface FakePoint {
  time: number;
  [field: string]: unknown;
}

interface FakePane {
  series: Set<object>;
}

type CrosshairHandler = (event: { logical?: number }) => void;

const scaleApi = () => ({ applyOptions: vi.fn() });

function makeSeries(type: string, paneOf: () => unknown) {
  const lines: Record<string, unknown>[] = [];
  const series = {
    type,
    data: [] as FakePoint[],
    lines,
    markers: [] as { text: string }[],
    setData: vi.fn((data: FakePoint[]) => {
      series.data = [...data];
    }),
    update: vi.fn((point: FakePoint) => {
      const last = series.data.at(-1);
      if (last && point.time < last.time) throw new Error("Cannot update oldest data");
      if (last?.time === point.time) series.data.pop();
      series.data.push(point);
    }),
    applyOptions: vi.fn(),
    setSeriesOrder: vi.fn(),
    priceScale: scaleApi,
    getPane: paneOf,
    createPriceLine: (options: Record<string, unknown>) => {
      lines.push(options);
      return Object.assign(options, { applyOptions: vi.fn() });
    },
    removePriceLine: (line: Record<string, unknown>) => lines.splice(lines.indexOf(line), 1),
  };
  return series;
}

export type FakeSeries = ReturnType<typeof makeSeries>;

function makeChart() {
  let range = { from: 0, to: 100 };
  const panes: FakePane[] = [{ series: new Set() }];
  const handlers = new Set<CrosshairHandler>();
  const paneApi = {
    setPreserveEmptyPane: vi.fn(),
    setStretchFactor: vi.fn(),
    priceScale: scaleApi,
  };
  const time = {
    applyOptions: vi.fn(),
    width: () => 700,
    fitContent: vi.fn(),
    resetTimeScale: vi.fn(),
    getVisibleLogicalRange: () => range,
    setVisibleLogicalRange: vi.fn((next: typeof range) => {
      range = next;
    }),
  };
  const all = new Set<FakeSeries>();
  return {
    all,
    time,
    remove: vi.fn(),
    applyOptions: vi.fn(),
    timeScale: () => time,
    priceScale: scaleApi,
    panes: () => panes.map(() => paneApi),
    addSeries: (type: string, _options: object, index = 0) => {
      const series = makeSeries(type, () => paneApi);
      const pane = panes[index] ?? { series: new Set() };
      if (!panes.includes(pane)) panes.push(pane);
      pane.series.add(series);
      all.add(series);
      return series;
    },
    removeSeries: (series: FakeSeries) => {
      all.delete(series);
      panes.forEach((pane, i) => {
        if (pane.series.delete(series) && !pane.series.size && i > 0) panes.splice(i, 1);
      });
    },
    subscribeCrosshairMove: (handler: CrosshairHandler) => handlers.add(handler),
    unsubscribeCrosshairMove: (handler: CrosshairHandler) => handlers.delete(handler),
    hover: (logical?: number) =>
      handlers.forEach((handler) => handler(logical === undefined ? {} : { logical })),
  };
}

export type FakeChart = ReturnType<typeof makeChart>;

/** Every chart made since the test began. More than one means the panel rebuilt it. */
export const charts: FakeChart[] = [];

export const createChart = vi.fn(() => {
  const chart = makeChart();
  charts.push(chart);
  return chart;
});

export const createSeriesMarkers = (series: FakeSeries) => ({
  setMarkers: (markers: { text: string }[]) => {
    series.markers = markers;
  },
  detach: vi.fn(),
});

export const createTextWatermark = () => ({ applyOptions: vi.fn(), detach: vi.fn() });

export const CandlestickSeries = "Candlestick";
export const LineSeries = "Line";
export const HistogramSeries = "Histogram";
export const LineStyle = { Dashed: 2 };
export const ColorType = { Solid: "solid" };
export const CrosshairMode = { Normal: 0 };
