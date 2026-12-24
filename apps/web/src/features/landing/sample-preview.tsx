import { CheckCircle2Icon, FlaskConicalIcon, ShieldAlertIcon, SparklesIcon } from "lucide-react";
import { useId, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

interface SampleStock {
  symbol: string;
  name: string;
  sector: string;
  last: number;
  changePct: number;
  regime: string;
  ma20: number;
  candles: readonly [open: number, close: number, low: number, high: number][];
  claim: string;
  sourceTitle: string;
}

/** Invented companies: nothing here may read as a claim about a real one. */
const DEFAULT_STOCK: SampleStock = {
  symbol: "ZELQORA",
  name: "Zelqora Energy",
  sector: "Energy & Telecom",
  last: 2847.4,
  changePct: 1.38,
  regime: "Trend · Normal vol (14.6%)",
  ma20: 2794.2,
  candles: [
    [34, 44, 28, 49],
    [44, 40, 35, 48],
    [40, 56, 37, 60],
    [56, 51, 46, 59],
    [51, 67, 48, 72],
    [67, 63, 57, 71],
    [63, 79, 60, 84],
    [79, 75, 69, 83],
    [75, 92, 72, 97],
    [92, 87, 81, 95],
    [87, 106, 84, 111],
    [106, 116, 102, 121],
  ],
  claim: "Retail and digital segment EBITDA margin expanded 90 bps YoY in Q3 filing.",
  sourceTitle: "Invented filing · Q3 results",
};

const SAMPLE_STOCKS: readonly SampleStock[] = [
  DEFAULT_STOCK,
  {
    symbol: "NIMBARRA",
    name: "Nimbarra Software",
    sector: "IT Services",
    last: 4118.85,
    changePct: -0.64,
    regime: "Range · Low vol (11.2%)",
    ma20: 4136.5,
    candles: [
      [96, 88, 82, 100],
      [88, 94, 85, 98],
      [94, 84, 79, 97],
      [84, 89, 81, 93],
      [89, 77, 72, 91],
      [77, 83, 74, 87],
      [83, 72, 68, 86],
      [72, 79, 69, 84],
      [79, 71, 65, 82],
      [71, 76, 67, 80],
      [76, 68, 63, 78],
      [68, 73, 64, 77],
    ],
    claim: "North America BFSI deal ramp-up offset seasonal furlough drag in constant currency.",
    sourceTitle: "Invented call · Transcript",
  },
  {
    symbol: "KAVERIN",
    name: "Kaverin Finance",
    sector: "Private Banking",
    last: 1742.15,
    changePct: 0.92,
    regime: "Trend · Normal vol (13.1%)",
    ma20: 1711.8,
    candles: [
      [42, 48, 38, 52],
      [48, 45, 40, 51],
      [45, 55, 43, 59],
      [55, 61, 52, 65],
      [61, 58, 53, 64],
      [58, 69, 55, 74],
      [69, 66, 61, 73],
      [66, 78, 64, 82],
      [78, 84, 74, 88],
      [84, 81, 76, 87],
      [81, 95, 79, 100],
      [95, 102, 92, 107],
    ],
    claim: "Deposit growth outpaced loan book expansion, easing credit-deposit ratio by 140 bps.",
    sourceTitle: "Invented filing · Quarterly update",
  },
  {
    symbol: "OSTRIVANE",
    name: "Ostrivane Systems",
    sector: "IT Services",
    last: 1864.5,
    changePct: 1.14,
    regime: "Trend · Elevated vol (18.4%)",
    ma20: 1829.4,
    candles: [
      [38, 46, 33, 50],
      [46, 52, 42, 56],
      [52, 47, 41, 55],
      [47, 59, 45, 64],
      [59, 55, 49, 63],
      [55, 68, 52, 72],
      [68, 74, 64, 79],
      [74, 70, 65, 78],
      [70, 86, 68, 91],
      [86, 91, 82, 96],
      [91, 88, 83, 95],
      [88, 104, 86, 109],
    ],
    claim: "FY guidance revised upward by 50 bps on discretionary European manufacturing wins.",
    sourceTitle: "Invented press release · Guidance",
  },
];

const MAX_ORDER_INR = 200_000;
const QUANTITIES = [10, 25, 75] as const;

function formatInr(amount: number): string {
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: 2,
  }).format(amount);
}

