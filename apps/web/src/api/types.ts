/**
 * The shapes the workspace uses. What the API sends or takes comes from schema.gen.ts, which
 * scripts/generate-api-types.sh writes, so a field that is renamed there breaks the build here.
 * The rest is written by hand: shapes the API doesn't have yet, or sends as events or tool data.
 * JSON stays snake_case so a field has one name from the database to the screen.
 */
import type { components } from "./schema.gen";

type Api = components["schemas"];

/** What a route takes. Write `satisfies RequestBody<"...">` on each body this app sends. */
export type RequestBody<Name extends keyof Api> = Api[Name];

/**
 * The named fields of an API shape, none of them left out. Fields this app doesn't use stay
 * unnamed. `Nested` gives fields that hold one of this app's own shapes.
 */
type From<
  Name extends keyof Api,
  Field extends keyof Api[Name],
  Nested extends { [K in keyof Nested]: K extends keyof Api[Name] ? unknown : never } = object,
> = { [K in Exclude<Field, keyof Nested>]-?: Exclude<Api[Name][K], undefined> } & Nested;

/**
 * Rupees as decimal text, such as "100000000.01". Show it with lib/format.ts, and use lib/money.ts
 * for the few sums that need a number.
 */
export type Money = string;

export type Health = Api["Health"];

/** `synthetic`: no real market produced this data. The UI must say so wherever it shows. */
export type DataMeta = From<"DataMeta", "source" | "as_of" | "adjusted" | "synthetic" | "issues">;

/** Whether this backend asks for a password, and whether this browser has given it. */
export type Session = From<"SessionView", "required" | "authenticated"> &
  /** Backends from before the roles send neither. */
  Partial<From<"SessionView", "role" | "name">> &
  /** Backends from before two-step sign-in or the organisations send none of these. */
  Partial<
    From<
      "SessionView",
      | "next"
      | "setup"
      | "seconds_left"
      | "idle_seconds_left"
      | "organisation"
      | "operator"
      | "company"
    >
  >;

/** Each role may also do what the ones before it may. */
export const ROLES = ["viewer", "trader", "admin"] as const satisfies readonly Role[];
export type Role = Api["Role"];

export type User = From<"UserView", "name" | "role" | "created_at"> &
  Partial<
    From<
      "UserView",
      "disabled" | "must_change_password" | "two_step" | "last_login_at" | "sessions" | "email"
    >
  >;
/** The password is sent and never comes back. Never keep one in state, a cache or storage. */
export type NewUser = From<"NewUserRequest", "name" | "role" | "password"> & {
  /** Left out, it is: they choose their own at the first sign-in. */
  temporary?: boolean;
  email?: string | null;
};
export type UserChange = Partial<{
  role: Role;
  password: string;
  disabled: boolean;
  /** Null takes it away. */
  email: string | null;
}>;

/** Your own login. */
export type OwnAccount = Required<Api["AccountView"]>;
/** One of the places where you are signed in. */
export type OwnSession = Required<Api["OwnSession"]>;
/** For the authenticator app. Never keep it in a cache or storage. */
export type TwoStepSetup = Required<Api["TwoStepSetup"]>;
export type Permission = Required<Api["PermissionView"]>;

/** One part of the app on the status page. "off" is what nobody switched on, which is no fault. */
export type StatusPart = Required<Api["StatusPart"]>;
export type DataFreshness = Required<Api["DataFreshness"]>;
export type StatusData = From<
  "StatusView",
  "overall" | "checked_at",
  { parts: StatusPart[]; data: DataFreshness[] }
>;
/** A step is done when the backend's own data says so. */
export type GuideStep = Required<Api["GuideStep"]>;
export type GuideData = From<"GuideView", "hidden", { workspace: GuideStep[]; you: GuideStep[] }>;
/** A file from the backend, for `saveFile`. */
export interface DownloadedFile {
  name: string;
  blob: Blob;
}

/** A link that was just made. Its secret is shown this once. */
export type NewLink = From<"NewLink", "id" | "secret" | "expires_at"> &
  Partial<From<"NewLink", "sent_to" | "mail_failed">>;
export type Invitation = From<"InvitationView", "id" | "role" | "user" | "expires_at"> &
  Partial<From<"InvitationView", "email" | "created_at">>;
/** What a sign-in address offers besides a name and a password. */
export type SignInWays = Required<Api["SignInWays"]>;
/** The company's own sign-in, as an admin sees it. Its secret never comes back. */
export type CompanyLogin = Required<Api["CompanyLoginView"]>;
export type CompanyLoginSettings = Required<Api["CompanyLoginSettings"]>;
export type CompanyLoginChange = Api["CompanyLoginRequest"];
/** Where the company is and what it trades: the defaults of everyone there. */
export type CompanySettings = Required<Api["CompanySettingsView"]>;
export type CompanySettingsChange = Api["CompanySettingsRequest"];
/** Whether the company has made-up US shares beside the Indian ones. */
export type UsShares = From<"UsSharesView", "on" | "available" | "why_not">;
/** A market that the company has, and whether it is open. Times are UTC. */
export type MarketNow = From<"MarketNow", keyof Api["MarketNow"]>;
/** What the provider added to the address of the page that the browser came back to. */
export interface CompanyAnswer {
  organisation: string;
  code: string;
  state: string;
  iss?: string;
}
/** What a link is for: to join, or a new password for `user`. */
export type Offer = From<"OfferView", "organisation" | "role" | "user">;
/** An organisation, as an operator of the server sees it. */
export type Customer = From<
  "CustomerView",
  "slug" | "name" | "created_at" | "suspended" | "closed_at" | "people"
>;

/** What a plan limits. */
export type Meter = Api["Meter"];
export type Plan = From<
  "PlanView",
  "key" | "name" | "about" | "limits" | "price" | "trial_days",
  { limits: Record<Meter, number | null> }
>;
/** The customer's plan and what is used of it. */
export type Billing = From<
  "BillingView",
  "plan" | "status" | "trial_ends_at" | "resets_on" | "usage" | "plans" | "provider",
  { plan: Plan; plans: Plan[] }
>;

/** What an operator sets for a customer. `limits` replaces all that were set before. */
export interface CustomerPlan {
  plan?: Plan["key"];
  limits?: Partial<Record<Meter, number | null>>;
}

/** Where the alerts of the organisation go besides the inbox. */
export type AlertTarget = From<
  "AlertTargetView",
  "channel" | "available" | "set" | "enabled" | "confirmed" | "shown"
>;

/** A broker that a person can connect, to see what they hold there. */
export type Broker = From<
  "BrokerView",
  | "id"
  | "title"
  | "sample"
  | "markets"
  | "currencies"
  | "notice"
  | "state"
  | "account_label"
  | "connected_at"
  | "expires_at"
