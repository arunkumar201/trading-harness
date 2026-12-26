import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError, type HarnessApi } from "@/api/client";
import type { LiveAnalysis, Technicals } from "@/api/http/analysis-shapes";
import { testApi } from "@/api/sample/testing";
import type { ForecastModel, ForecastView, ResearchClaim, TrackRecord } from "@/api/types";
import { renderPanel, SAMPLE_META, signedInAs } from "@/test/render";
import { useIntents, usePreferences } from "@/workspace/preferences";

import { PredictionsPanel } from "./index";

beforeEach(() => {
  usePreferences.setState({ symbol: "TCS", rightTab: "predictions" });
  useIntents.setState({ ticket: null, chatDraft: null, researchId: null, panel: null });
});

/** Every method that could place, confirm or draft an order. No press in this view may reach one. */
const ORDER_METHODS = ["placeOrder", "confirmDraft", "streamChat"] as const;

const show = (methods: Partial<HarnessApi> = {}, search = "") => {
  window.history.replaceState(null, "", `/${search}`);
  const { getForecasts, getForecastHistory, getForecastRankings, runTool } = testApi();
  const { getServices, getAnnouncements, getImpacts } = testApi();
  return renderPanel(<PredictionsPanel />, {
    getForecasts,
    getForecastHistory,
    getForecastRankings,
    getServices,
    getAnnouncements,
    getImpacts,
    runTool,
    ...methods,
  });
};

const experimental = () =>
  screen.findByRole("switch", { name: "Show experimental and retired models" });
const forecastOf = (name: string) => screen.findByRole("region", { name: `Forecast for ${name}` });
const section = (name: string) => screen.findByRole("region", { name });
const params = () => Object.fromEntries(new URLSearchParams(window.location.search));

const VIEW: ForecastView = {
  id: "f1",
  symbol: "TCS",
  model_id: "m1",
  model_retired: false,
  horizon: 5,
  as_of: "2026-12-21",
  target_day: "2026-12-29",
  made_at: "2026-12-21T13:30:00Z",
  late: false,
  probability: 0.573,
  probability_target: 0.4,
  probability_loss: 0.2,
  target: 0.03,
  loss: 0.03,
  expected_return: 0.02,
  round_trip_cost: 0.0035,
  net_expected_return: 0.0165,
  reasons: null,
  breaks_at: 106,
  watched: true,
  left_out: null,
  result: "waiting",
  actual_return: null,
  synthetic: false,
};

const makeModel = ({
  track_record,
  ...extra
}: Partial<Omit<ForecastModel, "track_record">> & {
  track_record?: Partial<TrackRecord>;
} = {}): ForecastModel => ({
  id: "m1",
  stage: "active",
  approved: true,
  trained_until: "2026-06-30",
  synthetic: false,
  test: null,
  ...extra,
  track_record: {
    finished: 132,
    right: 71,
    right_share: 0.5379,
    gain_share: 0.52,
    sessions: 14,
    since: "2026-11-02",
    needed: 100,
    enough: true,
    waiting: 40,
    without_result: 0,
    late: 0,
    calibration: [
      {
        low: 0.5,
        high: 0.6,
        forecasts: 80,
        mean_probability: 0.55,
        gain_share: 0.5125,
        gain_low: 0.4,
        gain_high: 0.62,
      },
    ],
    ...track_record,
  },
});

/** The forecast methods with one real model, and what a test needs to be different. */
const withModel = (model: ForecastModel, view: Partial<ForecastView> = {}): Partial<HarnessApi> => {
  const forecast = { ...VIEW, model_retired: model.stage === "retired", ...view };
  const base = { symbol: "TCS", models: [model], synthetic: false };
  return {
    getForecasts: async () => ({ ...base, forecasts: [forecast], without: [] }),
    getForecastHistory: async () => ({ ...base, horizon: 5, forecasts: [forecast] }),
    getForecastRankings: async (_horizon, allowExperimental) => ({
      horizon: 5,
      as_of: "2026-12-21",
      model,
      held_back: model.stage !== "active" && !allowExperimental,
      nearest: [],
      bearish_tested: false,
      bullish: [{ rank: 1, score: 1, forecast }],
      bearish: [],
      considered: 40,
      left_out: { direction_unclear: 8, return_too_small_after_costs: 31 },
      without_forecast: 2,
      synthetic: false,
    }),
  };
};

