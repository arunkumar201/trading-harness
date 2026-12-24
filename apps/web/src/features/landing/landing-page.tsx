import {
  ActivityIcon,
  ArrowRightIcon,
  BotIcon,
  Building2Icon,
  ChartCandlestickIcon,
  CheckIcon,
  Globe2Icon,
  HistoryIcon,
  KeyRoundIcon,
  LayersIcon,
  MoonIcon,
  ScaleIcon,
  ShieldCheckIcon,
  SunIcon,
  TicketPlusIcon,
} from "lucide-react";
import { type CSSProperties, useId, useState } from "react";

import { useSession } from "@/api/queries";
import { PlaceLink } from "@/components/place-link";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { signInOf, signInPath } from "@/lib/route";
import { usePreferences } from "@/workspace/preferences";
import { useDark } from "@/workspace/theme";

import { SampleWorkspacePreview } from "./sample-preview";

const LANDING_THEME_CHOSEN = "harness.landing-theme-chosen";

const LIGHT_VARS: Record<string, string> = {
  "--background": "oklch(1 0 0)",
  "--foreground": "oklch(0.4202 0 0)",
  "--card": "oklch(1 0 0)",
  "--card-foreground": "oklch(0.4202 0 0)",
  "--popover": "oklch(1 0 0)",
  "--popover-foreground": "oklch(0.4202 0 0)",
  "--primary": "oklch(0.7347 0.1109 81.9404)",
  "--primary-foreground": "oklch(0.2002 0 0)",
  "--link": "oklch(0.4202 0 0)",
  "--secondary": "oklch(0.9551 0 0)",
  "--secondary-foreground": "oklch(0.4202 0 0)",
  "--muted": "oklch(0.9551 0 0)",
  "--muted-foreground": "oklch(0.48 0 0)",
  "--accent": "oklch(0.9192 0.0252 81.1223)",
  "--accent-foreground": "oklch(0.3485 0 0)",
  "--destructive": "oklch(0.5136 0.1934 25.9249)",
  "--destructive-foreground": "oklch(1 0 0)",
  "--border": "oklch(0.8203 0 0)",
  "--input": "oklch(0.8203 0 0)",
  "--ring": "oklch(0.7347 0.1109 81.9404)",
  "--up": "#0b6b49",
  "--up-fill": "#e3f4ec",
  "--down": "#b32d1e",
  "--down-fill": "#fbe9e7",
  "--warning": "#7a4b00",
  "--warning-fill": "#fdf0d5",
  "--info": "#15558c",
  "--info-fill": "#e6f0fa",
  "--sample": "#704900",
  "--sample-fill": "#fbe9c0",
  "--chart-ma-fast": "#a05a00",
  "--chart-ma-slow": "#3f5fb8",
  colorScheme: "light",
};

const DARK_VARS: Record<string, string> = {
  "--background": "oklch(0.1591 0 0)",
  "--foreground": "oklch(0.9612 0 0)",
  "--card": "oklch(0.2002 0 0)",
  "--card-foreground": "oklch(0.9612 0 0)",
  "--popover": "oklch(0.235 0 0)",
  "--popover-foreground": "oklch(0.9612 0 0)",
  "--primary": "oklch(0.7347 0.1109 81.9404)",
  "--primary-foreground": "oklch(0 0 0)",
  "--link": "oklch(0.7347 0.1109 81.9404)",
  "--secondary": "oklch(0.252 0 0)",
  "--secondary-foreground": "oklch(0.9189 0 0)",
  "--muted": "oklch(0.2134 0 0)",
  "--muted-foreground": "oklch(0.6797 0 0)",
  "--accent": "oklch(0.26 0 0)",
  "--accent-foreground": "oklch(0.9612 0 0)",
  "--destructive": "oklch(0.7 0.16 26.1033)",
  "--destructive-foreground": "oklch(0.15 0 0)",
  "--border": "oklch(0.3012 0 0)",
  "--input": "oklch(0.329 0 0)",
  "--ring": "oklch(0.7347 0.1109 81.9404)",
  "--up": "#4cc99b",
  "--up-fill": "#0d2920",
  "--down": "#f08575",
  "--down-fill": "#2e1412",
  "--warning": "#f0b44c",
  "--warning-fill": "#2e220c",
  "--info": "#72b8f2",
  "--info-fill": "#102336",
  "--sample": "#f2be59",
  "--sample-fill": "#33260c",
  "--chart-ma-fast": "#f0a94e",
  "--chart-ma-slow": "#8fabf5",
  colorScheme: "dark",
};