>;
export type BrokerLogin = From<"BrokerLogin", "state" | "login_url">;
/** Decimal text in the currency named beside it, unlike `Money`, which is rupees. */
export type BrokerHolding = From<
  "Holding",
  | "symbol"
  | "market"
  | "asset_type"
  | "currency"
  | "quantity"
  | "multiplier"
  | "average_price"
  | "last_price"
  | "value"
  | "profit"
>;
export type BrokerPortfolio = From<
  "Portfolio",
  "as_of",
  { holdings: BrokerHolding[]; cash: From<"Cash", "currency" | "amount">[] }
>;

/** A key for the person's own assistant. It only reads. */
export type McpKey = From<
  "McpKeyView",
  "id" | "name" | "created_at" | "expires_at" | "last_used_at"
>;
export type McpKeys = From<"McpKeyList", "path", { keys: McpKey[] }>;
/** The only answer with the key itself. */
export type NewMcpKey = McpKey & From<"NewMcpKey", "path" | "key">;

export type AssistantSettings = From<
  "AssistantSettingsView",
  "instructions" | "max_steps" | "max_tokens" | "most_steps" | "most_tokens" | "model"
>;
/** A tool of the assistant, and whether this person has it on. */
export type AssistantTool = From<"AssistantToolView", "name" | "description" | "effect" | "on">;
export type AssistantSkill = From<"AssistantSkillView", "id" | "name" | "description" | "body">;
export type SkillDraft = Omit<AssistantSkill, "id">;
export interface AssistantSkills {
  skills: AssistantSkill[];
  most: number;
}
export type AssistantFact = From<"AssistantFactView", "id" | "fact">;
export interface AssistantMemory {
  facts: AssistantFact[];
  most: number;
}
/** What is sent to be saved. */
export type AssistantWishes = Pick<AssistantSettings, "instructions" | "max_steps" | "max_tokens">;

// Market -----------------------------------------------------------------------------------------

export type Instrument = From<"Instrument", "symbol" | "name" | "sector" | "exchange" | "isin">;

export type InstrumentList = From<
  "InstrumentList",
  never,
  { instruments: Instrument[]; meta: DataMeta }
>;

/** One share on one exchange, from the list of every listed share, with a stored price or without. */
export type Listing = From<
  "ListingView",
  | "symbol"
  | "name"
  | "exchange"
  | "isin"
  | "scrip_code"
  | "status"
  | "has_prices"
  | "last_price_date"
>;
export type ListingDirectory = From<"ListingDirectory", "source" | "as_of" | "count" | "synthetic">;
export type ListingSearch = From<
  "ListingSearch",
  never,
  { results: Listing[]; directory: ListingDirectory }
>;
/** `invented`: made-up demo companies among those asked for, while the prices are real. */
export type ListingLookup = From<
  "ListingLookup",
  "invented",
  { listings: Listing[]; directory: ListingDirectory }
>;

export const TIMEFRAMES = ["1m", "5m", "15m", "1h", "1d", "1w"] as const;
export type Timeframe = (typeof TIMEFRAMES)[number];

/** Prices are numbers here and in quotes: a chart needs them, and nothing is booked from them. */
export interface Bar extends From<"Bar", "open" | "high" | "low" | "close" | "volume"> {
  /**
   * Start of the bar in Unix seconds. Intraday bars are true instants. Daily and weekly bars are
   * midnight UTC of their calendar day, so format those in UTC.
   */
  time: number;
}

export interface BarSeries {
  symbol: string;
  timeframe: Timeframe;
  bars: Bar[];
  meta: DataMeta;
  /** Said on the chart. Set when the bars are not the stored ones, such as Yahoo's. */
  label?: string;
}

export interface Quote {
  symbol: string;
  last: number;
  open: number;
  high: number;
  low: number;
  prev_close: number;
  /** Shares traded so far in the session. */
  volume: number;
  /** When the price was set, in Unix milliseconds. */
  time: number;
  /** True when `last` is a day's close and not a current price. `time` then says which day. */
  is_close?: boolean;
  /** Where a stored real close is from. A made-up price has none. */
  source?: string;
  /** How far the source trusts this price. Without it, nothing is known to be wrong. */
  quality?: PriceQuality;
}

/** The words of `harness.domain.Quality`. `suspect`: odd enough to check before relying on it. */
export type PriceQuality = "ok" | "stale" | "suspect" | "simulated";

export interface QuoteBatch {
  quotes: Quote[];
  meta: DataMeta;
}

/** A one-minute bar that had closed and has changed. */
export interface BarCorrection {
  symbol: string;
  interval: "1m";
  bar: Bar;
}

export type FeedState = "connecting" | "live" | "delayed" | "offline";

export type Mover = From<"Mover", "symbol" | "name" | "close" | "change_pct" | "spark">;

export type MarketOverview = From<
  "OverviewData",
  "breadth" | "sectors" | "index",
  { meta: DataMeta; movers: From<"Movers", never, { gainers: Mover[]; losers: Mover[] }> }
>;

/**
 * What the market has been doing, by fixed rules on past closes. Not a forecast. The figures are in
 * percent, and null while the state is "unknown".
 */
export type MarketRegime = From<
  "MarketRegime",
  | "state"
  | "index"
  | "trend_pct"
  | "volatility_pct"
  | "usual_volatility_pct"
  | "volatility_ratio"
  | "sessions"
  | "members",
  { meta: DataMeta }
>;

export type ScreenerRow = From<
  "ScreenerRow",
  | "symbol"
  | "name"
  | "sector"
  | "last"
  | "change_pct"
  | "volume"
  | "volume_ratio"
  | "delivery_pct"
  | "rsi_14"
  | "sma_50"
  | "high_52w"
  | "low_52w"
>;

/** What institutions bought less what they sold in the whole market, in crore rupees. */
export type MarketFlows = From<"MarketFlows", "fii_net_cr" | "dii_net_cr">;

/** `flows` is null when none are loaded. */
export type ScreenerData = From<
  "ScreenerData",
  never,
  { rows: ScreenerRow[]; flows: MarketFlows | null; meta: DataMeta }
>;

// News and events --------------------------------------------------------------------------------

/** Why an event bears on a stock. `reason` may quote the title, so it is untrusted text too. */
export type EventImpact = From<
  "EventImpactView",
  "symbol" | "direction" | "strength" | "reason" | "source_url"
>;

export type WorldEvent = From<
  "StoredEvent",
  | "id"
  | "title"
  | "category"
  | "severity"
  | "country"
  | "source"
  | "url"
  | "occurred_at"
  | "available_at"
  | "linked_stocks",
  /** At most 8, the strongest first. `linked_stocks` counts them all. */
  { impacts: EventImpact[] }
>;

/** What is left out isn't filtered. An empty list of symbols fits no event. */
export interface EventFilter {
  /** NSE tickers. News is about the company, so its BSE listing goes by the same ticker. */
  symbols?: readonly string[] | undefined;
  sector?: string | undefined;
  category?: WorldEvent["category"] | undefined;
  severity?: WorldEvent["severity"] | undefined;
  /** Two letters, such as "IN". */
  country?: string | undefined;
}