const NO_FORECAST: Partial<HarnessApi> = {
  getForecasts: async () => ({
    symbol: "TCS",
    forecasts: [],
    without: [],
    models: [],
    synthetic: false,
  }),
  getForecastRankings: async () => ({
    horizon: 5,
    as_of: null,
    model: null,
    held_back: false,
    nearest: [],
    bearish_tested: false,
    bullish: [],
    bearish: [],
    considered: 0,
    left_out: {},
    without_forecast: 0,
    synthetic: false,
  }),
};

const TECHNICALS: Technicals = {
  score: 43,
  signal: "wait",
  trend: "down",
  ma5: 106.69,
  ma10: 108.66,
  ma20: 108.71,
  ma60: 105.78,
  macd: { dif: 0.1951, dea: 0.7603 },
  rsi: { rsi12: 45.25 },
  support: [],
  resistance: [112.85],
  checklist: [
    { check: "Trend is up", passed: false },
    { check: "RSI is not overbought", passed: true },
    { check: "Price is above VWAP", passed: null },
  ],
  reasons: ["Price is 0.0% under MA5, a small pullback."],
  risks: ["Averages are stacked downward."],
};

const ANALYSIS: LiveAnalysis = {
  instrument: "NSE:TCS",
  status: "closed",
  session: "2026-12-18",
  price_time: null,
  price: 106.65,
  volume: { ratio: 0.41, basis: "full_day" },
  intraday: { vwap: null },
  technicals: TECHNICALS,
  patterns: [],
  synthetic: false,
  notes: [],
};

/** The tools, with the answers of some of them replaced. */
const withTools = (answers: Record<string, object>): Partial<HarnessApi> => {
  const { runTool } = testApi();
  return {
    runTool: vi.fn<HarnessApi["runTool"]>(async (name, args) => {
      const data = answers[name];
      if (!data) return runTool(name, args);
      return { summary: "", data: { ...data }, source: "Test", as_of: null, synthetic: false };
    }),
  };
};

const reading = (technicals: Partial<Technicals> = {}, extra: Partial<LiveAnalysis> = {}) => ({
  get_live_analysis: {
    analysis: { ...ANALYSIS, technicals: { ...TECHNICALS, ...technicals }, ...extra },
  },
});