function readLandingThemeChosen(): boolean {
  try {
    return sessionStorage.getItem(LANDING_THEME_CHOSEN) === "1";
  } catch {
    return false;
  }
}

const RISK_RULES = [
  ["Order value ceiling", "Every ticket capped before fill simulation", "Enforced"],
  ["Single-position & sector cap", "Concentration bounds checked on portfolio NAV", "Enforced"],
  ["Daily loss & drawdown stop", "Automatic halt plus manual kill switch", "Enforced"],
  ["Whole-paise Decimal ledger", "Zero floating-point rounding drift in charges", "Enforced"],
] as const;

const RESEARCH_CLAIMS = [
  {
    side: "FOR",
    tone: "up" as const,
    agent: "Filings Analyst",
    text: "Operating cash flow conversion held at 1.12x trailing EBITDA across four quarters.",
    source: "NSE Annual Disclosure",
  },
  {
    side: "AGAINST",
    tone: "down" as const,
    agent: "Risk Reviewer",
    text: "Working capital cycle lengthened by 11 days following dealer inventory build.",
    source: "Quarterly Balance Sheet",
  },
  {
    side: "FILTERED",
    tone: "warning" as const,
    agent: "Provenance Guard",
    text: "Unverified blog target price removed from committee summary before scoring.",
    source: "Policy Check",
  },
] as const;

const BACKTEST_METRICS = [
  ["Net CAGR (after charges)", "14.8%", "up"],
  ["Cost drag (STT + GST + stamp)", "1.14%", "neutral"],
  ["Max peak-to-trough drawdown", "-11.4%", "down"],
  ["Walk-forward out-of-sample folds", "6 / 6", "neutral"],
] as const;