export type EventsData = From<
  "EventList",
  never,
  {
    events: WorldEvent[];
    // Every answer of the backend must have `synthetic`: http/market-shapes.ts refuses one without.
    meta: From<"EventsMeta", "source" | "as_of" | "health" | "detail"> & { synthetic?: boolean };
  }
>;

/** `category`, `subject` and `attachment` are outside text: show them as plain text only. */
export type Announcement = From<
  "CompanyAnnouncement",
  "date" | "category" | "subject" | "attachment"
>;

/** What a company told NSE, newest first. */
export type AnnouncementsData = From<
  "AnnouncementList",
  "symbol",
  {
    announcements: Announcement[];
    meta: From<
      "AnnouncementsMeta",
      "source" | "as_of" | "synthetic" | "rejected" | "issues" | "loaded"
    >;
  }
>;

export type FeedAnnouncement = Announcement & From<"FeedAnnouncement", "symbol">;

/** What several companies told NSE, newest first. `more` says that older ones are left out. */
export type AnnouncementFeed = From<
  "AnnouncementFeed",
  "more",
  { announcements: FeedAnnouncement[]; meta: AnnouncementsData["meta"] }
>;

/** `title`, `detail`, `source` and `url` are outside text: show them as plain text only. */
export type TimelineItem = From<
  "TimelineItem",
  "id" | "kind" | "date" | "time" | "title" | "detail" | "source" | "url" | "synthetic"
>;

/** Announcements, linked news and large price moves of one stock, newest first. */
export type StockTimeline = From<
  "StockTimeline",
  "symbol" | "more",
  {
    items: TimelineItem[];
    meta: From<"TimelineMeta", "as_of" | "days" | "large_move_pct" | "synthetic" | "issues">;
  }
>;

/** One rule, written by hand, that ties a headline to stocks. `direction` 0 is unclear. */
export type EventLink = From<
  "EventLink",
  | "basis"
  | "rule_ids"
  | "what"
  | "reason"
  | "direction"
  | "strength"
  | "source"
  | "stocks"
  | "stocks_total"
  | "stocks_without_prices"
>;

export type LinkedEvent = From<
  "LinkedEvent",
  "id" | "title" | "source" | "url" | "country" | "occurred_at",
  { links: EventLink[] }
>;

/** `synthetic`: the headlines are made up. `stocks_synthetic`: the stocks are. */
export type ImpactsData = From<
  "EventImpactList",
  "note",
  {
    events: LinkedEvent[];
    meta: From<
      "EventImpactsMeta",
      "source" | "as_of" | "synthetic" | "stocks_synthetic" | "detail"
    >;
  }
>;

// Services and tools -----------------------------------------------------------------------------

/** `setup` names settings and commands. The backend sends it to an admin only. */
export type ConnectorStatus = From<
  "ServiceView",
  "name" | "title" | "health" | "detail" | "tools",
  { setup?: string | null }
>;

/** `live_trading` is always false today. It stays a boolean, so that a true one would be seen. */
export type ServicesData = From<
  "ServicesView",
  never,
  {
    services: ConnectorStatus[];
    chat: From<"ChatMode", "mode" | "model">;
    live_trading: boolean;
  }
>;

/** Research on one stock by the backend's research agents. Not a backtest. */
export interface ResearchRun {
  run_id: string;
  symbol: string;
  question: string;
  /** Standard in runs from before there was a committee. */
  depth: ResearchDepth;
  status: ResearchStatus;
  created_at: string;
}

/** All of its text is untrusted: a model that had read the web wrote it, or a stranger did. */
export interface ResearchClaim {
  text: string;
  /** Ids of `ResearchReport.sources`. */
  sources: string[];
  agent: string;
  /** The sources don't prove it. */
  opinion: boolean;
  /** Why the reviewer or the checks lowered it. */
  note: string | null;
  /** Whether it speaks for the stock. Neutral in old reports. */
  side: ResearchSide;
  confidence: ResearchConfidence;
}

export const RESEARCH_SIDES = ["for", "against", "neutral"] as const;
export type ResearchSide = (typeof RESEARCH_SIDES)[number];
export const RESEARCH_CONFIDENCES = ["high", "medium", "low"] as const;
export type ResearchConfidence = (typeof RESEARCH_CONFIDENCES)[number];

export interface ResearchSource {
  id: string;
  title: string;
  /** Its own words, cut short. Empty in old reports. */
  quote: string;
  url: string | null;
  /** The publisher's own date. */
  as_of: string | null;
  /** When the backend first had it. */
  available_at: string | null;
  provider: string;
  synthetic: boolean;
}

export interface ResearchReport {
  symbol: string;
  question: string;
  created_at: string;
  model: string;
  claims: ResearchClaim[];
  sources: ResearchSource[];
  /** What the reviewer and the checks took out, each with the reason. */
  removed: string[];
  warnings: string[];
  /** What a person has to weigh, in whole sentences. Empty in old reports. */
  points_to_weigh: string[];
  synthetic: boolean;
  /** Only in a committee's report. */
  debate: ResearchDebate | null;
}

export const RESEARCH_DEPTHS = ["standard", "committee"] as const;
export type ResearchDepth = (typeof RESEARCH_DEPTHS)[number];

/** One sentence of the committee. `claims` are places in `ResearchReport.claims`, from 1. */
export interface CitedText {
  text: string;
  claims: number[];
}

export interface DebatePoint extends CitedText {
  id: string;
  side: "for" | "against";
  /** The id of the point of the other side that this one replies to. */
  answers: string | null;
}

export const BALANCES = ["leans_for", "leans_against", "mixed", "too_little"] as const;
export type Balance = (typeof BALANCES)[number];

export interface ResearchDebate {
  points: DebatePoint[];
  risks: CitedText[];
  unsettled: CitedText[];
  /** What would change this view. */
  invalidation: CitedText[];
  /** Which way the evidence leans. Never advice. Null when the risk review did not finish. */
  balance: Balance | null;
}

/** What may be started now, and the most that it can cost. */
export type DepthOption = From<
  "DepthOption",
  "depth" | "open" | "reason" | "max_cost_usd" | "rounds" | "runs_per_day"
>;
export type ResearchOptions = From<"ResearchOptions", "model", { depths: DepthOption[] }>;

export const STEP_STATES = ["working", "done", "failed"] as const;

export interface ResearchStep {
  id: number;
  step: string;
  state: (typeof STEP_STATES)[number];
  detail: string;
  at: string;
}

/** What the stream of a run sends. `steps` names all of them, in order. */
export type ResearchEvent =
  { type: "run"; status: ResearchStatus; steps: string[] } | { type: "step"; step: ResearchStep };

