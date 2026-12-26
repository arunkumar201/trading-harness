import { lazy, Suspense, useMemo, type ReactNode } from "react";

import { liveAnalysis } from "@/api/http/analysis-shapes";
import { researchPlan, researchRuns } from "@/api/http/analyst-shapes";
import { type Decode, list, number, object, text } from "@/api/http/decode";
import { forecastRankings } from "@/api/http/forecast-shapes";
import { leads } from "@/api/http/lead-shapes";
import {
  announcementsData,
  impactsData,
  marketOverview,
  marketRegime,
  stockTimeline,
} from "@/api/http/market-shapes";
import { accountSnapshot } from "@/api/http/paper-shapes";
import { backtestMetrics, backtestRun } from "@/api/http/research-shapes";
import { serverAlerts } from "@/api/http/tool-shapes";
import { ErrorBoundary } from "@/components/error-boundary";
import { LeadCard } from "@/features/leads";
import { ScreenCard } from "@/features/screener/screen-card";
import { screenResult } from "@/features/screener/screen-result";
import { TimelineList } from "@/features/timeline/stock-timeline";
import { useDisplay } from "@/lib/display";
import { formatDate } from "@/lib/format";
import { sessionsText } from "@/lib/forecast-words";
import { currencyOf, labelOf, toKey } from "@/lib/instrument";
import { useIntents } from "@/workspace/preferences";

import type { ToolCallView } from "../store";
import { baseName } from "../tool-info";
import type { ChartProps } from "./chart";
import { MarketView, RegimeView, SectorView } from "./market";
import { AnnouncementsView, EventsView, ImpactsView, StockNewsView } from "./news";
import { ResultCard } from "./parts";
import {
  chatForecasts,
  measures,
  priceHistory,
  quoteView,
  scanRows,
  sectorStocks,
  stockNews,
  worldNews,
} from "./shapes";
import {
  AnalysisView,
  CompareView,
  ForecastView,
  QuoteView,
  RankingsView,
  ScanView,
} from "./stock";
import {
  AccountView,
  AlertsView,
  BacktestView,
  MeasuresView,
  ResearchPlanView,
  ResearchRunsView,
  ResearchView,
  type ScheduleProposal,
  ScheduleView,
} from "./work";

const CardChart = lazy(() => import("./chart"));

const Chart = (props: ChartProps) => (
  <Suspense fallback={<div className="h-52" />}>
    <CardChart {...props} />
  </Suspense>
);

/** The data in the shape a card needs, or null: then the step and the words have to do. */
function read<T>(tool: ToolCallView, decode: Decode<T>, part?: string): T | null {
  try {
    return decode(part ? tool.result?.data[part] : tool.result?.data, "data");
  } catch {
    return null;
  }
}

interface Drawn {
  title: string;
  body: ReactNode;
}

const STRATEGY = {
  momentum: "momentum",
  mean_reversion: "mean reversion",
  equal_weight: "equal weight",
};