/** Interactive simulated workspace preview for the landing hero. Clearly marked as sample data. */
export function SampleWorkspacePreview() {
  const headingId = useId();
  const [selectedSymbol, setSelectedSymbol] = useState<string>(DEFAULT_STOCK.symbol);
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState<number>(25);

  const stock = SAMPLE_STOCKS.find((item) => item.symbol === selectedSymbol) ?? DEFAULT_STOCK;
  const orderValue = stock.last * quantity;
  const estCharges = Math.round(orderValue * 0.0011 * 100) / 100;
  const withinLimit = orderValue <= MAX_ORDER_INR;
  const isUp = stock.changePct >= 0;

  return (
    <section
      aria-labelledby={headingId}
      className="overflow-hidden rounded-2xl border border-border bg-card text-card-foreground shadow-[0_18px_42px_-20px_color-mix(in_srgb,var(--foreground)_16%,transparent)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border bg-muted/60 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <Badge variant="sample" className="gap-1">
            <FlaskConicalIcon aria-hidden className="size-3" />
            Sample preview
          </Badge>
          <span id={headingId} className="text-xs font-medium text-muted-foreground">
            Simulated NSE paper session
          </span>
        </div>
        <span className="num text-xs text-muted-foreground">IST 15:15 · Paper ledger</span>
      </div>

      <div
        role="tablist"
        aria-label="Invented companies"
        className="flex flex-wrap gap-1.5 border-b border-border px-4 py-2.5"
      >
        {SAMPLE_STOCKS.map((item) => {
          const active = item.symbol === stock.symbol;
          const up = item.changePct >= 0;
          return (
            <button
              key={item.symbol}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setSelectedSymbol(item.symbol)}
              className={cn(
                "flex items-center gap-2 rounded-md border px-2.5 py-1 text-xs font-medium transition-colors focus-visible:ring-2 focus-visible:ring-ring",
                active
                  ? "border-primary/40 bg-accent text-foreground"
                  : "border-transparent bg-transparent text-muted-foreground hover:bg-muted hover:text-foreground",
              )}
            >
              <span>{item.symbol}</span>
              <span className={cn("num", up ? "text-up" : "text-down")}>
                {up ? "+" : ""}
                {item.changePct.toFixed(2)}%
              </span>
            </button>
          );
        })}
      </div>

      <div className="grid gap-4 p-4 sm:grid-cols-[1.35fr_1fr]">
        <div className="flex flex-col justify-between gap-4">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <span className="text-base font-semibold tracking-tight">{stock.symbol}</span>
                <span className="text-xs text-muted-foreground">{stock.sector}</span>
              </div>
              <p className="text-xs text-muted-foreground">{stock.name} · Invented company</p>
            </div>
            <div className="text-right">
              <div className="num text-lg font-semibold">{formatInr(stock.last)}</div>
              <div className={cn("num text-xs font-medium", isUp ? "text-up" : "text-down")}>
                {isUp ? "+" : ""}
                {stock.changePct.toFixed(2)}% vs prev close
              </div>
            </div>
          </div>

          <div className="rounded-lg border border-border bg-background/70 p-3">
            <div className="mb-2 flex items-center justify-between text-xs text-muted-foreground">
              <span>{stock.regime}</span>
              <span className="num">SMA 20: {formatInr(stock.ma20)}</span>
            </div>
            <PreviewCandleChart candles={stock.candles} />
          </div>

          <div className="rounded-lg border border-border bg-muted/40 p-3">
            <div className="mb-1 flex items-center justify-between gap-2 text-xs">
              <span className="inline-flex items-center gap-1.5 font-medium text-foreground">
                <SparklesIcon aria-hidden className="size-3.5 text-primary" />
                Sample research claim
              </span>
              <span className="text-muted-foreground">{stock.sourceTitle}</span>
            </div>
            <p className="text-xs leading-relaxed text-muted-foreground">{stock.claim}</p>
          </div>
        </div>

        <div className="flex flex-col justify-between gap-3 rounded-xl border border-border bg-background p-3.5">
          <div className="grid gap-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold tracking-tight">Paper order check</span>
              <Badge variant="outline">NSE Cash</Badge>
            </div>

            <div className="grid grid-cols-2 gap-1 rounded-md border border-border bg-muted/50 p-1">
              {(["BUY", "SELL"] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setSide(option)}
                  aria-pressed={side === option}
                  className={cn(
                    "rounded-sm py-1 text-xs font-medium transition-colors",
                    side === option
                      ? option === "BUY"
                        ? "bg-up-fill text-up"
                        : "bg-down-fill text-down"
                      : "text-muted-foreground hover:text-foreground",
                  )}
                >
                  {option}
                </button>
              ))}
            </div>

            <div className="grid gap-1.5">
              <span className="text-xs text-muted-foreground">Sample quantity (shares)</span>
              <div className="grid grid-cols-3 gap-1.5">
                {QUANTITIES.map((qty) => (
                  <Button
                    key={qty}
                    type="button"
                    size="xs"
                    variant={quantity === qty ? "default" : "outline"}
                    onClick={() => setQuantity(qty)}
                    aria-pressed={quantity === qty}
                    className="num"
                  >
                    {qty}
                  </Button>
                ))}
              </div>
            </div>

            <dl className="grid gap-1.5 border-t border-border pt-2.5 text-xs">
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Order value</dt>
                <dd className="num font-medium">{formatInr(orderValue)}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Est. STT &amp; charges</dt>
                <dd className="num text-muted-foreground">{formatInr(estCharges)}</dd>
              </div>
              <div className="flex items-center justify-between">
                <dt className="text-muted-foreground">Max order limit</dt>
                <dd className="num text-muted-foreground">{formatInr(MAX_ORDER_INR)}</dd>
              </div>
            </dl>
          </div>

          <div
            role="status"
            className={cn(
              "flex items-start gap-2 rounded-lg border p-2.5 text-xs",
              withinLimit
                ? "border-up/30 bg-up-fill text-up"
                : "border-warning/35 bg-warning-fill text-warning",
            )}
          >
            {withinLimit ? (
              <CheckCircle2Icon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
            ) : (
              <ShieldAlertIcon aria-hidden className="mt-0.5 size-3.5 shrink-0" />
            )}
            <span>
              {withinLimit
                ? `Risk check passed: ${side} ${quantity} ${stock.symbol} fits inside paper limits.`
                : `Blocked by risk engine: ${formatInr(orderValue)} exceeds ₹2,00,000 order cap.`}
            </span>
          </div>
        </div>
      </div>
    </section>
  );
}