export type AiFeatureUse = From<
  "FeatureUse",
  | "feature"
  | "integration"
  | "title"
  | "state"
  | "month_usd"
  | "monthly_cap_usd"
  | "daily_cap_usd_per_person"
>;
export type AiUsageRow = From<
  "UsageRow",
  | "day"
  | "owner"
  | "name"
  | "feature"
  | "calls"
  | "failed"
  | "input_tokens"
  | "output_tokens"
  | "cost_usd"
>;
/** What the AI models cost, in US dollars. */
export type AiUsage = From<
  "AiUsage",
  | "model"
  | "input_usd_per_million"
  | "output_usd_per_million"
  | "days"
  | "budget_used_usd"
  | "budget_usd",
  { features: AiFeatureUse[]; rows: AiUsageRow[] }
>;

/** `report` is there only once the run is done. */
/** What a run would do. Nothing has started. */
export interface ResearchPlan {
  symbol: string;
  question: string;
  steps: { name: string; title: string; does: string; sources: string[]; optional: boolean }[];
  reviewer: string;
  gaps: string[];
  cost: string;
}

export interface ResearchAnswer {
  run_id: string;
  status: ResearchStatus;
  report: ResearchReport | null;
}

export const RESEARCH_STATUSES = ["queued", "running", "done", "failed", "cancelled"] as const;
export type ResearchStatus = (typeof RESEARCH_STATUSES)[number];

export type ToolResult = From<"ToolResult", "summary" | "data" | "source" | "as_of" | "synthetic">;

// Forecasts --------------------------------------------------------------------------------------

/** All chances, shares and returns are fractions: 0.05 is 5%. */
export type CalibrationGroup = From<
  "CalibrationGroup",
  "low" | "high" | "forecasts" | "mean_probability" | "gain_share" | "gain_low" | "gain_high"
>;

/** `enough` is false while the record is too short to judge the model. */
export type TrackRecord = From<
  "TrackRecord",
  | "finished"
  | "right"
  | "right_share"
  | "gain_share"
  | "sessions"
  | "since"
  | "needed"
  | "enough"
  | "waiting"
  | "without_result"
  | "late",
  { calibration: CalibrationGroup[] }
>;

export type ForecastModel = From<
  "ForecastModel",
  "id" | "stage" | "approved" | "trained_until" | "synthetic",
  {
    test: From<
      "ModelTest",
      "sessions" | "net_per_period" | "low" | "high" | "failed_checks"
    > | null;
    track_record: TrackRecord;
  }
>;

/** `target` and `loss` are both positive: the gain and the fall that count as touched. */
export type ForecastView = From<
  "ForecastView",
  | "id"
  | "symbol"
  | "model_id"
  | "model_retired"
  | "horizon"
  | "as_of"
  | "target_day"
  | "made_at"
  | "late"
  | "probability"
  | "probability_target"
  | "probability_loss"
  | "target"
  | "loss"
  | "expected_return"
  | "round_trip_cost"
  | "net_expected_return"
  | "reasons"
  | "breaks_at"
  | "watched"
  | "left_out"
  | "result"
  | "actual_return"
  | "synthetic"
>;

/** `without`: the model looked at the stock and gave no forecast, with the reason. */
export type StockForecasts = From<
  "StockForecasts",
  "symbol" | "synthetic",
  {
    forecasts: ForecastView[];
    without: From<"NoForecastView", "model_id" | "horizon" | "as_of" | "made_at" | "reason">[];
    models: ForecastModel[];
  }
>;

/** Newest first. */
export type ForecastHistory = From<
  "ForecastHistory",
  "symbol" | "horizon" | "synthetic",
  { forecasts: ForecastView[]; models: ForecastModel[] }
>;

export type RankedForecast = From<"RankedForecast", "rank" | "score", { forecast: ForecastView }>;

/** Either list can be empty. That is a normal answer. */
export type ForecastRankings = From<
  "ForecastRankings",
  | "horizon"
  | "as_of"
  | "held_back"
  | "bearish_tested"
  | "considered"
  | "left_out"
  | "without_forecast"
  | "synthetic",
  {
    model: ForecastModel | null;
    bullish: RankedForecast[];
    bearish: RankedForecast[];
    nearest: ForecastView[];
  }
>;

// Alerts kept by the backend ---------------------------------------------------------------------

export type AlertTrigger =
  | { kind: "price_level"; side: "above" | "below"; level: number }
  /** `pct` is in percent. No window compares with the close of the day before. */
  | {
      kind: "percent_move";
      direction: "up" | "down" | "either";
      pct: number;
      window_seconds: number | null;
    }
  | { kind: "volume_jump"; multiple: number; interval: string }
  | {
      kind: "indicator";
      indicator: string;
      side: "above" | "below";
      period: number;
      level: number | null;
      interval: string;
    }
  | {
      kind: "event";
      kinds: string[];
      tags: string[];
      keywords: string[];
      min_severity: number;
      verified_only: boolean;
    }
  | { kind: "stale_feed"; seconds: number }
  /** `pct_of_limit` is a percentage of the daily loss limit. */
  | { kind: "daily_loss"; pct_of_limit: number }
  /** A forecast that turns, or whose chance of a gain moves by `points` percentage points. */
  | { kind: "forecast_change"; points: number };

export interface ServerAlert {
  id: string;
  /** `done` is an alert that fired and has ended. `archived` is a deleted one. */
  status: "active" | "paused" | "done" | "archived";
  created_at: string;
  name: string;
  /** It fired on made-up prices, which never end an alert that waits for real ones. */
  fired_on_sample: boolean;
  /** Null for a daily loss alert, and for a news alert about any stock. */
  instrument_id: string | null;
  trigger: AlertTrigger;
  repeat: "once" | "every";
  expires_at: string | null;
}

/** What this app sends to make an alert. The backend fills in the rest and refuses other fields. */
export interface NewAlert {
  name: string;
  instrument_id: string;
  trigger:
    | { kind: "price_level"; side: "above" | "below"; level: number }
    | { kind: "percent_move"; direction: "up" | "down" | "either"; pct: number };
}

export interface AlertNotification {
  /** Grows with every notification. */
  seq: number;
  id: string;
  /** `title` and `body` can quote outside text, such as a headline. Show them as plain text only. */
  title: string;
  body: string;
  severity: "info" | "warning" | "critical";
  instrument_id: string | null;
  is_sample: boolean;
  created_at: string;
  read_at: string | null;
}

export interface AlertNotifications {
  /** Newest first. */
  notifications: AlertNotification[];
  /** All unread ones, also those that are not in the list. */
  unread: number;
}

// Research ---------------------------------------------------------------------------------------

export type Strategy = Api["BacktestSpec"]["strategy"];
export const STRATEGIES = [
  "momentum",
  "mean_reversion",
  "equal_weight",
] as const satisfies readonly Strategy[];

