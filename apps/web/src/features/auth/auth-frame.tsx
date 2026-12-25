import {
  ChartCandlestickIcon,
  HistoryIcon,
  MoonIcon,
  ShieldCheckIcon,
  SunIcon,
} from "lucide-react";
import { type ReactNode, useId } from "react";

import { PlaceLink } from "@/components/place-link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { usePreferences } from "@/workspace/preferences";
import { useDark } from "@/workspace/theme";

const FACTS = [
  [
    ChartCandlestickIcon,
    "NSE and BSE in one workspace",
    "Charts, screeners, corporate filings, and forecasts with IST exchange calendars.",
  ],
  [
    ShieldCheckIcon,
    "Deterministic risk limits",
    "No order can reach a real broker, and code-enforced limits check every ticket.",
  ],
  [
    HistoryIcon,
    "Verifiable audit trail",
    "Orders, research runs, sign-ins, and limit changes are recorded in sequence.",
  ],
] as const;

/** Around every screen on the way in: who we are on the left, one question on the right. */
export function AuthFrame({
  title,
  lead,
  children,
  footer,
}: {
  title: string;
  lead?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  const id = useId();
  const dark = useDark();
  const setTheme = usePreferences((state) => state.setTheme);
  return (
    <div className="grid min-h-dvh bg-background lg:grid-cols-[minmax(22rem,5fr)_7fr]">
      <aside
        aria-label="About Trading harness"
        className="relative hidden flex-col justify-between overflow-hidden border-r border-border bg-card p-10 lg:flex"
      >
        <div className="flex items-center justify-between gap-3">
          <Wordmark />
          <Badge variant="outline">Paper trading</Badge>
        </div>
        <div className="relative z-10 grid gap-8">
          <div className="grid gap-2">
            <p className="max-w-sm text-2xl leading-tight font-semibold tracking-tight text-balance">
              Research, test, and paper trade Indian equities.
            </p>
            <p className="max-w-sm text-sm leading-relaxed text-muted-foreground">
              India first on NSE and BSE, architected for multi-market expansion.
            </p>
          </div>
          <ul className="grid gap-5">
            {FACTS.map(([Icon, what, more]) => (
              <li key={what} className="flex gap-3">
                <span className="grid size-8 shrink-0 place-items-center rounded-lg border border-border bg-background text-primary">
                  <Icon aria-hidden className="size-4" strokeWidth={1.75} />
                </span>
                <span>
                  <span className="block text-sm font-medium">{what}</span>
                  <span className="block text-xs leading-relaxed text-muted-foreground">
                    {more}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
        <Candles />
      </aside>
      <div className="flex min-w-0 flex-col">
        <header className="flex h-14 items-center justify-between px-4 sm:px-6">
          <span className="lg:invisible">
            <Wordmark />
          </span>
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={() => setTheme(dark ? "light" : "dark")}
            aria-label={dark ? "Use the light theme" : "Use the dark theme"}
          >
            {dark ? <SunIcon aria-hidden /> : <MoonIcon aria-hidden />}
          </Button>
        </header>
        <main
          aria-labelledby={`${id}-title`}
          className="flex flex-1 flex-col items-center justify-center px-4 pt-4 pb-12 sm:px-6"
        >
          <div className="grid w-full max-w-md gap-6 rounded-xl border border-border bg-card p-6 shadow-xs sm:p-7">
            <div className="grid gap-1.5">
              <h1
                id={`${id}-title`}
                className="text-xl font-semibold tracking-tight text-balance text-card-foreground"
              >
                {title}
              </h1>
              {lead && <div className="text-sm text-muted-foreground">{lead}</div>}
            </div>
            {children}
            {footer && (
              <div className="border-t border-border pt-4 text-sm text-muted-foreground">
                {footer}
              </div>
            )}
          </div>
        </main>
        <nav
          aria-label="Notices"
          className="flex flex-wrap justify-center gap-x-4 gap-y-1 px-4 pb-6 text-xs text-muted-foreground"
        >
          <PlaceLink to="/legal/risk" className="text-inherit">
            Risk notice
          </PlaceLink>
          <PlaceLink to="/legal/terms" className="text-inherit">
            Terms
          </PlaceLink>
          <PlaceLink to="/legal/privacy" className="text-inherit">
            Privacy
          </PlaceLink>
        </nav>
      </div>
    </div>
  );
}

export function Wordmark() {
  return (
    <span className="flex items-center gap-2 font-semibold tracking-tight">
      <span className="grid size-6 place-items-center rounded-md bg-primary text-primary-foreground">
        <ChartCandlestickIcon aria-hidden className="size-4" strokeWidth={1.75} />
      </span>
      Trading harness
    </span>
  );
}

// Open, close, low and high of candles that stand for nothing.
const CANDLES = [
  [40, 58, 34, 64],
  [58, 50, 44, 63],
  [50, 72, 46, 78],
  [72, 66, 58, 80],
  [66, 88, 62, 92],
  [88, 78, 70, 95],
  [78, 104, 74, 110],
  [104, 96, 88, 112],
  [96, 122, 92, 128],
  [122, 114, 106, 130],
  [114, 138, 108, 146],
  [138, 152, 130, 158],
] as const;

function Candles() {
  return (
    <svg
      aria-hidden
      viewBox="0 0 480 170"
      className="pointer-events-none -mx-10 -mb-10 text-primary opacity-25"
    >
      {CANDLES.map(([open, close, low, high], i) => {
        const x = 24 + i * 38;
        return (
          <g key={x} stroke="currentColor" strokeWidth="1.5">
            <line x1={x + 8} x2={x + 8} y1={170 - high} y2={170 - low} />
            <rect
              x={x}
              width="16"
              y={170 - Math.max(open, close)}
              height={Math.abs(close - open)}
              rx="1.5"
              className={close > open ? "fill-current" : "fill-card"}
            />
          </g>
        );
      })}
    </svg>
  );
}