describe("the forecast", () => {
  it("shows what weighed in the chance, and calls it the model's way and not the market's", async () => {
    show(
      withModel(makeModel(), {
        reasons: [
          { measure: "The price change over 20 sessions", effect: "raised" },
          { measure: "The distance from the 60-session average", effect: "lowered" },
        ],
      }),
    );
    const forecast = await forecastOf("TCS");
    const reasons = await within(forecast).findAllByRole("listitem");
    expect(reasons.map((one) => one.textContent)).toEqual([
      "↑ Raised it The price change over 20 sessions",
      "↓ Lowered it The distance from the 60-session average",
    ]);
    expect(forecast).toHaveTextContent("Not why the price will move");
  });

  it("says when a model gives every stock the same chance", async () => {
    show(withModel(makeModel(), { reasons: [] }));
    expect(await screen.findByText(/could not tell stocks apart/)).toBeVisible();
  });

  it("names the price that proves it wrong, and says whether the app looks out for it", async () => {
    show(withModel(makeModel()));
    const forecast = await forecastOf("TCS");
    await within(forecast).findByText("What would prove it wrong");
    expect(forecast).toHaveTextContent("A price of ₹106.00 or lower, 3% below the close");
    expect(forecast).toHaveTextContent("writes to you under Alerts");
  });

  it("says so when nobody watches a forecast, and turns round for an expected fall", async () => {
    show(withModel(makeModel(), { watched: false, net_expected_return: -0.02, breaks_at: 120 }));
    const forecast = await forecastOf("TCS");
    await within(forecast).findByText("What would prove it wrong");
    expect(forecast).toHaveTextContent("A price of ₹120.00 or higher, 3% above the close");
    expect(forecast).toHaveTextContent("Nobody watches this one for you");
  });

  it("tells what the model did in its test, apart from its record", async () => {
    const test = { sessions: 312, net_per_period: -0.0021, low: -0.006, high: 0.0012 };
    const { user } = show(withModel(makeModel({ test: { ...test, failed_checks: 9 } })));
    await user.click(await screen.findByRole("button", { name: "Track record in detail" }));
    const record = screen.getByRole("region", { name: "Track record of m1" });
    expect(record).toHaveTextContent("tested on 312 past sessions that it had not seen");
    expect(record).toHaveTextContent(
      "Its picks made -0.21% over 5 sessions after costs, or somewhere from -0.60% to +0.12%",
    );
    expect(record).toHaveTextContent("It failed 9 of the checks for approval");
    // The longest heading may break, or the table is wider than a narrow phone.
    const longest = within(record).getByRole("columnheader", { name: "Gain followed" });
    expect(longest).toHaveClass("whitespace-normal");
  });

  it("says that a model found nothing to buy in its test, and not that it made 0%", async () => {
    const test = { sessions: 473, net_per_period: 0, low: 0, high: 0, failed_checks: 32 };
    const { user } = show(withModel(makeModel({ test })));
    await user.click(await screen.findByRole("button", { name: "Track record in detail" }));
    const record = screen.getByRole("region", { name: "Track record of m1" });
    expect(record).toHaveTextContent("it found no stock worth buying after costs");
    expect(record).not.toHaveTextContent("Its picks made");
  });

  it("offers a forecast for 1, 5, 10 and 20 sessions", async () => {
    const getForecasts = vi.fn(testApi().getForecasts);
    const { user } = show({ getForecasts }, "?ai_experimental=true");
    const ahead = await screen.findByRole("radiogroup", { name: "How far ahead" });
    expect(
      within(ahead)
        .getAllByRole("radio")
        .map((one) => one.textContent),
    ).toEqual(["1", "5", "10", "20"]);
    await user.click(within(ahead).getByRole("radio", { name: "1 session" }));
    expect(await screen.findByText(/Chance of a gain in 1 session:/)).toBeVisible();
    await waitFor(() => expect(params()).toMatchObject({ ai_horizon: "1" }));
  });

  it("shows the chance with its track record right under it, the model and the time", async () => {
    show(withModel(makeModel()));
    const forecast = within(await forecastOf("TCS"));
    const chance = await forecast.findByText("Chance of a gain in 5 sessions: 57%");
    expect(chance.nextElementSibling).toHaveTextContent(
      "Right 54% of 132. A gain followed 52% of the time anyway.",
    );
    expect(
      forecast.getByText("When it said 50 to 60%, a gain followed 51% of 80 times."),
    ).toBeVisible();
    for (const [label, value] of [
      ["Expected after costs", "+1.65%"],
      ["Touches +3.00%", "40%"],
      ["Touches -3.00%", "20%"],
    ] as const) {
      expect(forecast.getByText(label).nextElementSibling).toHaveTextContent(value);
    }
    expect(forecast.getByText(/^Model in use\. Prices up to 21 Dec 2026/)).toHaveTextContent(
      "Made 21 Dec, 19:00 IST. Costs of 0.35% are taken off. Model m1.",
    );
    // A model in use needs no switch.
    expect(screen.queryByRole("switch")).toBeNull();
  });

  it.each([
    [{ finished: 99, enough: false }, "Too few results to judge: 99 of the 100 it takes."],
    [
      { finished: 0, right: 0, right_share: null, gain_share: null, enough: false },
      "Too few results to judge: 0 of the 100 it takes.",
    ],
  ])("mutes the chance while the track record is short: %o", async (track_record, said) => {
    show(withModel(makeModel({ track_record })));
    const chance = await screen.findByText("Chance of a gain in 5 sessions: 57%");
    expect(chance).toHaveClass("text-muted-foreground");
    expect(chance.nextElementSibling).toHaveTextContent(said);
    expect(await forecastOf("TCS")).not.toHaveTextContent("When it said");
  });

  it("shows no chance at all when the track record is missing", async () => {
    show({
      getForecasts: async () => ({
        symbol: "TCS",
        forecasts: [VIEW],
        without: [],
        models: [],
        synthetic: false,
      }),
    });
    const forecast = await forecastOf("TCS");
    await waitFor(() =>
      expect(forecast).toHaveTextContent("track record of that model is missing"),
    );
    expect(forecast).not.toHaveTextContent("57%");
  });

  it.each([
    ["shadow", "on trial", "On trial"],
    ["candidate", "not in use", "Not in use"],
    ["retired", "retired", "Retired"],
  ] as const)("hides a %s model until asked, and marks it then", async (stage, said, badge) => {
    const { user } = show(withModel(makeModel({ stage })));
    const forecast = await forecastOf("TCS");
    await waitFor(() => expect(forecast).toHaveTextContent(`Its model m1 is ${said}`));
    expect(forecast).not.toHaveTextContent("57%");
    await user.click(await experimental());
    expect(await within(forecast).findByText(badge)).toBeVisible();
    expect(forecast).toHaveTextContent("57%");
    await waitFor(() => expect(params()).toEqual({ ai_experimental: "true" }));
    await user.click(await experimental());
    await waitFor(() => expect(params()).toEqual({}));
  });

  it("opens the calibration and the past forecasts on request", async () => {
    const { user } = show({}, "?ai_experimental=true");
    await user.click(await screen.findByRole("button", { name: "Track record in detail" }));
    const record = screen.getByRole("region", { name: /^Track record of sample-random-h5-b/ });
    expect(within(record).getAllByRole("row").length).toBeGreaterThan(1);
    await user.click(screen.getByRole("button", { name: "Past forecasts for this stock" }));
    const table = await screen.findByRole("table", { name: "Past forecasts for TCS" });
    const [, newest, ...older] = within(table).getAllByRole("row");
    expect(newest).toHaveTextContent("Not over");
    expect(older.at(-1)).toHaveTextContent(/Retired\d+%[+-]\d+\.\d\d%(Right|Wrong)$/);
  });

  it("treats a refusal as an answer", async () => {
    show({
      getForecasts: async () => ({
        symbol: "TCS",
        forecasts: [],
        without: [
          {
            model_id: "m1",
            horizon: 5,
            as_of: "2026-12-21",
            made_at: "2026-12-21T13:30:00Z",
            reason: "no trade on 2026-12-21",
          },
        ],
        models: [makeModel()],
        synthetic: false,
      }),
    });
    const said = await screen.findByText(/The model gave no forecast because of this/);
    expect(said).toHaveTextContent("no trade on 2026-12-21.");
    expect(within(await forecastOf("TCS")).queryByRole("alert")).toBeNull();
  });

  it("keeps the rest when it fails, and tries again", async () => {
    const { user } = show({
      getForecasts: vi
        .fn<HarnessApi["getForecasts"]>()
        .mockRejectedValueOnce(new ApiError("unavailable", "A library is missing.", 503))
        .mockImplementation(withModel(makeModel()).getForecasts ?? testApi().getForecasts),
    });
    const forecast = within(await forecastOf("TCS"));
    expect(await forecast.findByRole("alert")).toHaveTextContent("A library is missing.");
    expect(await screen.findByRole("list", { name: "Checklist" })).toBeVisible();
    await user.click(forecast.getByRole("button", { name: /^Try again/ }));
    expect(await forecast.findByText(/^Chance of a gain/)).toBeVisible();
  });
});