export type BacktestSpec = From<
  "BacktestSpec",
  | "strategy"
  | "symbols"
  | "start"
  | "end"
  | "lookback"
  | "top_n"
  | "rebalance_days"
  | "initial_capital"
  | "costs"
  | "slippage_bps"
>;

export type BrokerCosts = BacktestSpec["costs"];
export const BROKER_COSTS = [
  "zerodha",
  "upstox",
  "fyers",
  "dhan",
  "full_service",
  "zero",
] as const satisfies readonly BrokerCosts[];

export const BACKTEST_NUMBERS = [
  "lookback",
  "top_n",
  "rebalance_days",
  "initial_capital",
  "slippage_bps",
] as const satisfies readonly (keyof BacktestSpec)[];
export type BacktestNumber = (typeof BACKTEST_NUMBERS)[number];

export interface NumberRule {
  min: number;
  max: number;
  whole: boolean;
  start: number;
}

/** What the backend's `run_backtest` tool accepts, from the schema it publishes. */
export interface BacktestRules {
  strategies: Strategy[];
  costs: BrokerCosts[];
  numbers: Record<BacktestNumber, NumberRule>;
}

/** Rates are fractions: 0.12 is 12%. Null when it can't be worked out. */
export type BacktestMetrics = From<
  "BacktestMetrics",
  | "net_cagr"
  | "gross_cagr"
  | "net_sharpe"
  | "net_max_drawdown"
  | "annual_turnover"
  | "cost_drag"
  | "total_cost_inr"
  | "final_net_value"
>;

export type CostBreakdown = From<
  "CostTotals",
  "brokerage" | "stt" | "exchange" | "sebi" | "gst" | "stamp_duty" | "slippage"
> & {
  /** The depository charge on sales. Only runs through the paper account have it. */
  dp?: number;
};

/** A day that lacks a value is left out before it gets here. */
export type EquityPoint = From<
  "EquityPoint",
  "date",
  { gross: number; net: number; benchmark: number }
>;

export type Fold = From<
  "FoldReport",
  "fold" | "test_start" | "test_end" | "net_return" | "benchmark_return" | "net_sharpe"
>;

/** What happened to the orders of a run. The counts are by reason, in the backend's own words. */
export interface BacktestFigures {
  orders_filled: number;
  orders_refused: Record<string, number>;
  /** Accepted first, but never filled. */
  orders_cancelled: Record<string, number>;
  /** The day a risk limit stopped trading. */
  stopped_on: string | null;
  /**
   * Every session, if a risk limit stopped the run before its end. The report's `metrics` are then
   * about the days up to `stopped_on` only. Runs from before this was told apart have none.
   */
  whole_period?: BacktestPeriod | null;
}

export interface BacktestPeriod {
  from: string;
  to: string;
  sessions: number;
  metrics: {
    annual_return: number | null;
    sharpe: number | null;
    max_drawdown: number | null;
    final_value: number | null;
  };
}

/** What a run was made of. Two runs with the same version of something used the same content. */
export interface BacktestRunCard {
  versions: { data: string; code: string; limits: string; charges: string };
  /** The git commit of the backend. Null outside a clone. */
  commit: string | null;
  uncommitted: boolean | null;
  result_hash: string;
  spec: {
    limits: From<
      "RiskLimits-Output",
      | "max_order_value"
      | "max_position_pct"
      | "max_sector_pct"
      | "max_open_positions"
      | "max_daily_loss"
      | "max_drawdown_pct"
    >;
  };
}

/** Shares bought and sold again. Without an exit they were still held at the end. */
export type BacktestTrade = From<
  "BacktestTrade",
  | "symbol"
  | "quantity"
  | "entry_day"
  | "entry_price"
  | "exit_day"
  | "exit_price"
  | "charges"
  | "net_profit"
>;

export type BacktestReport = From<
  "BacktestReport",
  "warnings",
  {
    spec: BacktestSpec;
    metrics: BacktestMetrics;
    costs: CostBreakdown;
    equity: EquityPoint[];
    folds: Fold[];
    meta: DataMeta;
  }
> & {
  /** `paper` sent orders through the paper account. `quick`, or none, is the fast estimate. */
  engine?: Api["BacktestReport"]["engine"];
  /** The quick estimate has none of these. */
  strategy_version?: number | null;
  figures?: BacktestFigures | null;
  run_card?: BacktestRunCard | null;
  /** In the order they ended, those still held last. Runs from before trades were kept have none. */
  trades?: BacktestTrade[] | null;
  /** Older trades that are not in the list, because it was too long. */
  trades_left_out?: number;
  /** Made on the shares given up, after charges: every closed trade, and part shares at a split. */
  closed_profit?: Money | null;
};

export type BacktestRun = From<"BacktestRun", "id" | "created_at", { report: BacktestReport }>;

/** What the backend answers when a run is asked for: the finished one, or none yet. */
export interface BacktestStarted {
  id: string;
  run: BacktestRun | null;
}

export type BacktestState = Api["BacktestJob"]["state"];
export const BACKTEST_STATES = [
  "queued",
  "running",
  "done",
  "failed",
  "canceled",
] as const satisfies readonly BacktestState[];

/** A run without a report: it waits, runs, failed or was cancelled. */
export type BacktestJob = From<
  "BacktestJob",
  "id" | "created_at" | "state" | "cancel_requested" | "error",
  /** In sessions. */
  { strategy: Strategy; progress: { done: number; total: number } }
>;

export type BacktestRunSummary = From<
  "BacktestRunSummary",
  "id" | "created_at" | "synthetic" | "engine",
  { strategy: Strategy; metrics: BacktestMetrics }
>;

// Paper trading ----------------------------------------------------------------------------------

export type Side = Api["OrderView"]["side"];
export type TradingState = Api["AccountSnapshot"]["trading_state"];
export type OrderType = Api["OrderView"]["order_type"];
export const ORDER_TYPES = [
  "MARKET",
  "LIMIT",
  "SL",
  "SL-M",
] as const satisfies readonly OrderType[];
export type OrderStatus = Api["OrderView"]["status"];

export type OrderTicket = From<
  "PlaceOrderRequest",
  "symbol" | "side" | "quantity" | "order_type",
  {
    /** Set for LIMIT and SL only. The API also takes a number, but this app always sends text. */
    price: Money | null;
    /** Set for SL and SL-M only. */
    trigger_price: Money | null;
    /** Sending the same id again returns the first order instead of placing another. */
    client_order_id: string;
  }
>;

export interface OrderView extends From<
  "OrderView",
  | "id"
  | "symbol"
  | "currency"
  | "side"
  | "quantity"
  | "filled_quantity"
  | "order_type"
  | "price"
  | "trigger_price"
  | "status"
  | "average_price"
  | "charges"
  | "reason"
  | "placed_at"
  | "filled_at"