/** The table or chart for one result. Null for a tool without one, or data that can't be read. */
function draw(tool: ToolCallView): Drawn | null {
  switch (baseName(tool.name)) {
    case "get_market_overview": {
      const data = read(tool, marketOverview);
      return data && { title: "The market", body: <MarketView data={data} /> };
    }
    case "list_instruments": {
      if (!tool.arguments["sector"]) return null;
      const rows = read(tool, sectorStocks)?.instruments;
      const sector = rows?.[0]?.sector;
      return rows && sector
        ? { title: `Stocks in ${sector}`, body: <SectorView rows={rows} /> }
        : null;
    }
    case "get_market_regime": {
      const data = read(tool, marketRegime);
      return data && { title: "State of the market", body: <RegimeView data={data} /> };
    }
    case "get_quote": {
      const data = read(tool, quoteView);
      if (data)
        return { title: `Price of ${labelOf(data.symbol)}`, body: <QuoteView data={data} /> };
      return drawPrices(tool);
    }
    case "get_price_history":
      return drawPrices(tool);
    case "get_live_analysis": {
      const data = read(tool, liveAnalysis)?.analysis;
      if (!data) return null;
      return {
        title: `Technical reading of ${labelOf(toKey(data.instrument))}`,
        body: <AnalysisView data={data} />,
      };
    }
    case "scan_live_analysis": {
      const rows = read(tool, scanRows)?.rows;
      return rows?.length ? { title: "By technical score", body: <ScanView rows={rows} /> } : null;
    }
    case "screen_stocks": {
      const data = read(tool, screenResult);
      return data && { title: "Screener filters", body: <ScreenCard data={data} /> };
    }
    case "get_stock_forecast": {
      const data = read(tool, chatForecasts);
      return data?.forecasts.length
        ? { title: `Forecasts for ${labelOf(data.symbol)}`, body: <ForecastView data={data} /> }
        : null;
    }
    case "get_forecast_rankings": {
      const data = read(tool, forecastRankings);
      return data?.bullish.length || data?.bearish.length
        ? {
            title: `Forecast ranking, ${sessionsText(data.horizon)} ahead`,
            body: <RankingsView data={data} />,
          }
        : null;
    }
    case "get_daily_leads": {
      const data = read(tool, leads);
      const day = data?.day;
      return day && data.leads.length
        ? {
            title: `Stock leads of ${formatDate(day)}`,
            body: (
              <div className="grid gap-2 p-2">
                {data.leads.map((lead) => (
                  <LeadCard key={lead.instrument_id} lead={lead} day={day} />
                ))}
              </div>
            ),
          }
        : null;
    }
    case "run_backtest": {
      const run = read({ ...tool, result: tool.result && withRunId(tool.result) }, backtestRun);
      if (!run) return null;
      const { report } = run;
      return {
        title: `Backtest of ${STRATEGY[report.spec.strategy]}`,
        body: (
          <>
            <BacktestView metrics={report.metrics} report={report} />
            <div className="border-t">
              <Chart kind="equity" points={report.equity} />
            </div>
          </>
        ),
      };
    }
    // A full run goes on in the background. Until it is done there are no figures to show.
    case "start_backtest":
    case "get_backtest": {
      const metrics = read(tool, backtestMetrics, "metrics");
      if (!metrics) return null;
      return { title: "Backtest", body: <BacktestView metrics={metrics} report={null} /> };
    }
    case "get_paper_account": {
      const data = read(tool, accountSnapshot);
      return data && { title: "Your paper account", body: <AccountView data={data} /> };
    }
    case "get_paper_performance": {
      const data = read(tool, measures);
      return data && { title: "How the account did", body: <MeasuresView data={data} /> };
    }
    case "propose_schedule": {
      const proposal = read(tool, scheduleProposal, "proposal");
      return (
        proposal && {
          title: "Suggested schedule",
          body: <ScheduleView id={tool.call_id} proposal={proposal} />,
        }
      );
    }
    case "plan_research": {
      const plan = read(tool, researchPlan, "plan");
      return (
        plan && {
          title: `Research plan for ${labelOf(toKey(plan.symbol))}`,
          body: <ResearchPlanView plan={plan} />,
        }
      );
    }
    case "start_research":
    case "get_research_report": {
      const id = tool.result?.data["run_id"];
      if (typeof id !== "string") return null;
      const about = tool.result?.data["symbol"] ?? tool.arguments["symbol"];
      const title = typeof about === "string" ? `Research on ${labelOf(toKey(about))}` : "Research";
      return { title, body: <ResearchView id={id} /> };
    }
    case "list_research_runs": {
      const runs = read(tool, researchRuns)?.runs;
      return runs?.length ? { title: "Your research", body: <Runs runs={runs} /> } : null;
    }
    case "list_alerts": {
      const alerts = read(tool, serverAlerts)?.alerts;
      return alerts?.length ? { title: "Alerts", body: <AlertsView alerts={alerts} /> } : null;
    }
    case "get_stock_news": {
      const data = read(tool, stockNews);
      return data?.news.length
        ? { title: `News for ${labelOf(data.symbol)}`, body: <StockNewsView data={data} /> }
        : null;
    }
    case "get_company_announcements": {
      const data = read(tool, announcementsData);
      return data?.announcements.length
        ? {
            title: `Announcements of ${labelOf(data.symbol)}`,
            body: <AnnouncementsView data={data.announcements} />,
          }
        : null;
    }
    case "get_stock_timeline": {
      const data = read(tool, stockTimeline);
      return data?.items.length
        ? {
            title: `What happened to ${labelOf(data.symbol)}`,
            body: <TimelineList items={data.items} />,
          }
        : null;
    }
    case "get_event_impacts": {
      const events = read(tool, impactsEvents, "events");
      return events?.length
        ? {
            title: "Headlines and the stocks they could touch",
            body: <ImpactsView data={events} />,
          }
        : null;
    }
    case "get_world_events": {
      const events = read(tool, worldNews, "events");
      return events?.length ? { title: "World news", body: <EventsView data={events} /> } : null;
    }
    default:
      return null;
  }
}