export function LandingPage() {
  const heroHeadingId = useId();
  const capabilitiesHeadingId = useId();
  const roadmapHeadingId = useId();
  const session = useSession().data;
  const dark = useDark();
  const setTheme = usePreferences((state) => state.setTheme);
  // Landing opens on a crisp light editorial surface by default until the visitor chooses dark.
  const [defaultLight, setDefaultLight] = useState(() => !readLandingThemeChosen());
  const effectiveDark = defaultLight ? false : dark;

  const toggleTheme = () => {
    const nextDark = !effectiveDark;
    setDefaultLight(false);
    try {
      sessionStorage.setItem(LANDING_THEME_CHOSEN, "1");
    } catch {
      // Storage unavailable: local state still toggles for this view.
    }
    setTheme(nextDark ? "dark" : "light");
  };

  const setupOpen = session?.setup === "open";
  const canOpenWorkspace = Boolean(session && (session.authenticated || !session.required));
  const orgSignIn = session?.organisation?.slug
    ? signInOf(session.organisation.slug)
    : signInPath();

  const primaryCta = setupOpen
    ? { label: "Create first admin workspace", to: "/setup" }
    : canOpenWorkspace
      ? { label: "Open Workspace", to: "/workspace" }
      : { label: "Sign in", to: orgSignIn };

  return (
    <div
      data-surface={effectiveDark ? "dark" : "light"}
      style={(effectiveDark ? DARK_VARS : LIGHT_VARS) as CSSProperties}
      className="min-h-dvh bg-background text-foreground antialiased"
    >
      <header className="sticky top-0 z-30 border-b border-border bg-background/90 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-6">
            <span className="flex items-center gap-2.5 text-base font-semibold tracking-tight">
              <span className="grid size-7 place-items-center rounded-md bg-primary text-primary-foreground">
                <ChartCandlestickIcon aria-hidden className="size-4" strokeWidth={1.75} />
              </span>
              <span>Trading harness</span>
            </span>
            <nav
              aria-label="Platform sections"
              className="hidden items-center gap-5 text-sm text-muted-foreground md:flex"
            >
              <a
                href="#architecture"
                className="transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              >
                Capabilities
              </a>
              <a
                href="#coverage"
                className="transition-colors hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
              >
                Markets &amp; Security
              </a>
              <PlaceLink
                to="/legal/risk"
                plain
                className="text-muted-foreground transition-colors hover:text-foreground"
              >
                Risk notice
              </PlaceLink>
            </nav>
          </div>

          <div className="flex items-center gap-2">
            <Button
              type="button"
              variant="ghost"
              size="icon-sm"
              onClick={toggleTheme}
              aria-label={effectiveDark ? "Use the light theme" : "Use the dark theme"}
            >
              {effectiveDark ? (
                <SunIcon aria-hidden className="size-4" strokeWidth={1.75} />
              ) : (
                <MoonIcon aria-hidden className="size-4" strokeWidth={1.75} />
              )}
            </Button>

            {canOpenWorkspace && setupOpen && (
              <Button asChild variant="outline" size="sm" className="hidden sm:inline-flex">
                <PlaceLink to="/workspace" plain>
                  Open Workspace
                </PlaceLink>
              </Button>
            )}

            <Button asChild variant="outline" size="sm" className="hidden sm:inline-flex">
              <PlaceLink to="/join" plain>
                Join with invitation
              </PlaceLink>
            </Button>

            <Button asChild size="sm">
              <PlaceLink to={primaryCta.to} plain>
                {primaryCta.label}
              </PlaceLink>
            </Button>
          </div>
        </div>
      </header>

      <main>
        {/* Asymmetric split hero — zero centered cliché */}
        <section
          aria-labelledby={heroHeadingId}
          className="mx-auto grid max-w-7xl items-center gap-10 px-4 pt-10 pb-16 sm:px-6 lg:grid-cols-[5fr_7fr] lg:gap-12 lg:px-8 lg:pt-16 lg:pb-24"
        >
          <div className="grid gap-6">
            <div className="grid gap-4">
              <h1
                id={heroHeadingId}
                className="text-3xl leading-[1.08] font-semibold tracking-[-0.03em] text-balance sm:text-5xl"
              >
                AI market intelligence and risk-checked paper trading for Indian equities.
              </h1>
              <p className="max-w-[62ch] text-base leading-relaxed text-muted-foreground">
                Built for NSE and BSE research teams, quantitative analysts, and disciplined trading
                desks. Inspect market regimes, run cost-accurate backtests, interrogate source-cited
                research committees, and validate every paper order against deterministic risk
                limits—before a rupee ever touches a live broker.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-3">
              <Button asChild size="lg">
                <PlaceLink to={primaryCta.to} plain>
                  {primaryCta.label}
                  <ArrowRightIcon aria-hidden className="size-4" strokeWidth={1.75} />
                </PlaceLink>
              </Button>

              {canOpenWorkspace && setupOpen && (
                <Button asChild variant="outline" size="lg">
                  <PlaceLink to="/workspace" plain>
                    Open Workspace
                  </PlaceLink>
                </Button>
              )}

              <Button asChild variant="outline" size="lg">
                <PlaceLink to="/join" plain>
                  <TicketPlusIcon aria-hidden className="size-4" strokeWidth={1.75} />
                  Join with invitation
                </PlaceLink>
              </Button>
            </div>

            <dl className="grid grid-cols-1 gap-4 border-t border-border pt-6 sm:grid-cols-2">
              <div className="grid gap-1">
                <dt className="text-xs font-medium text-muted-foreground">Execution boundary</dt>
                <dd className="text-sm font-medium text-foreground">
                  Paper ledger only — zero live broker routing
                </dd>
              </div>
              <div className="grid gap-1">
                <dt className="text-xs font-medium text-muted-foreground">Market coverage</dt>
                <dd className="text-sm font-medium text-foreground">
                  NSE &amp; BSE today · Global equities &amp; FX next
                </dd>
              </div>
            </dl>
          </div>

          <div className="min-w-0">
            <SampleWorkspacePreview />
          </div>
        </section>

        {/* Asymmetric Bento Grid (7/5 + 5/7) — zero 3-equal-card horizontal row */}
        <section
          id="architecture"
          aria-labelledby={capabilitiesHeadingId}
          className="border-t border-border bg-card/50 py-16 lg:py-24"
        >
          <div className="mx-auto grid max-w-7xl gap-10 px-4 sm:px-6 lg:px-8">
            <div className="grid max-w-2xl gap-2">
              <h2
                id={capabilitiesHeadingId}
                className="text-2xl font-semibold tracking-[-0.025em] text-balance sm:text-3xl"
              >
                One institutional cockpit from signal discovery to risk-checked execution.
              </h2>
              <p className="text-base leading-relaxed text-muted-foreground">
                Every workflow enforces strict separation between untrusted research text, market
                telemetry, and deterministic order validation.
              </p>
            </div>

            <div className="grid gap-6 lg:grid-cols-12">
              {/* Tile 1: 7 cols */}
              <article className="grid gap-5 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:col-span-7">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span className="grid size-9 place-items-center rounded-lg border border-border bg-background text-primary">
                      <ActivityIcon aria-hidden className="size-4" strokeWidth={1.75} />
                    </span>
                    <h3 className="text-lg font-semibold tracking-tight">
                      Market regime, price quality &amp; exchange calendar
                    </h3>
                  </div>
                  <Badge variant="outline">NSE &amp; BSE · IST</Badge>
                </div>
                <p className="max-w-[62ch] text-sm leading-relaxed text-muted-foreground">
                  Track index trend, realised volatility against rolling norms, and sector breadth
                  across Indian trading sessions. Every bar and quote carries source metadata and a
                  quality state so simulated or delayed feeds never masquerade as live fills.
                </p>
                <div className="grid gap-2 rounded-xl border border-border bg-background p-4 sm:grid-cols-3">
                  <div>
                    <div className="text-xs text-muted-foreground">Session calendar</div>
                    <div className="num mt-0.5 text-sm font-medium">UTC stored · IST shown</div>
                  </div>
                  <div>
                    <div className="text-xs text-muted-foreground">Quality flags</div>
                    <div className="mt-0.5 text-sm font-medium">ok · stale · suspect · sample</div>
                  </div>
                  <div>
                    <div className="text-xs text-muted-foreground">Screener factors</div>
                    <div className="num mt-0.5 text-sm font-medium">
                      RSI-14 · SMA-50 · 52w range
                    </div>
                  </div>
                </div>
              </article>

              {/* Tile 2: 5 cols */}
              <article className="grid gap-5 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:col-span-5">
                <div className="flex items-center gap-3">
                  <span className="grid size-9 place-items-center rounded-lg border border-border bg-background text-primary">
                    <ShieldCheckIcon aria-hidden className="size-4" strokeWidth={1.75} />
                  </span>
                  <h3 className="text-lg font-semibold tracking-tight">
                    Code-enforced risk boundaries
                  </h3>
                </div>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  An assistant can draft a ticket, never override a risk limit. Every order passes
                  through deterministic position, sector, and daily loss checks.
                </p>
                <ul className="grid gap-2 text-xs">
                  {RISK_RULES.map(([rule, detail, status]) => (
                    <li
                      key={rule}
                      className="flex items-center justify-between gap-3 rounded-lg border border-border bg-background px-3 py-2"
                    >
                      <span className="min-w-0">
                        <span className="block font-medium text-foreground">{rule}</span>
                        <span className="block text-muted-foreground">{detail}</span>
                      </span>
                      <Badge variant="up">{status}</Badge>
                    </li>
                  ))}
                </ul>
              </article>

              {/* Tile 3: 5 cols */}
              <article className="grid gap-5 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:col-span-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span className="grid size-9 place-items-center rounded-lg border border-border bg-background text-primary">
                      <BotIcon aria-hidden className="size-4" strokeWidth={1.75} />
                    </span>
                    <h3 className="text-lg font-semibold tracking-tight">
                      Multi-agent research with provenance
                    </h3>
                  </div>
                  <Badge variant="sample">Sample claims</Badge>
                </div>
                <p className="text-sm leading-relaxed text-muted-foreground">
                  Bull, bear, and reviewer agents decompose NSE filings and news into source-linked
                  claims. Unverified assertions are flagged or stripped before reaching your brief.
                </p>
                <ul className="grid gap-2 text-xs">
                  {RESEARCH_CLAIMS.map((item) => (
                    <li
                      key={item.agent}
                      className="grid gap-1 rounded-lg border border-border bg-background p-3"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <Badge variant={item.tone}>{item.side}</Badge>
                        <span className="text-muted-foreground">{item.source}</span>
                      </div>
                      <p className="text-foreground">{item.text}</p>
                    </li>
                  ))}
                </ul>
              </article>

              {/* Tile 4: 7 cols */}
              <article className="grid gap-5 rounded-2xl border border-border bg-card p-6 sm:p-8 lg:col-span-7">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <span className="grid size-9 place-items-center rounded-lg border border-border bg-background text-primary">
                      <ScaleIcon aria-hidden className="size-4" strokeWidth={1.75} />
                    </span>
                    <h3 className="text-lg font-semibold tracking-tight">
                      Walk-forward backtests with Indian statutory charges
                    </h3>
                  </div>
                  <Badge variant="sample">Sample metrics</Badge>
                </div>
                <p className="max-w-[62ch] text-sm leading-relaxed text-muted-foreground">
                  Replay strategies strictly on point-in-time data through the same paper order
                  engine. Compare Zerodha, Upstox, Fyers, Dhan, and full-service fee schedules—
                  including STT, exchange turnover fees, SEBI charges, stamp duty, and GST.
                </p>
                <dl className="grid gap-3 rounded-xl border border-border bg-background p-4 sm:grid-cols-2">
                  {BACKTEST_METRICS.map(([label, value, tone]) => (
                    <div
                      key={label}
                      className="flex items-baseline justify-between gap-2 border-b border-border/60 pb-2 last:border-b-0 last:pb-0 sm:nth-last-2:border-b-0 sm:nth-last-2:pb-0"
                    >
                      <dt className="text-xs text-muted-foreground">{label}</dt>
                      <dd
                        className={
                          tone === "up"
                            ? "num text-sm font-semibold text-up"
                            : tone === "down"
                              ? "num text-sm font-semibold text-down"
                              : "num text-sm font-semibold text-foreground"
                        }
                      >
                        {value}
                      </dd>
                    </div>
                  ))}
                </dl>
              </article>
            </div>
          </div>
        </section>

        {/* 2-Column Zig-Zag: India-first / Global-next & Enterprise RBAC/Audit */}
        <section
          id="coverage"
          aria-labelledby={roadmapHeadingId}
          className="mx-auto grid max-w-7xl gap-16 px-4 py-16 sm:px-6 lg:gap-20 lg:px-8 lg:py-24"
        >
          {/* Zig-Zag Row 1 */}
          <div className="grid items-center gap-8 lg:grid-cols-2 lg:gap-14">
            <div className="grid gap-4">
              <h2
                id={roadmapHeadingId}
                className="text-2xl font-semibold tracking-[-0.025em] text-balance sm:text-3xl"
              >
                India first on NSE and BSE. Designed to expand to international equities and FX.
              </h2>
              <p className="max-w-[60ch] text-base leading-relaxed text-muted-foreground">
                Indian cash equities come first with exchange-specific calendars, corporate
                announcements, and rupee paise accounting. Multi-currency portfolio schemas and
                read-only broker adapters are already built to support global markets and foreign
                exchange desks next.
              </p>
              <ul className="grid gap-2 text-sm text-foreground">
                <li className="flex items-center gap-2.5">
                  <CheckIcon aria-hidden className="size-4 shrink-0 text-primary" />
                  <span>
                    NSE &amp; BSE instruments, corporate filings, and Indian cost schedules
                  </span>
                </li>
                <li className="flex items-center gap-2.5">
                  <CheckIcon aria-hidden className="size-4 shrink-0 text-primary" />
                  <span>Currency-aware read-only broker holdings sync for unified visibility</span>
                </li>
                <li className="flex items-center gap-2.5">
                  <CheckIcon aria-hidden className="size-4 shrink-0 text-primary" />
                  <span>Phased expansion to US/international equities and spot FX sleeves</span>
                </li>
              </ul>
            </div>

            <div className="grid gap-3 rounded-2xl border border-border bg-card p-6">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <span className="flex items-center gap-2 text-sm font-semibold">
                  <Globe2Icon aria-hidden className="size-4 text-primary" strokeWidth={1.75} />
                  Market rollout architecture
                </span>
                <span className="text-xs text-muted-foreground">Multi-market ledger</span>
              </div>
              <div className="grid gap-2.5">
                <div className="flex items-center justify-between rounded-xl border border-border bg-background p-3.5">
                  <div>
                    <div className="text-sm font-medium">India Cash Equities (NSE &amp; BSE)</div>
                    <div className="text-xs text-muted-foreground">
                      Daily prices, corporate announcements, INR paise ledger &amp; cost models.
                      Sample data until a price source is connected
                    </div>
                  </div>
                  <Badge variant="info">Available</Badge>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-border bg-background p-3.5">
                  <div>
                    <div className="text-sm font-medium">Connected Broker Read-Only Sync</div>
                    <div className="text-xs text-muted-foreground">
                      Multi-currency holdings &amp; cash reconciliation without order routing
                    </div>
                  </div>
                  <Badge variant="info">Available</Badge>
                </div>
                <div className="flex items-center justify-between rounded-xl border border-border bg-background p-3.5">
                  <div>
                    <div className="text-sm font-medium">International Equities &amp; Forex</div>
                    <div className="text-xs text-muted-foreground">
                      Cross-exchange sessions, FX conversion &amp; multi-timezone risk limits
                    </div>
                  </div>
                  <Badge variant="outline">Planned</Badge>
                </div>
              </div>
            </div>
          </div>

          {/* Zig-Zag Row 2 (flipped on desktop) */}
          <div className="grid items-center gap-8 lg:grid-cols-2 lg:gap-14">
            <div className="order-2 grid gap-3 rounded-2xl border border-border bg-card p-6 lg:order-1">
              <div className="flex items-center justify-between border-b border-border pb-3">
                <span className="flex items-center gap-2 text-sm font-semibold">
                  <HistoryIcon aria-hidden className="size-4 text-primary" strokeWidth={1.75} />
                  Enterprise controls &amp; provenance
                </span>
                <span className="text-xs text-muted-foreground">Tenant isolated</span>
              </div>
              <div className="grid gap-2.5 sm:grid-cols-2">
                <div className="grid gap-1 rounded-xl border border-border bg-background p-3.5">
                  <Building2Icon aria-hidden className="size-4 text-primary" strokeWidth={1.75} />
                  <div className="mt-1 text-sm font-medium">Organisation isolation</div>
                  <p className="text-xs text-muted-foreground">
                    Dedicated sign-in slugs, scoped AI token budgets, and per-tenant data isolation.
                  </p>
                </div>
                <div className="grid gap-1 rounded-xl border border-border bg-background p-3.5">
                  <KeyRoundIcon aria-hidden className="size-4 text-primary" strokeWidth={1.75} />
                  <div className="mt-1 text-sm font-medium">TOTP, recovery &amp; SSO</div>
                  <p className="text-xs text-muted-foreground">
                    Two-step verification, one-time recovery codes, session revocation, and OIDC
                    SSO.
                  </p>
                </div>
                <div className="grid gap-1 rounded-xl border border-border bg-background p-3.5 sm:col-span-2">
                  <LayersIcon aria-hidden className="size-4 text-primary" strokeWidth={1.75} />
                  <div className="mt-1 text-sm font-medium">Hash-chained activity log</div>
                  <p className="text-xs text-muted-foreground">
                    Every sign-in, order submission, role change, and risk update links to the prior
                    record so tampering is immediately detectable.
                  </p>
                </div>
              </div>
            </div>

            <div className="order-1 grid gap-4 lg:order-2">
              <h2 className="text-2xl font-semibold tracking-[-0.025em] text-balance sm:text-3xl">
                Built for teams that audit every decision.
              </h2>
              <p className="max-w-[60ch] text-base leading-relaxed text-muted-foreground">
                Role-based access separates Viewer, Trader, and Admin privileges at the API
                boundary. Private research, chats, and drafts remain isolated per user while orders,
                alerts, and limit changes are recorded in an append-only ledger.
              </p>
              <div className="flex flex-wrap gap-3 pt-1">
                <Button asChild variant="outline">
                  <PlaceLink to="/legal/privacy" plain>
                    Read privacy architecture
                  </PlaceLink>
                </Button>
                <Button asChild variant="outline">
                  <PlaceLink to="/legal/terms" plain>
                    Review terms of use
                  </PlaceLink>
                </Button>
              </div>
            </div>
          </div>
        </section>

        {/* Closing asymmetric action strip */}
        <section className="border-t border-border bg-card/60 py-14">
          <div className="mx-auto flex max-w-7xl flex-col items-start justify-between gap-6 px-4 sm:px-6 lg:flex-row lg:items-center lg:px-8">
            <div className="grid max-w-xl gap-1.5">
              <h2 className="text-xl font-semibold tracking-tight sm:text-2xl">
                {setupOpen
                  ? "Initialize your first admin workspace."
                  : canOpenWorkspace
                    ? "Your research and paper-trading cockpit is ready."
                    : "Sign in to your organisation workspace."}
              </h2>
              <p className="text-sm text-muted-foreground">
                Starts cleanly with sample market telemetry when external feeds are unconfigured. No
                keys required to explore.
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button asChild size="lg">
                <PlaceLink to={primaryCta.to} plain>
                  {primaryCta.label}
                  <ArrowRightIcon aria-hidden className="size-4" strokeWidth={1.75} />
                </PlaceLink>
              </Button>
              <Button asChild variant="outline" size="lg">
                <PlaceLink to="/join" plain>
                  Join with invitation
                </PlaceLink>
              </Button>
            </div>
          </div>
        </section>
      </main>

      <footer className="border-t border-border bg-background py-8">
        <div className="mx-auto flex max-w-7xl flex-col justify-between gap-4 px-4 text-xs text-muted-foreground sm:flex-row sm:items-center sm:px-6 lg:px-8">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-medium text-foreground">Trading harness</span>
            <span>Research &amp; paper trading platform. No order reaches a real broker.</span>
          </div>
          <nav aria-label="Legal notices" className="flex flex-wrap items-center gap-5">
            <PlaceLink to="/legal/risk" className="text-muted-foreground hover:text-foreground">
              Risk notice
            </PlaceLink>
            <PlaceLink to="/legal/terms" className="text-muted-foreground hover:text-foreground">
              Terms
            </PlaceLink>
            <PlaceLink to="/legal/privacy" className="text-muted-foreground hover:text-foreground">
              Privacy
            </PlaceLink>
          </nav>
        </div>
      </footer>
    </div>
  );
}