> {
  /** The exact state behind `status`, from a backend that sends it. */
  state?: Api["OrderState"] | null;
  /** Where it is tried next, or where it filled, and on which day. Null when that isn't known. */
  fills_in?: FillsIn | null;
  fills_on?: string | null;
  /** True when its prices are made up. */
  synthetic?: boolean | null;
}

/** At a session's close, at a trade during the day, or in a practice session of sample prices. */
export type FillsIn = NonNullable<Api["OrderView"]["fills_in"]>;

/** Newest first. `next_cursor` asks for the page after this one, and is null on the last. */
export type OrderPage = From<"OrderList", "next_cursor", { orders: OrderView[] }>;

/** An order that the chat prepared. It is placed only when a person confirms it, and only once. */
export interface OrderDraft {
  id: string;
  ticket: Omit<OrderTicket, "client_order_id">;
  /** Of the prices and the estimates. */
  currency: string;
  estimated_value: Money | null;
  estimated_charges: Money | null;
  /** Names the order as shown. Confirm sends it back, so a changed draft is never placed. */
  draft_hash: string;
  expires_at: string;
}

/** The caller's drafts that still wait. `synthetic`: their estimates come from sample prices. */
export interface DraftList {
  drafts: OrderDraft[];
  synthetic: boolean;
}

/** What to change of a waiting order. */
export interface OrderChange {
  quantity?: number;
  price?: Money;
  trigger_price?: Money;
}

/**
 * An Indian share bought today can't be sold until the next session (T+1): see `sellable_quantity`.
 * Every amount is in `currency`.
 */
export type Position = From<
  "PositionView",
  | "symbol"
  | "currency"
  | "quantity"
  | "average_price"
  | "last_price"
  | "market_value"
  | "unrealised_pnl"
  | "sellable_quantity"
>;

/** `max_position_pct` is in percent of equity. */
export type RiskLimits = From<
  "RiskLimits-Output",
  "max_order_value" | "max_position_pct" | "max_open_positions" | "max_daily_loss" | "tick_size"
>;

/** Every limit, as an admin edits and sends back the whole set. `version` is the one it came from. */
export type LimitSet = From<"RiskLimits-Output", keyof Api["RiskLimits-Output"]>;

/** Rupees for one unit of `currency`, and where that is from. */
export type ExchangeRate = From<"RateView", "currency" | "rate" | "as_of" | "source" | "synthetic">;

/** What an account has in one currency. */
export type AccountBalance = From<
  "BalanceView",
  | "currency"
  | "cash"
  | "equity"
  | "starting_cash"
  | "realised_pnl"
  | "unrealised_pnl"
  | "charges_paid"
>;

/**
 * `realised_pnl` and `unrealised_pnl` are before charges. The newest order comes first. The amounts
 * of the account itself are its rupees alone.
 */
export type AccountSnapshot = From<
  "AccountSnapshot",
  | "cash"
  | "equity"
  | "starting_cash"
  | "realised_pnl"
  | "unrealised_pnl"
  | "charges_paid"
  | "trading_state"
  | "trading_state_reason"
  | "synthetic"
  | "as_of",
  {
    /** Where an order placed now is tried first. */
    fills_in?: FillsIn;
    /** When the account last started again. Null when it never did. */
    reset_at?: string | null;
    /** One for each currency, rupees first. */
    balances: AccountBalance[];
    /** Everything together. Null with rupees alone. Only the backend adds currencies up. */
    total: From<
      "TotalView",
      "currency" | "equity" | "cash" | "holdings",
      { rates: ExchangeRate[] }
    > | null;
    positions: Position[];
    orders: OrderView[];
    limits: RiskLimits;
    kill_switch: From<"KillSwitchView", "engaged" | "reason">;
  }
>;

/** `used` is null for a limit on each order. `used_pct` is rounded down: 100 means it is reached. */
export type LimitUse = From<
  "LimitUse",
  "name" | "unit" | "limit" | "used" | "used_pct" | "subject"
>;

export type RiskData = From<
  "RiskView",
  | "limits_version"
  | "exceptions"
  | "trading_state"
  | "trading_state_reason"
  | "synthetic"
  | "as_of",
  { limits: LimitUse[] }
>;

/** A fraction or a ratio. When `value` is null, `reason` says why. */
export type Metric = From<"Metric", "value" | "reason">;

/** The account at each close, after charges. `benchmark` starts at 100. */
export type PaperPerformance = From<
  "PaperPerformance",
  "since" | "as_of" | "sessions" | "source" | "synthetic",
  {
    points: From<"PerformancePoint", "date" | "equity" | "benchmark">[];
    total_return: Metric;
    max_drawdown: Metric;
    volatility: Metric;
    sharpe: Metric;
    benchmark: From<"Benchmark", "name" | "note", { total_return: Metric }>;
    excess_return: Metric;
  }
>;

/** `id` is null while the order is only a draft. */
export type AuditOrder = From<"AuditOrder", "id" | "symbol" | "side" | "quantity">;

/** A role is null on the side that has none, and on both when it stayed the same. */
export type AuditUserChange = From<"AuditUserChange", "role_before" | "role_after" | "done">;

export type AuditEntry = From<
  "AuditEntry",
  "seq" | "at" | "actor" | "action" | "reason" | "limits_version" | "trace_id",
  { orders: AuditOrder[] }
> &
  /** Whose account or sign-in it is about, for an admin what was done to that user, and which integration. */
  Partial<From<"AuditEntry", "user" | "integration", { user_change: AuditUserChange | null }>>;

export type AuditKind = "orders" | "safety" | "people" | "system";

/** `since` and `until` are days in India, as 2026-12-22, both included. */
export interface AuditFilter {
  /** The start of a name. "owner" is whoever signs in without one. */
  person?: string;
  since?: string;
  until?: string;
  /** Every kind when it is left out. */
  kind?: AuditKind;
}

/** Newest first. `next` asks for the page after this one, and is null on the last. */
export type AuditPage = From<"AuditPage", "next", { entries: AuditEntry[] }>;

/** What was done to the organisations on the server, for an operator. Newest first. */
export type PlatformPage = From<
  "PlatformActivity",
  "next",
  { entries: From<"PlatformEntry", "seq" | "at" | "actor" | "action" | "organisation">[] }
>;

// Macro series -----------------------------------------------------------------------------------

export type MacroSeries = From<
  "MacroSeries",
  | "id"
  | "title"
  | "group"
  | "unit"
  | "every"
  | "owner"
  | "day"
  | "value"
  | "previous"
  | "recent"
  | "old"
>;

export type MacroMeta = From<"MacroMeta", "source" | "notice" | "terms_url"> & {
  /** Only the sample in the browser makes these up. */
  synthetic: boolean;
};

export type MacroList = { series: MacroSeries[]; meta: MacroMeta };