describe("the technical reading", () => {
  it("shows score, reasons, risks and checklist with no forecast and no model", async () => {
    show({ ...NO_FORECAST, ...withTools(reading()) });
    expect(await forecastOf("TCS")).toHaveTextContent("Loading the forecast");
    const part = await section("Technical reading");
    expect(await within(part).findByText("No clear reading")).toBeVisible();
    expect(part).toHaveTextContent("Score 43 / 100");
    expect(part).toHaveTextContent("Closed. Close of 18 Dec 2026");
    expect(within(part).getByText("Trend").nextElementSibling).toHaveTextContent("Down");
    expect(within(part).getByText("Support").nextElementSibling).toHaveTextContent("None found");
    expect(within(part).getByText("Resistance").nextElementSibling).toHaveTextContent("112.85");
    expect(within(part).getByRole("list", { name: "Reasons" })).toHaveTextContent(
      "under the 5-session average",
    );
    expect(within(part).getByRole("list", { name: "Risks" })).toHaveTextContent("downward");
    const checks = within(within(part).getByRole("list", { name: "Checklist" }));
    expect(checks.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "Trend is clearly upFail",
      "RSI is not overboughtPass",
      "Price is above VWAPNot known",
    ]);
    expect(await forecastOf("TCS")).toHaveTextContent(
      "No model has saved a forecast this far ahead yet.",
    );
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("never says buy or sell, also not in what changed", async () => {
    show(
      withTools({
        ...reading({ signal: "strong_buy", trend: "strong_up", score: 88 }),
        get_analysis_events: {
          events: [
            {
              seq: 1,
              time: "2026-12-18T08:00:00Z",
              kind: "signal_changed",
              message: "TCS moved from strong sell to buy at 106.65.",
            },
          ],
        },
      }),
    );
    const part = await section("Technical reading");
    expect(await within(part).findByText("Strong up reading")).toBeVisible();
    expect(await within(part).findByRole("list", { name: "Changed lately" })).toHaveTextContent(
      "TCS moved from strong down reading to up reading at 106.65.",
    );
    expect(part).not.toHaveTextContent(/\b(buy|sell)\b/i);
  });

  it("tells a closed market from an old price, and says what is missing", async () => {
    show(withTools(reading({}, { status: "stale", price_time: "2026-12-18T08:30:00Z" })));
    expect(await screen.findByText("Stale. Last price 14:00:00 IST")).toBeVisible();
  });

  it("says why there is no score", async () => {
    show(
      withTools({
        get_live_analysis: {
          analysis: {
            ...ANALYSIS,
            technicals: null,
            notes: ["A score needs 20 sessions of history."],
          },
        },
      }),
    );
    expect(await screen.findByText("A score needs 20 sessions of history.")).toBeVisible();
    expect(screen.queryByText("/ 100")).toBeNull();
  });

  it("says so plainly when the backend has no such tool", async () => {
    show({ runTool: () => Promise.reject(new ApiError("not_found", "No tool.", 404)) });
    expect(
      await screen.findByText("This server doesn't have the technical reading yet."),
    ).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("two sources that disagree", () => {
  it.each([
    [0.573, "down", true],
    [0.42, "strong_up", true],
    [0.573, "up", false],
    [0.573, "sideways", false],
    [0.5, "down", false],
  ] as const)("chance %d and trend %s: %s", async (probability, trend, isSaid) => {
    show({ ...withModel(makeModel(), { probability }), ...withTools(reading({ trend })) });
    await screen.findByText(/^Chance of a gain/);
    await screen.findByRole("list", { name: "Checklist" });
    const note = screen.queryByText("The model and the technical reading disagree.");
    expect(note !== null).toBe(isSaid);
  });

  it("says nothing about a forecast that is hidden", async () => {
    show({ ...withModel(makeModel({ stage: "shadow" })), ...withTools(reading()) });
    await screen.findByRole("list", { name: "Checklist" });
    await experimental();
    expect(screen.queryByText(/disagree/)).toBeNull();
  });
});

const claim = (extra: Partial<ResearchClaim>): ResearchClaim => ({
  text: "It rose.",
  sources: ["s1"],
  agent: "price",
  opinion: false,
  note: null,
  side: "for",
  confidence: "high",
  ...extra,
});

const RUN = { symbol: "TCS", question: "", created_at: "2026-12-18T10:00:00Z" };
const research = (claims: ResearchClaim[]) => ({
  list_research_runs: {
    runs: [
      { ...RUN, run_id: "other", symbol: "INFY", status: "done" },
      { ...RUN, run_id: "r1", status: "done" },
      { ...RUN, run_id: "r0", status: "done" },
    ],
  },
  get_research_report: {
    ...RUN,
    run_id: "r1",
    status: "done",
    model: "gemini-x",
    synthetic: false,
    claims,
    sources: [
      {
        id: "s1",
        title: "Results <b>filed</b>",
        quote: "",
        url: "https://example.com/a",
        as_of: "2026-12-17",
        available_at: null,
        provider: "Example",
        synthetic: true,
      },
    ],
  },
});

describe("for and against", () => {
  it("shows both sides of the newest run on this stock, and opens a claim to its source", async () => {
    const tools = withTools(
      research([
        claim({}),
        claim({ text: "It is dear.", side: "against", confidence: "low", opinion: true }),
        claim({ text: "Nobody said so.", side: "against", sources: [] }),
        claim({ text: "It trades.", side: "neutral" }),
      ]),
    );
    const { user } = show(tools);
    const pro = await screen.findByRole("list", { name: "Claims for" });
    expect(tools.runTool).toHaveBeenCalledWith(
      "get_research_report",
      { run_id: "r1" },
      expect.anything(),
    );
    expect(pro).toHaveTextContent("It rose.");
    expect(pro).toHaveTextContent("Confidence: high");
    expect(pro).not.toHaveTextContent("Opinion");
    const [dear, unsaid] = screen.getByRole("list", { name: "Claims against" }).children;
    expect(dear).toHaveTextContent("Opinion.");
    expect(unsaid).toHaveTextContent("Opinion.");
    expect(unsaid).toHaveTextContent("No source");
    expect(screen.getByText(/1 other claim takes no side/)).toBeVisible();

    await user.click(within(pro).getByText("1 source"));
    const link = within(pro).getByRole("link", { name: /Results <b>filed<\/b>/ });
    expect(link).toHaveAttribute("href", "https://example.com/a");
    expect(pro).toHaveTextContent("example.com17 Dec 2026Sample");

    await user.click(screen.getByRole("button", { name: "Open the report" }));
    expect(useIntents.getState()).toMatchObject({ researchId: "r1", panel: { id: "research" } });
  });

  it("starts research, says what it costs and shows that it runs", async () => {
    const { user } = show();
    const part = await section("For and against");
    expect(await within(part).findByText("Nobody has researched TCS yet.")).toBeVisible();
    expect(part).not.toHaveTextContent(/costs money/i);
    await user.click(within(part).getByRole("button", { name: "Start research" }));
    expect(await within(part).findByText(/Research on TCS is (waiting|running)/)).toBeVisible();
    expect(within(part).queryByRole("button", { name: /research/i })).toBeNull();
  });
});

describe("what could change this", () => {
  it("shows linked headlines and announcements as plain text", async () => {
    show({
      getImpacts: async () => ({
        events: [
          {
            id: "e1",
            title: "Rates <i>held</i>",
            source: "Wire",
            url: "javascript:alert(1)",
            country: null,
            occurred_at: null,
            links: [
              {
                what: "policy rate",
                reason: "margins follow it",
                direction: -1,
                strength: "low",
                basis: "rule",
                rule_ids: ["r"],
                source: null,
                stocks: ["TCS"],
                stocks_total: 1,
                stocks_without_prices: [],
              },
            ],
          },
        ],
        note: "",
        meta: {
          source: "News",
          as_of: null,
          synthetic: true,
          stocks_synthetic: false,
          detail: "",
        },
      }),
      getAnnouncements: async () => ({
        symbol: "TCS",
        announcements: [
          { subject: "Board meets", date: "2026-12-17", category: "", attachment: null },
        ],
        meta: { ...SAMPLE_META, as_of: "2026-12-17", rejected: 0, loaded: true, synthetic: false },
      }),
      ...withTools(reading()),
    });
    const headlines = await screen.findByRole("list", { name: "Linked headlines" });
    expect(headlines).toHaveTextContent("Rates <i>held</i>");
    expect(headlines).toHaveTextContent("▼ Could weigh on it: margins follow it");
    expect(headlines).toHaveTextContent("Time not given");
    expect(within(headlines).queryByRole("link")).toBeNull();
    expect(await screen.findByRole("list", { name: "Newest announcements" })).toHaveTextContent(
      "17 Dec 2026Board meets",
    );
    // Only the headlines are made up here, so the mark stands there and not over the whole view.
    expect(screen.queryByText("Sample data")).toBeNull();
    expect(screen.getByRole("heading", { name: /^Headlines, linked by a rule/ })).toHaveTextContent(
      "Sample",
    );
  });
});

describe("the next steps", () => {
  it("only opens forms, and sends nothing", async () => {
    const calls = ORDER_METHODS.map((name) => [name, vi.fn()] as const);
    const { user } = show(Object.fromEntries(calls) as Partial<HarnessApi>);
    const bar = within(await screen.findByRole("group", { name: "Next steps for TCS" }));
    await user.click(bar.getByRole("button", { name: /^Buy ticket/ }));
    // Stock and side alone: how many is for the person to say.
    expect(useIntents.getState().ticket).toEqual({
      id: expect.any(Number),
      symbol: "TCS",
      side: "BUY",
    });
    await user.click(bar.getByRole("button", { name: /^Sell ticket/ }));
    expect(useIntents.getState().ticket).toMatchObject({ symbol: "TCS", side: "SELL" });
    await user.click(bar.getByRole("button", { name: "Ask about this" }));
    expect(useIntents.getState().chatDraft?.text).toBe("What speaks for and against TCS?");
    await user.click(bar.getByRole("button", { name: "Set an alert" }));
    expect(useIntents.getState().panel).toEqual({ id: "alerts" });
    for (const [, call] of calls) expect(call).not.toHaveBeenCalled();
  });

  it("is off for a viewer, who can still read everything", async () => {
    show({ ...signedInAs("viewer"), ...NO_FORECAST });
    expect(await screen.findByText(/Doing any of these needs a trader/)).toBeVisible();
    expect(screen.getByRole("button", { name: /^Buy ticket/ })).toBeDisabled();
    expect(await screen.findByRole("button", { name: "Start research" })).toBeDisabled();
    expect(await screen.findByRole("list", { name: "Checklist" })).toBeVisible();
  });
});

describe("rankings", () => {
  it("ranks with an experimental model only when asked, marks each row, and a row selects its stock", async () => {
    const { user } = show({}, "?ai=rankings");
    expect(await screen.findByText(/No stock is ranked, because this model/)).toBeVisible();
    expect(screen.queryByRole("table", { name: /Bullish/ })).toBeNull();
    await user.click(await experimental());
    const bullish = await screen.findByRole("table", { name: /Bullish/ });
    expect(screen.getByRole("table", { name: /Bearish/ })).toBeVisible();
    const [, ...rows] = within(bullish).getAllByRole("row");
    for (const row of rows) expect(row).toHaveTextContent("On trial");
    const first = within(bullish).getAllByRole("button")[0] as HTMLElement;
    await user.click(first);
    expect(usePreferences.getState().symbol).toBe(first.title);
    expect(first).toHaveAttribute("aria-current", "true");
  });

  it("shows the record of the model over the list, who was left out and why there is no bearish list", async () => {
    show(withModel(makeModel()), "?ai=rankings");
    expect(await screen.findByText(/Right 54% of 132\./)).toBeVisible();
    expect(screen.getByText(/40 stocks checked/)).toHaveTextContent(
      "Left out: 31 return too small after costs, 8 direction unclear. 2 without a forecast.",
    );
    expect(screen.getByText(/has not passed its own test for this list/)).toBeVisible();
    const row = within(screen.getByRole("table", { name: /Bullish/ })).getAllByRole("row")[1];
    expect(row).toHaveTextContent("TCS+1.65%57%");
  });
});

describe("the address", () => {
  it("opens the view and the horizon that it names", async () => {
    const rankings = vi.fn(testApi().getForecastRankings);
    show({ getForecastRankings: rankings }, "?ai=rankings&ai_horizon=20");
    expect(screen.getByRole("radio", { name: "Rankings" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "20 sessions" })).toBeChecked();
    await waitFor(() => expect(rankings).toHaveBeenCalledWith(20, false, expect.anything()));
  });

  it("keeps a step back for a view, and none for a horizon", async () => {
    const { user } = show();
    const entries = window.history.length;
    await user.click(screen.getByRole("radio", { name: "20 sessions" }));
    await waitFor(() => expect(params()).toEqual({ ai_horizon: "20" }));
    expect(window.history.length).toBe(entries);
    await user.click(screen.getByRole("radio", { name: "Rankings" }));
    await waitFor(() => expect(params()).toEqual({ ai_horizon: "20", ai: "rankings" }));
    expect(window.history.length).toBe(entries + 1);
  });

  it("falls back for values it doesn't know", async () => {
    show({}, "?ai=__proto__&ai_horizon=7&ai_experimental=maybe");
    expect(screen.getByRole("radio", { name: "This stock" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "5 sessions" })).toBeChecked();
    expect(await experimental()).not.toBeChecked();
  });
});

it("marks a panel that is all sample data once", async () => {
  show();
  expect(await screen.findByText("Sample data")).toBeVisible();
  await screen.findByRole("list", { name: "Checklist" });
  await waitFor(() => expect(screen.queryByText("Sample")).toBeNull());
});

it("promises nothing", async () => {
  const { container } = show({}, "?ai_experimental=true");
  await screen.findByText(/^Chance of a gain/);
  expect(container).not.toHaveTextContent(/expected profit|guaranteed/i);
  expect(container).toHaveTextContent(
    "Estimates, often wrong. Information, not investment advice.",
  );
});

it("names a BSE stock as the rest of the workspace does", async () => {
  usePreferences.setState({ symbol: "BSE:TCS" });
  show();
  expect(await forecastOf("TCS BSE")).toBeVisible();
  expect(await screen.findByRole("list", { name: "Checklist" })).toBeVisible();
});

it("asks for nothing about a US share, and says that the view is for Indian ones", async () => {
  usePreferences.setState({ symbol: "NYSE:HARBYLUX" });
  const getForecasts = vi.fn<HarnessApi["getForecasts"]>();
  show({ getForecasts });
  expect(await screen.findByText("No AI view for HARBYLUX NYSE")).toBeVisible();
  expect(getForecasts).not.toHaveBeenCalled();
});
