import type { LiveAnalysis, Signal, Trend } from "@/api/http/analysis-shapes";
import type { ForecastModel, ForecastRankings, RankedForecast } from "@/api/types";
import { NotAdvice } from "@/components/not-advice";
import { SymbolName } from "@/components/symbol-name";
import { formatChance, formatReturn, sessionsText, shortRecord } from "@/lib/forecast-words";
import {
  formatSession,
  formatMoney,
  formatPrice,
  formatPriceIn,
  formatQuantity,
} from "@/lib/format";
import { currencyOf, toKey } from "@/lib/instrument";
import { plainReading } from "@/lib/reading-words";
import { usePreferences } from "@/workspace/preferences";

import { Change, type Column, Note, Stats, Table } from "./parts";
import type { chatForecasts, quoteView, scanRows } from "./shapes";

/** The service calls these buy and sell. They read past prices, so they must not sound like advice. */
const READING: Record<Signal, string> = {
  strong_buy: "Strong up",
  buy: "Up",
  wait: "Not clear",
  sell: "Down",
  strong_sell: "Strong down",
};

const trendText = (trend: Trend): string =>
  (trend.charAt(0).toUpperCase() + trend.slice(1)).replace("_", " ");

const levels = (prices: readonly number[]): string => prices.map(formatPrice).join(", ") || "None";

export function QuoteView({ data }: { data: ReturnType<typeof quoteView> }) {
  const currency = currencyOf(toKey(data.symbol));
  return (
    <Stats
      items={[
        ["Price", formatMoney(data.price, currency)],
        ["Since the last close", <Change key="change" value={data.change_pct} />],
        [
          "Low to high today",
          `${formatPriceIn(currency, data.low)} to ${formatPriceIn(currency, data.high)}`,
        ],
        ["Volume", formatQuantity(data.volume_traded)],
      ]}
    />
  );
}

export function AnalysisView({ data }: { data: LiveAnalysis }) {
  const { technicals: found } = data;
  if (!found) return <Note>There is too little price history to score this stock.</Note>;
  return (
    <>
      <Stats
        items={[
          ["Technical score", `${found.score} of 100`],
          ["Reading of past prices", READING[found.signal]],
          ["Trend", trendText(found.trend)],
          ["RSI, 12 sessions", formatPrice(found.rsi.rsi12)],
          ["Support", levels(found.support)],
          ["Resistance", levels(found.resistance)],
          ["20-session average", formatPrice(found.ma20)],
          ["60-session average", formatPrice(found.ma60)],
        ]}
      />
      <ul className="grid gap-x-4 gap-y-1 border-t px-3 py-2.5 @lg:grid-cols-2">
        {found.checklist.map(({ check, passed }) => (
          <li key={check} className="flex justify-between gap-2">
            <span>{plainReading(check)}</span>
            <span
              className={
                passed === null ? "text-muted-foreground" : passed ? "text-up" : "text-down"
              }
            >
              {passed === null ? "Not known" : passed ? "Yes" : "No"}
            </span>
          </li>
        ))}
      </ul>
    </>
  );
}

const COMPARED: readonly Column<LiveAnalysis>[] = [
  {
    head: "Stock",
    cell: ({ instrument }) => <SymbolName symbol={toKey(instrument)} className="font-medium" />,
  },
  { head: "Price", cell: ({ price }) => formatPrice(price), isNumber: true },
  { head: "Score", cell: ({ technicals: t }) => t?.score ?? "–", isNumber: true },
  { head: "Reading", cell: ({ technicals: t }) => (t ? READING[t.signal] : "–") },
  { head: "Trend", cell: ({ technicals: t }) => (t ? trendText(t.trend) : "–") },
  { head: "RSI", cell: ({ technicals: t }) => formatPrice(t?.rsi.rsi12), isNumber: true },
];