/** A hand-written rule about a rise of the series. */
export type MacroLink = From<
  "MacroLink",
  "symbol" | "sector" | "when_up" | "strength" | "reason" | "source_url"
>;

export type MacroDetail = From<"MacroDetail", "corrected"> & {
  series: MacroSeries;
  points: From<"MacroPoint", "date" | "value">[];
  links: MacroLink[];
  meta: MacroMeta;
};

// Collected daily prices -------------------------------------------------------------------------

export type DailySource = From<
  "DailySourceStatus",
  | "source"
  | "synthetic"
  | "collecting"
  | "on_screen"
  | "last_complete_session"
  | "expected_session"
  | "late"
  | "gap_count"
  | "rows"
  | "rejected_rows"
  | "updated_at"
  | "problem",
  {
    gaps: From<"PriceGap", "day" | "status" | "detail">[];
    rejected: From<"RejectedPrice", "line" | "symbol" | "reason">[];
  }
>;

/** Past days that the backend loads. `sessions` is null until it has looked how many there are. */
export type Backfill = From<
  "Backfill",
  | "id"
  | "source"
  | "start"
  | "end"
  | "status"
  | "stopping"
  | "sessions"
  | "done"
  | "not_ok"
  | "error"
>;

// Factor lab -------------------------------------------------------------------------------------

export type Factor = From<"Factor", "id" | "name" | "themes" | "formula">;
export type FactorList = From<
  "FactorList",
  "sectors" | "horizons" | "max_stocks",
  { factors: Factor[] }
>;
export type FactorSpec = Required<From<"FactorSpec", "factor" | "horizon" | "sector" | "years">>;
export type FactorState = Api["FactorRun"]["state"];
export type FactorDay = From<"FactorDay", "date" | "ic" | "average">;

export interface FactorTest {
  report: From<
    "FactorICReport",
    | "ic_mean"
    | "ic_ir"
    | "ic_positive_ratio"
    | "observations"
    | "t_stat"
    | "observations_non_overlapping"
    | "t_stat_non_overlapping"
    | "stocks"
    | "warnings"
  > & { synthetic: boolean };
  /** The share of stocks and days with a value: 0.98 is 98%. */
  coverage: number;
  days: FactorDay[];
}

export type FactorRun = From<
  "FactorRun",
  "id" | "factor" | "horizon" | "sector" | "years" | "stocks" | "error" | "created_at",
  { state: FactorState; result: FactorTest | null }
>;
/** `tried`: how many different factors this person has tested. */
export type FactorRuns = From<"FactorRuns", "tried", { runs: FactorRun[] }>;

// Integrations -----------------------------------------------------------------------------------

export type IntegrationState = Api["IntegrationSummary"]["state"];

/** `on`: its screens and tools work now. */
export type IntegrationSummary = From<"IntegrationSummary", "id" | "title" | "on" | "state">;

export type SettingValue = boolean | number | string | string[];

/** One field of the settings, from the JSON Schema that the backend sends. */
export interface SettingField {
  name: string;
  title: string;
  description: string | null;
  type: "string" | "integer" | "number" | "boolean" | "array";
  choices: string[] | null;
  minimum: number | null;
  maximum: number | null;
}

export type Integration = From<
  "IntegrationView",
  | "id"
  | "title"
  | "summary"
  | "category"
  | "licence"
  | "setup"
  | "adds"
  | "enabled"
  | "state"
  | "detail"
  | "checked_at"
  | "revision"
  | "updated_by"
  | "updated_at",
  {
    settings: Record<string, SettingValue>;
    env: From<"EnvValueView", "name" | "label" | "required" | "set">[];
    processes: From<"IntegrationProcess", "process" | "state" | "detail" | "checked_at">[];
  }
> & { fields: SettingField[] };

export type IntegrationChange = {
  revision: number;
  enabled?: boolean;
  settings?: Record<string, SettingValue>;
};

export type IntegrationTestResult = From<"IntegrationTestResult", "ok" | "detail">;

/** `symbols` is null, and `version` 0, until this person saved a list. */
export type SavedWatchlist = From<"WatchlistView", "symbols" | "version">;

/** One beside the first watchlist. */
export type NamedWatchlist = From<"NamedWatchlist", "name" | "symbols">;

/** Filters and an order of the screener. The screener reads `presets` and `sort`, and skips others. */
export type SavedScreen = From<
  "SavedScreen",
  "name" | "exchange" | "text" | "sector" | "presets" | "sort" | "descending"
>;

/** What a person set up. No other person sees it. */
export type SavedWorkspace = From<
  "Workspace",
  "columns",
  {
    arrangement: From<"WorkspaceArrangement", "sections" | "sizes"> | null;
    watchlists: NamedWatchlist[];
    screens: SavedScreen[];
    display: DisplayChoice | null;
  }
>;

/** How a person reads times and numbers. A null takes the company's value. */
export type DisplayChoice = From<"WorkspaceDisplay", "time_zone" | "numbers" | "first_market">;

/** `workspace` is null, and `version` 0, until this person saved one. */
export type WorkspaceState = From<"WorkspaceView", "version", { workspace: SavedWorkspace | null }>;

// Forecast models, for admins ----------------------------------------------------------------------

/** How a trained model did in its tests. It holds no forecast. */
export type TrainedModel = Required<Api["TrainedModel"]>;
export type ModelStage = TrainedModel["stage"];
export type ScoreRange = Required<Api["ScoreRange"]>;
export type ModelTraining = Required<Api["Training"]>;
export type ModelReport = Required<Api["ModelReport"]>;
export type ModelDetail = Required<Api["ModelDetail"]>;
export type ModelsView = Required<Api["ModelsView"]>;
export type TrainRequest = { spec: string; features: TrainedModel["features"] };
export type StageRequest = Required<Api["StageRequest"]>;
export type ExperimentRun = Required<Api["ExperimentRun"]>;
export type ExperimentsView = Required<Api["ExperimentsView"]>;
export type ExperimentDetail = Required<Api["ExperimentDetail"]>;

// Layouts ----------------------------------------------------------------------------------------

/**
 * A saved screen. It holds no stock, watchlist or order. `panels` may name one that this version
 * doesn't have. Read one from outside with `api/layout.ts`.
 */
export type Layout = From<
  "Layout",
  "version" | "name" | "panels" | "sizes" | "sections",
  { chart: From<"LayoutChart", "timeframe" | "style" | "indicators"> }
>;

// Chat -------------------------------------------------------------------------------------------

export type ChatEvent =
  | { type: "conversation"; id: string }
  | { type: "token"; text: string }
  | { type: "tool_start"; call_id: string; name: string; arguments: Record<string, unknown> }
  | { type: "tool_end"; call_id: string; name: string; ok: true; result: ToolResult }
  | { type: "tool_end"; call_id: string; name: string; ok: false; error: string }
  | { type: "done"; message_id: string | null }
  | { type: "error"; message: string };