function PreviewCandleChart({ candles }: { candles: readonly [number, number, number, number][] }) {
  const maPath = candles
    .map(([open, close], index) => {
      const x = 18 + index * 27;
      const mid = 128 - (open + close) / 2;
      return `${index === 0 ? "M" : "L"} ${x} ${mid.toFixed(1)}`;
    })
    .join(" ");

  return (
    <svg
      role="img"
      aria-label="Sample 12-session candlestick preview with 20-period moving average"
      viewBox="0 0 340 128"
      className="h-28 w-full"
    >
      <line x1="0" y1="32" x2="340" y2="32" className="stroke-border" strokeDasharray="3 3" />
      <line x1="0" y1="64" x2="340" y2="64" className="stroke-border" strokeDasharray="3 3" />
      <line x1="0" y1="96" x2="340" y2="96" className="stroke-border" strokeDasharray="3 3" />
      <path d={maPath} fill="none" stroke="var(--chart-ma-slow)" strokeWidth="1.75" />
      {candles.map(([open, close, low, high], index) => {
        const x = 12 + index * 27;
        const up = close >= open;
        const yTop = 128 - Math.max(open, close);
        const bodyH = Math.max(4, Math.abs(close - open));
        return (
          <g key={x}>
            <line
              x1={x + 6}
              x2={x + 6}
              y1={128 - high}
              y2={128 - low}
              stroke={up ? "var(--up)" : "var(--down)"}
              strokeWidth="1.5"
            />
            <rect
              x={x}
              width="12"
              y={yTop}
              height={bodyH}
              rx="1.5"
              fill={up ? "var(--up)" : "var(--down)"}
            />
          </g>
        );
      })}
    </svg>
  );
}
