import {
  ArrowDownIcon,
  ArrowRightIcon,
  ArrowUpIcon,
  CheckIcon,
  MinusIcon,
  XIcon,
} from "lucide-react";
import type { ReactNode } from "react";

import type { useAnalysisEvents, useLiveAnalysis } from "@/api/analysis-queries";
import type { LiveAnalysis, Technicals, Trend } from "@/api/http/analysis-shapes";
import { formatDate, formatSession, formatDateTime, formatPrice, formatTime } from "@/lib/format";
import { plainReading } from "@/lib/reading-words";

import { Figure, More, QueryNote, Section } from "./parts";
import { eventText, SIGNAL_WORDS, TREND_WORDS, trendWay } from "./words";

interface Props {
  query: ReturnType<typeof useLiveAnalysis>;
  events: ReturnType<typeof useAnalysisEvents>;
  sample: boolean;
}

/** What past prices look like by fixed rules. It works without a model and forecasts nothing. */
export function ReadingSection({ query, events, sample }: Props) {
  const analysis = query.data?.data.analysis;
  return (
    <Section title="Technical reading" sample={sample} aside={analysis && <State {...analysis} />}>
      <QueryNote query={query} what="the technical reading" rows={5} />
      {analysis && (
        <>
          {analysis.technicals ? (
            <Reading analysis={analysis} technicals={analysis.technicals} />
          ) : (
            <p>There is no reading for this stock yet.</p>
          )}
          {analysis.notes.length > 0 && (
            <p className="text-xs text-muted-foreground">{analysis.notes.join(" ")}</p>
          )}
          <Events query={events} />
        </>
      )}
    </Section>
  );
}

/** A closed market is not an old price, so the two have different words. */
function State({ status, session, price_time }: LiveAnalysis) {
  if (status === "closed") return `Closed. Close of ${formatSession(session)}`;
  const time = price_time
    ? `${formatTime(price_time, { zoneName: true })}`
    : formatSession(session);
  if (status === "live") return `Live, ${time}`;
  return <span className="font-semibold text-foreground">Stale. Last price {time}</span>;
}

const ARROWS = { up: ArrowUpIcon, down: ArrowDownIcon } as const;

function TrendWord({ trend }: { trend: Trend }) {
  const way = trendWay(trend);
  const Arrow = way ? ARROWS[way] : ArrowRightIcon;
  return (
    <span className="flex items-center gap-1">
      <Arrow aria-hidden className="size-3.5 text-muted-foreground" />
      {TREND_WORDS[trend]}
    </span>
  );
}

const levels = (prices: readonly number[]): string =>
  prices.map((price) => formatPrice(price)).join(", ") || "None found";

function Reading({ analysis, technicals }: { analysis: LiveAnalysis; technicals: Technicals }) {
  const { score, trend, signal, support, resistance, checklist, reasons, risks } = technicals;
  return (
    <>
      <div>
        <p className="flex flex-wrap items-baseline gap-x-3">
          <span>
            <span className="sr-only">Score </span>
            <span className="text-xl leading-6 font-semibold">{score}</span>
            <span className="text-muted-foreground"> / 100</span>
          </span>
          <span className="font-semibold">{SIGNAL_WORDS[signal]}</span>
        </p>
        <p className="text-xs text-muted-foreground">
          A score of past prices by fixed rules. Not a forecast and not advice. Not tested yet:
          nobody has checked whether stocks with a high score do better.
        </p>
      </div>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 @xs:grid-cols-4">
        <Figure label="Trend" value={<TrendWord trend={trend} />} />
        <Figure label="Price read" value={formatPrice(analysis.price)} />
        <Figure label="Support" value={levels(support)} />
        <Figure label="Resistance" value={levels(resistance)} />
      </dl>
      <div className="grid gap-x-4 gap-y-2 @md:grid-cols-2 @3xl:grid-cols-1 @5xl:grid-cols-2">
        <Points title="Reasons" items={reasons} none="Nothing speaks for the stock." />
        <Points title="Risks" items={risks} none="The rules found no risk. That is no promise." />
      </div>
      <ul aria-label="Checklist" className="flex flex-col">
        {checklist.map(({ check, passed }) => (
          <Check key={check} passed={passed}>
            {plainReading(check)}
          </Check>
        ))}
      </ul>
      <More title="Averages, momentum and volume">
        <Figures analysis={analysis} technicals={technicals} />
      </More>
    </>
  );
}