export type ChatToolCall = From<
  "ChatToolCall",
  "call_id" | "name" | "arguments" | "ok" | "error",
  { result: ToolResult | null }
>;

export type ChatAttachment = From<"ChatAttachment", "id" | "name" | "media_type" | "size">;

export type ChatMessage = From<
  "ChatMessage",
  "id" | "role" | "content" | "created_at",
  { tool_calls: ChatToolCall[] }
> & { attachments?: ChatAttachment[] | undefined };

export type ConversationSummary = From<
  "ConversationSummary",
  "id" | "title" | "created_at" | "updated_at"
>;

export type Conversation = From<"ConversationView", "id" | "title", { messages: ChatMessage[] }>;

// Platform health --------------------------------------------------------------------------------

export type HealthLevel = Api["Part"]["level"];
export type PlatformOverview = From<
  "Overview",
  "at",
  {
    parts: From<"Part", "name" | "level" | "detail">[];
    processes: From<"ProcessView", "process" | "level" | "instances" | "heard_at">[];
  }
>;
export type JobStatus = Api["JobStatus"];
export type PlatformJob = From<
  "JobView",
  | "key"
  | "kind"
  | "status"
  | "attempts"
  | "max_attempts"
  | "cancel_requested"
  | "error"
  | "run_after"
  | "created_at"
  | "updated_at"
>;
export type PlatformJobs = From<
  "JobPage",
  "total" | "kinds",
  { jobs: PlatformJob[]; counts: Record<JobStatus, number> }
>;
export interface JobFilter {
  status: JobStatus | null;
  kind: string | null;
  offset: number;
  limit: number;
}
export type PlatformEvents = From<
  "EventPage",
  "relay" | "detail" | "waiting" | "lag_seconds",
  { events: From<"EventView", "seq" | "event_id" | "type" | "created_at" | "published_at">[] }
>;
export type PlatformBackups = From<
  "BackupView",
  "level" | "detail" | "archiving" | "last_archived_at" | "last_failed_at" | "failed_count",
  { runs: From<"BackupRun", "stamp" | "finished_at" | "size_bytes">[] }
>;

// Goals ------------------------------------------------------------------------------------------

export type GoalRun = From<
  "GoalRunView",
  "id" | "scheduled" | "status" | "error" | "created_at" | "finished_at"
>;

/** One run with what it wrote. The steps are as in a chat, so a suggestion waits on the same card. */
export type GoalReport = GoalRun & From<"GoalReport", "report", { tool_calls: ChatToolCall[] }>;

/** `at` is the time in India, and `weekdays` 0 is Monday. Empty: every day. */
export type Goal = From<
  "GoalView",
  "id" | "text" | "at" | "weekdays" | "ends_on" | "created_at" | "state" | "next_run_at",
  { newest_run: GoalRun | null }
>;

export type GoalList = From<"GoalList", "most_active", { goals: Goal[] }>;

export type NewGoal = From<"GoalRequest", "text" | "at" | "weekdays" | "ends_on">;

// Daily leads ------------------------------------------------------------------------------------

export type LeadSource = From<"Source", "title" | "url">;

export type Lead = From<
  "LeadView",
  | "instrument_id"
  | "symbol"
  | "name"
  | "rank"
  | "rules"
  | "reasons"
  | "against"
  | "close"
  | "invalid_below",
  { sources: LeadSource[] }
>;

/** `day` is the session the list was picked from. Null: nothing is saved yet. */
export type Leads = From<
  "LeadsView",
  "day" | "synthetic" | "recorded_at" | "unlisted_day" | "issues",
  { leads: Lead[] }
>;

export type LeadResult = From<
  "LeadResult",
  "horizon" | "status" | "ended_on" | "return_pct" | "average_pct"
>;

export type LeadRecordRow = From<
  "LeadRecordRow",
  | "day"
  | "instrument_id"
  | "symbol"
  | "name"
  | "rank"
  | "rules"
  | "close"
  | "invalid_below"
  | "broken",
  { results: LeadResult[] }
>;

export type LeadRule = Api["LeadRuleRequest"]["rule"];

export type LeadRuleResult = From<
  "LeadRuleResult",
  | "horizon"
  | "leads"
  | "lead_days"
  | "open"
  | "without_result"
  | "beat_average_pct"
  | "mean_return_pct"
  | "mean_average_pct"
  | "difference_pct"
  | "error_pct"
>;

export type LeadRuleReport = From<
  "LeadRuleReport",
  | "synthetic"
  | "first"
  | "last"
  | "days"
  | "quiet_days"
  | "stocks"
  | "charges"
  | "needed"
  | "cautions",
  { results: LeadRuleResult[] }
>;

/** How a rule did on past prices. `report` is there once `state` is done. */
export type LeadRuleTest = From<
  "LeadRuleTest",
  "id" | "rule" | "state" | "error",
  { report: LeadRuleReport | null }
>;

export type LeadTotal = From<
  "LeadTotal",
  | "horizon"
  | "finished"
  | "open"
  | "without_result"
  | "beat_average"
  | "mean_return_pct"
  | "mean_average_pct"
  | "enough"
>;

/** Trading days since the first list. `missing` are those whose evening saved none. */
export type LeadEvenings = From<"LeadEvenings", "saved" | "expected" | "missing">;

export type LeadRecord = From<
  "LeadRecordView",
  "synthetic" | "needed" | "count",
  { totals: LeadTotal[]; rows: LeadRecordRow[]; evenings: LeadEvenings }
>;

export type IdeaPoint = From<
  "IdeaPoint",
  "text" | "opinion" | "synthetic",
  { sources: LeadSource[] }
>;

/** One of the top leads with what its research found. `why_not` says why there is none. */
export type Idea = From<
  "Idea",
  | "rank"
  | "lead_rank"
  | "instrument_id"
  | "symbol"
  | "name"
  | "close"
  | "invalid_below"
  | "reasons"
  | "against"
  | "why_not"
  | "proven_for"
  | "proven_against"
  | "unknown"
  | "notes"
  | "synthetic",
  { speaks_for: IdeaPoint[]; speaks_against: IdeaPoint[]; facts: IdeaPoint[] }
>;

/** The evening brief. `stocks` is how many leads are researched, and 0 means that none are. */
export type IdeaBriefs = From<
  "IdeaBriefView",
  "synthetic" | "stocks" | "waiting_day",
  {
    brief: From<
      "IdeaBrief",
      "day" | "synthetic" | "made_at" | "analysed",
      { ideas: Idea[] }
    > | null;
  }
>;

/** Whether this person gets the evening's leads by e-mail. */
export type LeadMessages = From<
  "LeadMessagesView",
  "on" | "when_empty" | "available" | "email",
  { last: From<"LeadMessage", "day" | "sent"> | null }
>;

export type LeadMessagesChoice = RequestBody<"LeadMessagesRequest">;
