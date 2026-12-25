import {
  BellRingIcon,
  BrainCircuitIcon,
  BriefcaseIcon,
  CalendarClockIcon,
  CandlestickChartIcon,
  FlaskConicalIcon,
  ListOrderedIcon,
  type LucideIcon,
  MicroscopeIcon,
  NewspaperIcon,
  ShieldAlertIcon,
  SparklesIcon,
  TargetIcon,
  UsersIcon,
} from "lucide-react";

/** "now" works on the main branch today. "soon" is for a feature that isn't released yet. */
export type Status = "now" | "soon";

export interface Feature {
  slug: string;
  title: string;
  /** One line, for menus and lists. */
  blurb: string;
  status: Status;
  icon: LucideIcon;
}

/** Every feature the public site talks about. Menus, the landing page and the feature pages read this. */
export const FEATURES: readonly Feature[] = [
  {
    slug: "market-desk",
    title: "Market desk",
    blurb: "Watchlist, charts, screener and movers.",
    status: "now",
    icon: CandlestickChartIcon,
  },
  {
    slug: "paper-trading",
    title: "Paper trading",
    blurb: "Orders, positions and results with practice money.",
    status: "now",
    icon: BriefcaseIcon,
  },
  {
    slug: "risk-limits",
    title: "Risk limits",
    blurb: "Checks in code, and a stop for all trading.",
    status: "now",
    icon: ShieldAlertIcon,
  },
  {
    slug: "research",
    title: "Research agents",
    blurb: "Reports that show where each claim came from.",
    status: "now",
    icon: MicroscopeIcon,
  },
  {
    slug: "backtests",
    title: "Backtests",
    blurb: "Test a rule on past prices, with charges.",
    status: "now",
    icon: FlaskConicalIcon,
  },
  {
    slug: "forecasts",
    title: "AI view",
    blurb: "Forecasts, and how often they were right.",
    status: "now",
    icon: BrainCircuitIcon,
  },
  {
    slug: "alerts",
    title: "Alerts",
    blurb: "Be told when a condition you set is met.",
    status: "now",
    icon: BellRingIcon,
  },
  {
    slug: "news",
    title: "News",
    blurb: "Headlines and announcements by share.",
    status: "now",
    icon: NewspaperIcon,
  },
  {
    slug: "assistant",
    title: "Assistant",
    blurb: "Ask in words. It drafts, you confirm.",
    status: "now",
    icon: SparklesIcon,
  },
  {
    slug: "goals",
    title: "Goals",
    blurb: "Work that the assistant follows up for you.",
    status: "now",
    icon: TargetIcon,
  },
  {
    slug: "team",
    title: "Teams and audit",
    blurb: "Roles, two-step sign-in and an activity log.",
    status: "now",
    icon: UsersIcon,
  },
  {
    slug: "daily-leads",
    title: "Daily leads",
    blurb: "A short list of shares to look at, with reasons.",
    status: "now",
    icon: ListOrderedIcon,
  },
  {
    slug: "stock-timeline",
    title: "Stock timeline",
    blurb: "Announcements, news and large price moves for each share.",
    status: "now",
    icon: CalendarClockIcon,
  },
];

export interface Solution {
  slug: string;
  title: string;
  blurb: string;
}

export const SOLUTIONS: readonly Solution[] = [
  {
    slug: "traders",
    title: "Individual traders",
    blurb: "Practise an idea before any money is at risk.",
  },
  { slug: "research", title: "Research desks", blurb: "Reports with sources you can check." },
  { slug: "teams", title: "Teams", blurb: "One paper account, clear roles, a full record." },
  { slug: "admins", title: "Admins", blurb: "Limits, budgets, sign-in and data export." },
];

/** Companies that don't exist, so that no sample number reads as a claim about a real one. */
export const SAMPLE_SHARES = [
  { symbol: "ZELQORA", name: "Zelqora Energy", price: 2847.4, change: 1.38 },
  { symbol: "NIMBARRA", name: "Nimbarra Software", price: 4118.85, change: -0.64 },
  { symbol: "KAVERIN", name: "Kaverin Finance", price: 1742.15, change: 0.92 },
  { symbol: "OSTRIVANE", name: "Ostrivane Systems", price: 1864.5, change: 1.14 },
] as const;

export const REPOSITORY_URL = "https://github.com/arunkumar201/trading-harness";
