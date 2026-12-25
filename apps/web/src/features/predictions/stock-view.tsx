import { useAnalysisEvents, useLiveAnalysis } from "@/api/analysis-queries";
import { useAnnouncements, useForecasts, useImpacts } from "@/api/queries";
import { useResearchReport, useResearchRuns } from "@/api/research-queries";
import { SampleBadge } from "@/components/sample-badge";
import { IntegrationGate, useIntegration } from "@/features/integrations";
import { labelOf, tickerOf, toKey } from "@/lib/instrument";

import { ActionBar } from "./action-bar";
import { ChangesSection } from "./changes-section";
import { ForecastSection, shownForecasts } from "./forecast-section";
import { Section } from "./parts";
import { ReadingSection } from "./reading-section";
import { ResearchSection } from "./research-section";
import { useExperimental, useHorizon } from "./url-params";
import { disagrees, TREND_WORDS } from "./words";
import { formatChance } from "@/lib/forecast-words";

/**
 * Everything about one stock, each source in its own block. They are never joined into one verdict,
 * and what stands beside the forecast is never called its reason: only the model's own inputs are.
 */
export function StockView({ symbol }: { symbol: string }) {
  const [horizon] = useHorizon();
  const [allowExperimental] = useExperimental();
  const ticker = tickerOf(symbol);
  const forecasts = useForecasts(symbol, horizon);
  const { summary, isOn } = useIntegration("live_analysis");
  // An older backend has no switch for it, and the reading is always there.
  const readingOff = summary !== null && !isOn;
  const analysis = useLiveAnalysis(symbol, !readingOff);
  const events = useAnalysisEvents(symbol, !readingOff);
  const runs = useResearchRuns();
  // Newest first, as the backend lists them.
  const own = runs.data?.data.runs.filter((run) => toKey(run.symbol) === symbol) ?? [];
  const report = useResearchReport(own.find(({ status }) => status === "done")?.run_id ?? null);
  const impacts = useImpacts(ticker);
  const announcements = useAnnouncements(ticker);

  const reading = readingOff ? undefined : analysis.data?.data.analysis;
  const samples = [
    forecasts.data?.forecasts.length ? forecasts.data.synthetic : undefined,
    reading?.synthetic,
    report.data?.data.report?.synthetic,
    impacts.data && (impacts.data.meta.synthetic || impacts.data.meta.stocks_synthetic),
    announcements.data?.meta.synthetic,
  ].filter((one) => one !== undefined);
  const allSample = samples.length > 0 && samples.every(Boolean);
  /** One mark for the panel when all of it is made up. Otherwise each block says it for itself. */
  const mark = (synthetic: boolean | undefined) => !allSample && (synthetic ?? false);

  const trend = reading?.technicals?.trend;
  const against = trend
    ? shownForecasts(forecasts.data, allowExperimental).find(({ probability }) =>
        disagrees(probability, trend),
      )
    : undefined;

  return (
    <>
      <div
        // Scrolls, so the keyboard must be able to reach it.
        // oxlint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        role="region"
        aria-label={`AI view of ${labelOf(symbol)}`}
        className="min-h-0 flex-1 overflow-y-auto outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset"
      >
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-b px-2.5 py-1">
          <h2 className="font-semibold">{labelOf(symbol)}</h2>
          {allSample && <SampleBadge />}
          {allSample && (
            <p className="text-xs text-muted-foreground">
              Made-up data. It says nothing about a real stock.
            </p>
          )}
        </div>
        <div className="@3xl:grid @3xl:grid-cols-2 @3xl:divide-x">
          <div className="min-w-0">
            <ForecastSection
              symbol={symbol}
              horizon={horizon}
              query={forecasts}
              sample={mark(forecasts.data?.synthetic)}
            />
            {against && trend && (
              <p role="note" className="border-b border-l-2 border-l-foreground px-2.5 py-1.5">
                <span className="font-semibold">The model and the technical reading disagree.</span>{" "}
                The model gives a gain a chance of {formatChance(against.probability)}, and the
                trend of past prices reads “{TREND_WORDS[trend].toLowerCase()}”.
              </p>
            )}
            {readingOff ? (
              <Section title="Technical reading">
                <IntegrationGate
                  id="live_analysis"
                  about="It scores the trend, momentum and volume of this stock."
                >
                  {null}
                </IntegrationGate>
              </Section>
            ) : (
              <ReadingSection query={analysis} events={events} sample={mark(reading?.synthetic)} />
            )}
          </div>
          <div className="min-w-0">
            <ResearchSection
              symbol={symbol}
              runs={runs}
              newest={own[0]}
              report={report}
              sample={mark(report.data?.data.report?.synthetic)}
            />
            <ChangesSection
              ticker={ticker}
              impacts={impacts}
              announcements={announcements}
              mark={mark}
            />
          </div>
        </div>
      </div>
      <ActionBar symbol={symbol} />
    </>
  );
}