const scheduleProposal = object<ScheduleProposal>({ text, at: text, weekdays: list(number) });
const META = { source: "", as_of: null, synthetic: false, stocks_synthetic: false, detail: "" };
/** The tool sends the events alone. The route behind the news panel sends more around the same ones. */
const impactsEvents: Decode<ReturnType<typeof impactsData>["events"]> = (events, path) =>
  impactsData({ events, note: "", meta: META }, path).events;

/** The tool gives the report with its `run_id` beside it. The route gives `{ id, report }`. */
const withRunId = (result: NonNullable<ToolCallView["result"]>) => ({
  ...result,
  data: {
    id: result.data["run_id"] ?? result.data["id"],
    created_at: "",
    report: result.data["report"] ?? result.data,
  },
});

function drawPrices(tool: ToolCallView): Drawn | null {
  const data = read(tool, priceHistory);
  if (!data || data.bars.length < 2) return null;
  const symbol = toKey(data.symbol);
  return {
    title: `Prices of ${labelOf(symbol)}`,
    body: <Chart kind="price" currency={currencyOf(symbol)} points={data.bars} />,
  };
}

function Runs({ runs }: { runs: ReturnType<typeof researchRuns>["runs"] }) {
  const openResearch = useIntents((state) => state.openResearch);
  return <ResearchRunsView runs={runs} onOpen={openResearch} />;
}

/** Tables and charts under an answer. Stocks that were looked at together stand in one table. */
export function ResultCards({ tools }: { tools: readonly ToolCallView[] }) {
  const { zone, numbers } = useDisplay();
  const cards = useMemo(() => {
    const done = tools.filter(({ state }) => state === "done");
    const readings = done.filter(({ name }) => baseName(name) === "get_live_analysis");
    const compared = readings.flatMap((tool) => read(tool, liveAnalysis)?.analysis ?? []);
    const isComparison = compared.length > 1;
    const drawn = (isComparison ? done.filter((tool) => !readings.includes(tool)) : done).flatMap(
      (tool) => {
        const card = draw(tool);
        return card
          ? [{ ...card, id: tool.call_id, synthetic: tool.result?.synthetic ?? false }]
          : [];
      },
    );
    if (!isComparison) return drawn;
    return [
      {
        id: "compare",
        title: "Side by side",
        synthetic: compared.some(({ synthetic }) => synthetic),
        body: <CompareView rows={compared} />,
      },
      ...drawn,
    ];
  }, [tools]);
  return cards.map(({ id, title, synthetic, body }) => (
    // The bodies are kept, so another zone or number style needs new ones.
    <ErrorBoundary key={`${id} ${zone} ${numbers}`} name={title}>
      <ResultCard title={title} synthetic={synthetic}>
        {body}
      </ResultCard>
    </ErrorBoundary>
  ));
}