function Points({ title, items, none }: { title: string; items: readonly string[]; none: string }) {
  return (
    <div>
      <h4 className="text-xs text-muted-foreground">{title}</h4>
      {items.length ? (
        <ul aria-label={title} className="flex list-disc flex-col gap-0.5 pl-4">
          {items.map((item) => (
            <li key={item} className="break-words">
              {plainReading(item)}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-muted-foreground">{none}</p>
      )}
    </div>
  );
}

const RESULTS = {
  pass: { Icon: CheckIcon, word: "Pass" },
  fail: { Icon: XIcon, word: "Fail" },
  unknown: { Icon: MinusIcon, word: "Not known" },
} as const;

function Check({ passed, children }: { passed: boolean | null; children: ReactNode }) {
  const { Icon, word } = RESULTS[passed === null ? "unknown" : passed ? "pass" : "fail"];
  return (
    <li className="flex items-center gap-1.5 border-b py-0.5 last:border-b-0">
      <Icon aria-hidden className="size-3.5 shrink-0 text-muted-foreground" />
      <span className="min-w-0 flex-1">{children}</span>
      <span
        className={passed === false ? "text-xs font-semibold" : "text-xs text-muted-foreground"}
      >
        {word}
      </span>
    </li>
  );
}

const BASIS: Record<LiveAnalysis["volume"]["basis"], string> = {
  same_time_of_day: "Volume, usual at this time",
  full_day: "Volume, usual day",
  unavailable: "Volume against usual",
};

function Figures({ analysis, technicals }: { analysis: LiveAnalysis; technicals: Technicals }) {
  const { volume, intraday, patterns } = analysis;
  const { ma5, ma10, ma20, ma60, macd, rsi } = technicals;
  return (
    <>
      <dl className="grid grid-cols-2 gap-x-3 gap-y-1.5 @xs:grid-cols-4">
        <Figure label="5-day average" value={formatPrice(ma5)} />
        <Figure label="10-day average" value={formatPrice(ma10)} />
        <Figure label="20-day average" value={formatPrice(ma20)} />
        <Figure label="60-day average" value={formatPrice(ma60)} />
        <Figure label="RSI, 12 days" value={formatPrice(rsi.rsi12)} />
        <Figure label="MACD" value={formatPrice(macd.dif)} />
        <Figure label="MACD signal" value={formatPrice(macd.dea)} />
        <Figure label="VWAP today" value={formatPrice(intraday.vwap)} />
        <Figure
          label={BASIS[volume.basis]}
          value={volume.ratio === null ? "–" : `${formatPrice(volume.ratio)} times`}
        />
      </dl>
      {patterns.length > 0 && (
        <ul aria-label="Candlestick patterns" className="mt-2 text-xs">
          {patterns.map(({ name, direction, date }) => (
            <li key={`${name} ${date}`}>
              {name}, {direction}, {formatDate(date)}
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** Newest first. Quiet when nothing has changed, since most of the time nothing has. */
function Events({ query }: { query: Props["events"] }) {
  const events = query.data?.data.events;
  if (query.error) return <QueryNote query={query} what="recent changes" />;
  if (!events?.length) return null;
  return (
    <div>
      <h4 className="text-xs text-muted-foreground">Changed lately</h4>
      <ul aria-label="Changed lately">
        {events.toReversed().map((event) => (
          <li key={event.seq} className="break-words">
            <time dateTime={event.time} className="text-xs text-muted-foreground">
              {formatDateTime(event.time)}
            </time>{" "}
            {eventText(event)}
          </li>
        ))}
      </ul>
    </div>
  );
}