export function CompareView({ rows }: { rows: readonly LiveAnalysis[] }) {
  return (
    <Table
      label="The stocks side by side"
      rows={rows}
      rowKey={({ instrument }) => instrument}
      columns={COMPARED}
    />
  );
}

function OpenStock({ symbol }: { symbol: string }) {
  const setSymbol = usePreferences((state) => state.setSymbol);
  return (
    <button
      type="button"
      onClick={() => setSymbol(symbol)}
      className="min-h-6 rounded-xs font-medium underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring"
    >
      <span className="sr-only">Open chart of </span>
      <SymbolName symbol={symbol} />
    </button>
  );
}

const SCANNED: readonly Column<ReturnType<typeof scanRows>["rows"][number]>[] = [
  {
    head: "Stock",
    cell: ({ instrument }) => <OpenStock symbol={instrument} />,
  },
  { head: "Score", cell: ({ score }) => score, isNumber: true },
  { head: "Reading", cell: ({ signal }) => READING[signal] },
  { head: "Trend", cell: ({ trend }) => trendText(trend) },
  { head: "Price", cell: ({ price }) => formatPrice(price), isNumber: true },
  {
    head: "Change",
    cell: ({ change_pct }) => <Change value={change_pct} />,
    isNumber: true,
  },
];

export function ScanView({ rows }: { rows: ReturnType<typeof scanRows>["rows"] }) {
  return (
    <Table
      label="Stocks by technical score"
      rows={rows}
      rowKey={({ instrument }) => instrument}
      columns={SCANNED}
    />
  );
}

const RANKED: readonly Column<RankedForecast & { side: string }>[] = [
  { head: "Stock", cell: ({ forecast }) => <OpenStock symbol={forecast.symbol} /> },
  { head: "Expected to", cell: ({ side }) => side },
  {
    head: "Gain chance",
    cell: ({ forecast }) => formatChance(forecast.probability),
    isNumber: true,
  },
  {
    head: "After costs",
    cell: ({ forecast }) => <Change value={forecast.net_expected_return * 100} />,
    isNumber: true,
  },
];

/** Only stocks that passed the limits of the model, under its record. */
export function RankingsView({ data: { bullish, bearish, model } }: { data: ForecastRankings }) {
  return (
    <>
      <Table
        label="Stocks by forecast"
        rows={[
          ...bullish.map((one) => ({ ...one, side: "Rise" })),
          ...bearish.map((one) => ({ ...one, side: "Fall" })),
        ]}
        rowKey={({ forecast }) => forecast.id}
        columns={RANKED}
      />
      <Note>{model ? shortRecord(model.track_record) : "Its track record is missing."}</Note>
      <NotAdvice className="border-t px-3 py-2" />
    </>
  );
}

const STAGE: Record<ForecastModel["stage"], string> = {
  active: "",
  shadow: "This model is on trial and not proven, so don't rely on it.",
  candidate: "This model is not in use, so don't rely on it.",
  retired: "This model is retired, so don't rely on it.",
};

/** A chance never stands without the state of its model and how often such forecasts were right. */
export function ForecastView({ data }: { data: ReturnType<typeof chatForecasts> }) {
  return (
    <>
      <ul className="divide-y">
        {data.forecasts.map((forecast) => (
          <li key={`${forecast.model} ${forecast.horizon}`} className="px-3 py-2.5">
            <p>
              <span className="text-lg font-semibold">{formatChance(forecast.probability)}</span>{" "}
              chance of a gain over {sessionsText(forecast.horizon)}, before costs
            </p>
            <p className="text-xs text-muted-foreground">
              {STAGE[forecast.model_stage]} {forecast.track_record} Expected return after costs{" "}
              {formatReturn(forecast.net_expected_return)}. Made for{" "}
              {formatSession(forecast.target_day)}.
            </p>
          </li>
        ))}
      </ul>
      <NotAdvice className="border-t px-3 py-2" />
    </>
  );
}
